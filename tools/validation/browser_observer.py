"""One strict monitor for every browser test: records what the browser and the test server saw, then judges it.

A run passes only when every request, response, download and message was expected and the browser closed normally.
FAIL: something unexpected was seen. HOLD: nothing unexpected was seen, but the evidence is incomplete.
Synthetic data only. This cannot see traffic outside the browser page and the test server; the loopback-only
network is what contains that. See check_run() for the rules and test_browser_observer.py for their tests.
"""
import collections
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

FAVICON = 'assets/favicon.svg'
CONTROL_PATH = 'privacy-control'
CONTROL_BODY = 'SYNTHETIC-CONTROL-NOT-REAL-DATA'
MAX_JOURNAL = 16 * 1024 * 1024
RUN_SECONDS = 900
UA = {'chromium': r'Mozilla/5\.0 \(X11; Linux x86_64\) AppleWebKit/537\.36 \(KHTML, like Gecko\) HeadlessChrome/161\.0\.8219\.4 Safari/537\.36',
      'firefox': r'Mozilla/5\.0 \(X11; Linux x86_64; rv:162\.0\) Gecko/20100101 Firefox/162\.0'}
# Every header these exact browsers send for these pages, with every value allowed. Anything else is unexplained.
HEADERS = {
    'host': r'127\.0\.0\.1:\d+', 'connection': 'keep-alive', 'pragma': 'no-cache', 'cache-control': 'no-cache|max-age=0',
    'accept': r'\*/\*|text/css,\*/\*;q=0\.1'
              r'|text/html,application/xhtml\+xml,application/xml;q=0\.9,(?:image/jxl,image/avif,image/webp,image/apng,)?\*/\*;q=0\.8(?:,application/signed-exchange;v=b3;q=0\.7)?'
              r'|image/avif,image/jxl,image/webp,image/png,image/svg\+xml,image/\*;q=0\.8,\*/\*;q=0\.5',
    'accept-encoding': 'gzip, deflate, br, zstd', 'accept-language': r'en-US(?:,en;q=0\.\d)?', 'upgrade-insecure-requests': '1',
    'sec-fetch-site': 'none|same-origin', 'sec-fetch-mode': 'navigate|no-cors|cors', 'sec-fetch-user': r'\?1',
    'sec-fetch-dest': 'document|style|script|image|empty', 'priority': r'u=[0-7](?:, i)?|i',
    'sec-ch-ua': r'"HeadlessChrome";v="161", "Chromium";v="161", "Not;A=Brand";v="24"', 'sec-ch-ua-mobile': r'\?0', 'sec-ch-ua-platform': '"Linux"',
}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def header_problems(headers, engine, extra=()):
    """Header names and values that these browsers do not send by themselves."""
    pairs = [(k.lower(), v) for k, v in (headers.items() if isinstance(headers, dict) else headers)]
    allowed = {**HEADERS, 'user-agent': UA[engine], **dict(extra)}
    bad = [k for k, v in pairs if k not in allowed or not re.fullmatch(allowed[k], v)]
    return sorted(set(bad + [k for k, n in collections.Counter(k for k, _ in pairs).items() if n > 1]))


def page_files(docs, page):
    """The exact relative addresses one website page loads by itself, except its icon."""
    text = (Path(docs) / page).read_text(encoding='utf-8')
    files = re.findall(r'<script\b[^>]*\bsrc="([^"]+)"', text) + re.findall(r'<link\b[^>]*\brel="stylesheet"[^>]*\bhref="([^"]+)"', text)
    for name in files:
        p, _, version = name.partition('?v=')
        need(hashlib.sha256((Path(docs) / p).read_bytes()).hexdigest()[:16] == version, 'page refers to an unverified file: ' + p)
    return [page, *files, *(['site-config.json'] if page == 'index.html' else [])]


def signed_files(docs):
    """The signed release list and its signature, which every upgrade loads first."""
    version = json.loads((Path(docs) / 'releases/latest.json').read_text(encoding='utf-8'))['version']
    return [f'releases/v{version}_SHA256SUMS.txt', f'releases/v{version}_SHA256SUMS.sig.json']


def check_run(events, rules):
    """Judge one browser session from its recorded events. Pure function, so every rule can be tested without a browser.

    rules: base, engine, icon, phases {name: [relative addresses]}, downloads [names], control (bool),
           rejected (accepted certificate error codes, or None), markers [private test values].
    """
    base, engine = rules['base'], rules['engine']
    problems, gaps = [], []
    by = collections.defaultdict(list)
    for e in events:
        by[e['event']].append(e)
    known = {'request', 'route', 'response', 'finished', 'failed', 'receipt', 'download', 'link', 'page', 'websocket', 'blocked-by-page-policy', 'page-error', 'crash', 'closed', 'violation'}
    problems += ['unknown record: ' + k for k in by if k not in known]
    for kind in ('websocket', 'blocked-by-page-policy', 'page-error', 'crash'):
        problems += [f'{kind}: {e.get("detail", "")}'[:300] for e in by[kind]]
    if len(by['page']) != 1:
        (problems if len(by['page']) > 1 else gaps).append(f'{len(by["page"])} browser pages instead of 1')
    ids = [e['id'] for e in by['request']]
    if len(set(ids)) != len(ids):
        problems.append('duplicate request identity')
    for kind in ('route', 'response', 'finished', 'failed'):
        problems += [f'{kind} without a request' for e in by[kind] if e['id'] not in ids]

    seen = collections.defaultdict(collections.Counter)
    delivered = collections.Counter()
    controls = 0
    for r in by['request']:
        found = {k: [e for e in by[k] if e['id'] == r['id']] for k in ('route', 'response', 'finished', 'failed')}
        label = f'{r["method"]} {r["url"]}'[:300]
        relative = r['url'][len(base):] if r['url'].startswith(base) else None
        control = rules.get('control') and r['phase'] == 'control' and r['url'] == base + CONTROL_PATH and r['method'] == 'POST' and r['body'] == CONTROL_BODY
        extra = {'content-type': 'text/plain;charset=UTF-8', 'origin': re.escape(base[:-1]), 'content-length': str(len(CONTROL_BODY))} if control else {}
        problems += [f'unexplained header {h} on {label}' for h in header_problems(r['headers'], engine, extra.items())]
        if r['redirected']:
            problems.append('redirected request: ' + label)
        if len(found['route']) != 1:
            problems.append(f'request seen by the interceptor {len(found["route"])} times: {label}')
        decision = found['route'][0]['decision'] if found['route'] else None
        if control:
            controls += 1
            if decision != 'stop' or found['response'] or found['finished'] or len(found['failed']) != 1:
                problems.append('the deliberate request was not stopped cleanly')
            continue
        if decision != 'allow':
            problems.append('unapproved request: ' + label)
            continue
        if relative is None or r['method'] != 'GET' or r['body'] is not None:
            problems.append('unapproved request was let through: ' + label)
            continue
        seen[r['phase']][relative] += 1
        for x in found['response']:
            if x['url'] != r['url'] or x['status'] != 200:
                problems.append(f'response {x["status"]} from {x["url"]} for {label}'[:400])
        if len(found['response']) > 1:
            problems.append('more than one response for ' + label)
        if rules.get('rejected'):
            if found['response'] or found['finished'] or len(found['failed']) != 1 or not any(c in found['failed'][0]['detail'] for c in rules['rejected']):
                problems.append('connection was not refused for the expected certificate reason: ' + label)
            continue
        delivered[r['url']] += 1
        if found['failed']:
            problems.append(f'request failed: {label} {found["failed"][0]["detail"]}'[:400])
        elif len(found['response']) != 1 or len(found['finished']) != 1:
            gaps.append('incomplete response record for ' + label)

    for phase in sorted(set(seen) | set(rules['phases'])):
        want, got = collections.Counter(rules['phases'].get(phase, [])), seen[phase].copy()
        got.pop(rules['icon'], None)  # Firefox loads the page icon at a time of its own choosing; its address is still exact.
        problems += [f'unexpected request during {phase}: {n} x{c}' for n, c in (got - want).items()]
        gaps += [f'expected request missing during {phase}: {n}' for n in (want - got)]
    if bool(rules.get('control')) != bool(controls) or controls > 1:
        gaps.append(f'{controls} deliberate requests instead of {int(bool(rules.get("control")))}')

    receipts = collections.Counter()
    for e in by['receipt']:  # The server's own record, independent of what the browser tool reports.
        receipts[base + e['path'].lstrip('/')] += 1
        if e['method'] != 'GET' or e['path'][:1] != '/' or e['path'][:2] == '//':
            problems.append(f'server received {e["method"]} {e["path"]}'[:300])
        problems += [f'server received unexplained header {h} on {e["path"]}'[:300] for h in header_problems(e['headers'], engine)]
    problems += [f'server received a request the browser record does not contain: {u}' for u in receipts - delivered]
    gaps += [f'server has no record of {u}' for u in delivered - receipts]

    want, got = collections.Counter(rules['downloads']), collections.Counter()
    links = {e['url']: e['name'] for e in by['link']}
    for d in by['download']:
        if links.get(d['url']) != d['name'] or not d['url'].startswith('blob:' + base):
            problems.append(f'unexpected download {d["name"]} from {d["url"]}'[:300])
        else:
            got[d['name']] += 1
    problems += [f'unexpected download {n}' for n in got - want]
    gaps += [f'expected download missing: {n}' for n in want - got]

    text = json.dumps([{k: v for k, v in e.items()} for k in ('request', 'receipt', 'websocket', 'blocked-by-page-policy') for e in by[k]])
    problems += ['private test value left the page' for m in rules.get('markers', []) if m in text or m in unquote(text)]
    recorded = {e['detail'] for e in by['violation']}
    if recorded and not problems:
        problems += sorted(recorded)
    if [e['detail'] for e in by['closed']] != ['context']:
        gaps.append('the browser session did not close normally')
    return {'status': 'FAIL' if problems else 'HOLD' if gaps else 'CONTROL-PASS' if rules.get('control') else 'PASS', 'problems': problems, 'gaps': gaps}


class Journal:
    """Append each record to disk at once, so an interrupted run keeps what it had already seen."""
    def __init__(self, path):
        self.file = Path(path).open('a', encoding='utf-8')

    def add(self, row):
        self.file.write(json.dumps(row) + '\n')
        self.file.flush()


class Observer:
    """Watch one browser session with one page."""
    def __init__(self, base, docs, engine, journal, server_log, case, extra=(), control=False):
        self.base, self.docs, self.engine, self.journal, self.case, self.control = base, Path(docs), engine, journal, case, control
        icon = hashlib.sha256((self.docs / FAVICON).read_bytes()).hexdigest()[:16]
        self.icon = f'{FAVICON}?v={icon}'
        self.approved = {self.icon, *page_files(docs, 'index.html'), *page_files(docs, 'update.html'), *extra}
        self.events, self.ids, self.phase = [], {}, 'load'
        self.server_log, self.taken = server_log, len(server_log)

    def add(self, event, **values):
        row = {'event': event, 'phase': self.phase, **values}
        self.events.append(row)
        self.journal.add({'case': self.case, **row})
        return row

    def violation(self, detail):
        self.add('violation', detail=detail[:300])
        print('OBSERVED VIOLATION', self.engine, self.case, detail[:300], flush=True)

    def _id(self, request):
        return self.ids.setdefault(request, len(self.ids) + 1)

    def _request(self, r):
        self.add('request', id=self._id(r), url=r.url, method=r.method, body=r.post_data, headers=r.headers, redirected=r.redirected_from is not None)
        if r.redirected_from is not None:
            self.violation('redirected request ' + r.url)

    def _route(self, route):
        r = route.request
        relative = r.url[len(self.base):] if r.url.startswith(self.base) else None
        allow = relative in self.approved and r.method == 'GET' and r.post_data is None and not header_problems(r.headers, self.engine)
        self.add('route', id=self._id(r), decision='allow' if allow else 'stop')
        if allow:
            route.continue_()
            return
        route.abort()
        if not (self.control and self.phase == 'control' and relative == CONTROL_PATH and r.method == 'POST' and r.post_data == CONTROL_BODY):
            self.violation(f'unapproved request {r.method} {r.url} headers {header_problems(r.headers, self.engine)}')

    def _response(self, r):
        self.add('response', id=self._id(r.request), url=r.url, status=r.status)
        if r.status != 200 or r.url != r.request.url:
            self.violation(f'response {r.status} from {r.url} for {r.request.url}')

    def _download(self, d):
        self.add('download', url=d.url, name=d.suggested_filename)
        if not any(e['event'] == 'link' and (e['url'], e['name']) == (d.url, d.suggested_filename) for e in self.events):
            self.violation(f'download nobody asked for: {d.suggested_filename} from {d.url}')

    def _page(self, page):
        self.add('page')
        page.on('download', self._download)
        page.on('websocket', lambda w: (self.add('websocket', detail=w.url), self.violation('websocket ' + w.url)))
        page.on('pageerror', lambda e: self.add('page-error', detail=str(e)))
        page.on('crash', lambda _: self.add('crash'))

    def open(self, browser):
        self.context = browser.new_context(accept_downloads=True, locale='en-US', service_workers='block', ignore_https_errors=False)
        c = self.context
        c.on('page', self._page)
        c.on('request', self._request)
        c.on('response', self._response)
        c.on('requestfinished', lambda r: self.add('finished', id=self._id(r)))
        c.on('requestfailed', lambda r: self.add('failed', id=self._id(r), detail=str(r.failure)))
        # The page's own security policy stops some attempts before the interceptor can see them.
        def blocked(_, detail):
            self.add('blocked-by-page-policy', detail=str(detail)[:300])
            self.violation('attempt stopped by the page policy ' + str(detail))
        c.expose_binding('__mcuBlocked', blocked)
        c.add_init_script("addEventListener('securitypolicyviolation', (e) => window.__mcuBlocked(e.effectiveDirective + ' ' + e.blockedURI));")
        c.route('**/*', self._route)
        self.page = c.new_page()
        return self.page

    def goto(self, name):
        self.page.goto(self.base + name, timeout=30000)
        self.settle()

    def settle(self):
        """Give late activity time to appear before moving on."""
        self.page.wait_for_load_state('networkidle', timeout=30000)
        self.page.wait_for_timeout(700)

    def save(self, selector, path):
        """Click one local result link and save exactly the file it offers."""
        link = self.page.locator(selector)
        self.add('link', url=link.get_attribute('href'), name=link.get_attribute('download'))
        with self.page.expect_download(timeout=30000) as d:
            link.click()
        d.value.save_as(path)

    def close(self):
        try:
            self.settle()
        finally:
            self.context.close()
            for method, path, headers in self.server_log[self.taken:]:
                self.add('receipt', method=method, path=path, headers=headers)
            self.taken = len(self.server_log)
        self.add('closed', detail='context')

    def judge(self, phases, downloads=(), rejected=None, markers=()):
        verdict = check_run(self.events, {'base': self.base, 'engine': self.engine, 'icon': self.icon, 'phases': phases, 'downloads': list(downloads),
                                          'control': self.control, 'rejected': rejected, 'markers': list(markers)})
        self.journal.add({'case': self.case, 'event': 'verdict', **verdict})
        return verdict


def browsers_left(cache, uid):
    """Browser processes of this account that are still running, whoever started them."""
    left = []
    for p in Path('/proc').iterdir():
        if p.name.isdecimal():
            with contextlib.suppress(OSError):
                if p.stat().st_uid == uid and os.readlink(p / 'exe').startswith(str(cache) + '/'):
                    left.append(int(p.name))
    return sorted(left)


def summarize(journal, exit_code, left):
    """Keep what is already known apart from what is uncertain. Never turns an interrupted run into a pass."""
    seen, damaged, finished = [], False, False
    data = Path(journal).read_bytes() if Path(journal).is_file() else b''
    if len(data) > MAX_JOURNAL or not data.endswith(b'\n'):
        damaged = True
    for line in data[:MAX_JOURNAL].splitlines():
        try:
            row = json.loads(line)
            finished = row['event'] == 'runner-finished'
            if row['event'] == 'violation':
                seen.append(f'{row["case"]}: {row["detail"]}')
            elif row['event'] == 'verdict':
                seen += [f'{row["case"]}: {p}' for p in row['problems']]
        except (ValueError, KeyError, TypeError):
            damaged = True
    normal = exit_code is not None and finished and not damaged and not left
    return {'status': 'PASS' if normal and exit_code == 0 and not seen else 'FAIL' if normal else 'HOLD',
            'ending': 'normal' if normal else 'UNKNOWN', 'exit_code': exit_code, 'known_violations': list(dict.fromkeys(seen)), 'browser_processes_left': left}


def supervised(script):
    """Run the calling test program as a watched child process. Returns only in the child, with its journal.

    The parent reports violations that were already recorded even if the child is interrupted. It never retries,
    and it never stops a child that exceeds the time limit: that ends as HOLD.
    """
    if '--journal' in sys.argv:
        at = sys.argv.index('--journal')
        path = sys.argv[at + 1]
        del sys.argv[at:at + 2]
        return Journal(path)
    if '--output' not in sys.argv[:-1] or '-h' in sys.argv or '--help' in sys.argv:
        return None  # Let the program print its own usage message.
    output = Path(sys.argv[sys.argv.index('--output') + 1])
    engine = sys.argv[sys.argv.index('--engine') + 1] if '--engine' in sys.argv[:-1] else 'unknown'
    journal = output / f'{Path(script).stem}-{engine}.journal.jsonl' if output.is_dir() else output.with_name(output.name + '.journal.jsonl')
    with journal.open('x'):
        pass
    child = subprocess.Popen([sys.executable, '-B', str(Path(script).resolve()), *sys.argv[1:], '--journal', str(journal)], stdin=subprocess.DEVNULL)
    try:
        code = child.wait(RUN_SECONDS)
    except subprocess.TimeoutExpired:
        code = None
    cache, deadline = Path(os.environ.get('PLAYWRIGHT_BROWSERS_PATH', '/nonexistent')), time.monotonic() + 10
    while (left := browsers_left(cache, os.getuid())) and code == 0 and time.monotonic() < deadline:
        time.sleep(0.25)
    result = summarize(journal, code, left)
    print('SUPERVISOR', json.dumps({'program': Path(script).name, 'engine': engine, **result}), flush=True)
    sys.exit(0 if result['status'] == 'PASS' else 1)
