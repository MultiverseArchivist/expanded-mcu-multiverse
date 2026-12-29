"""Offline tests of the browser monitor's rules. Invented records only: no browser, no network and no workbook."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import browser_observer as watch

BASE = 'https://127.0.0.1:40000/'
SENT = {
    'chromium': {'sec-ch-ua-platform': '"Linux"', 'sec-ch-ua-mobile': '?0', 'sec-ch-ua': '"HeadlessChrome";v="161", "Chromium";v="161", "Not;A=Brand";v="24"',
                 'user-agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/161.0.8219.4 Safari/537.36'},
    'firefox': {'accept': '*/*', 'user-agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:162.0) Gecko/20100101 Firefox/162.0'},
}
ICON, NOTE = 'assets/favicon.svg?v=0', 'SYNTHETIC NOTE'


def session(engine='chromium', control=False):
    """A clean session: one page, one script after the click, one report download. Optionally the deliberate request."""
    rules = {'base': BASE, 'engine': engine, 'icon': ICON, 'phases': {'load': ['update.html'], 'submit': ['site-config.json']}, 'downloads': ['report.json'],
             'control': control, 'rejected': None, 'markers': [NOTE]}
    events = [{'event': 'page', 'phase': 'load'}]
    if control:
        rules.update(phases={'load': ['update.html']}, downloads=[])
    for number, (phase, name) in enumerate([(p, n) for p, names in rules['phases'].items() for n in names], 1):
        events += [{'event': 'request', 'phase': phase, 'id': number, 'url': BASE + name, 'method': 'GET', 'body': None, 'headers': dict(SENT[engine]), 'redirected': False},
                   {'event': 'route', 'phase': phase, 'id': number, 'decision': 'allow'}, {'event': 'response', 'phase': phase, 'id': number, 'url': BASE + name, 'status': 200},
                   {'event': 'finished', 'phase': phase, 'id': number}, {'event': 'receipt', 'phase': phase, 'method': 'GET', 'path': '/' + name, 'headers': list(SENT[engine].items())}]
    if control:
        events += [{'event': 'request', 'phase': 'control', 'id': 9, 'url': BASE + watch.CONTROL_PATH, 'method': 'POST', 'body': watch.CONTROL_BODY,
                    'headers': {**SENT[engine], 'content-type': 'text/plain;charset=UTF-8', 'origin': BASE[:-1]}, 'redirected': False},
                   {'event': 'route', 'phase': 'control', 'id': 9, 'decision': 'stop'}, {'event': 'failed', 'phase': 'control', 'id': 9, 'detail': 'stopped'}]
    else:
        events += [{'event': 'link', 'phase': 'submit', 'url': 'blob:' + BASE + 'a', 'name': 'report.json'}, {'event': 'download', 'phase': 'submit', 'url': 'blob:' + BASE + 'a', 'name': 'report.json'}]
    return events + [{'event': 'closed', 'phase': 'submit', 'detail': 'context'}], rules


def pick(events, kind, last=True):
    return [e for e in events if e['event'] == kind][-1 if last else 0]


class SessionRules(unittest.TestCase):
    def judge(self, change=None, engine='chromium', control=False):
        events, rules = session(engine, control)
        events = copy.deepcopy(events)
        if change:
            change(events)
        return watch.check_run(events, rules)

    def refused(self, change, status, words, **options):
        for engine in SENT:
            result = self.judge(change, engine, **options)
            self.assertEqual(result['status'], status, result)
            self.assertIn(words, ' '.join(result['problems' if status == 'FAIL' else 'gaps']))

    def test_clean_sessions(self):
        for engine in SENT:
            self.assertEqual(self.judge(engine=engine), {'status': 'PASS', 'problems': [], 'gaps': []})
            self.assertEqual(self.judge(engine=engine, control=True), {'status': 'CONTROL-PASS', 'problems': [], 'gaps': []})

    def test_firefox_icon_may_load_at_any_time(self):
        def icon(events):
            for e in [dict(e) for e in events if e.get('id') == 1 or e['event'] == 'receipt'][:5]:
                events.insert(-1, {**e, **({'id': 7} if 'id' in e else {}), **({'url': BASE + ICON} if 'url' in e else {}), **({'path': '/' + ICON} if 'path' in e else {})})
        self.assertEqual(self.judge(icon)['status'], 'PASS')

    # BR-PREP-01: every record must refer to the same exact address and request.
    def test_response_from_another_address(self):
        self.refused(lambda e: pick(e, 'response').update(url=BASE + 'other.json'), 'FAIL', 'other.json')

    def test_redirect(self):
        self.refused(lambda e: pick(e, 'response').update(status=302), 'FAIL', 'response 302')
        self.refused(lambda e: pick(e, 'request').update(redirected=True), 'FAIL', 'redirected')

    def test_records_must_match_one_request(self):
        for kind in ('route', 'response', 'finished'):
            self.refused(lambda e, k=kind: pick(e, k).update(id=99), 'FAIL', kind + ' without a request')
        self.refused(lambda e: pick(e, 'request').update(id=1), 'FAIL', 'duplicate request identity')
        for kind in ('response', 'finished', 'receipt'):
            self.refused(lambda e, k=kind: e.remove(pick(e, k)), 'HOLD', 'server has no record' if kind == 'receipt' else 'incomplete response')

    def test_unexpected_or_missing_request(self):
        self.refused(lambda e: pick(e, 'request').update(phase='load'), 'FAIL', 'unexpected request during load')
        self.refused(lambda e: [e.remove(x) for x in list(e) if x.get('id') == 2] + [e.remove(pick(e, 'receipt'))], 'HOLD', 'expected request missing')

    def test_query_method_and_body(self):
        self.refused(lambda e: (pick(e, 'request').update(url=BASE + 'site-config.json?d=1'), pick(e, 'route').update(decision='stop')), 'FAIL', 'unapproved request')
        self.refused(lambda e: pick(e, 'request').update(method='POST'), 'FAIL', 'let through')
        self.refused(lambda e: pick(e, 'request').update(body='x'), 'FAIL', 'let through')
        self.refused(lambda e: pick(e, 'request').update(url='https://example.invalid/'), 'FAIL', 'let through')

    def test_server_receipt_is_independent(self):
        extra = {'event': 'receipt', 'phase': 'submit', 'method': 'GET', 'path': '/unseen', 'headers': []}
        self.refused(lambda e: e.append(extra), 'FAIL', 'the browser record does not contain')
        self.refused(lambda e: e.append({**extra, 'method': 'POST'}), 'FAIL', 'server received POST')
        self.refused(lambda e: pick(e, 'receipt')['headers'].append(('x-progress', '7')), 'FAIL', 'x-progress')

    def test_downloads(self):
        self.refused(lambda e: e.append({**pick(e, 'download'), 'name': 'extra.txt'}), 'FAIL', 'unexpected download extra.txt')
        self.refused(lambda e: e.append(dict(pick(e, 'download'))), 'FAIL', 'unexpected download report.json')
        self.refused(lambda e: pick(e, 'download').update(url=BASE + 'report.json'), 'FAIL', 'unexpected download')
        self.refused(lambda e: e.remove(pick(e, 'download')), 'HOLD', 'expected download missing')
        self.refused(lambda e: e.append(dict(event='download', phase='load', url='blob:' + BASE + 'z', name='z')), 'FAIL', 'unexpected download z', control=True)

    def test_private_value_in_any_form(self):
        for value in (NOTE, NOTE.replace(' ', '%20')):
            self.refused(lambda e, v=value: pick(e, 'receipt').update(path='/' + v), 'FAIL', 'private test value')

    # BR-PREP-02: only the one exact, stopped request proves that the monitor works.
    def test_control_must_be_exact(self):
        for change in ({'url': BASE + 'unrelated'}, {'url': 'https://example.invalid/' + watch.CONTROL_PATH}, {'url': BASE + watch.CONTROL_PATH + '?x'}, {'method': 'PUT'}, {'body': 'other'}, {'body': None}, {'phase': 'load'}):
            with self.subTest(change=change):
                self.refused(lambda e: pick(e, 'request').update(change), 'FAIL', 'unapproved request', control=True)
        for key, value in (('content-type', 'application/json'), ('origin', 'https://example.invalid'), ('x-extra', '1')):
            self.refused(lambda e: pick(e, 'request')['headers'].update({key: value}), 'FAIL', 'unexplained header ' + key, control=True)

    def test_control_must_be_stopped(self):
        late = {'phase': 'control', 'id': 9}
        for change in (lambda e: pick(e, 'route').update(decision='allow'), lambda e: e.remove(pick(e, 'failed')), lambda e: e.append(dict(pick(e, 'failed'))),
                       lambda e: e.append({'event': 'response', 'url': BASE + watch.CONTROL_PATH, 'status': 200, **late}), lambda e: e.append({'event': 'finished', **late})):
            self.refused(change, 'FAIL', 'not stopped cleanly', control=True)
        self.refused(lambda e: e.append({'event': 'receipt', 'phase': 'control', 'method': 'POST', 'path': '/' + watch.CONTROL_PATH, 'headers': []}), 'FAIL', 'server received POST', control=True)

    def test_control_missing_or_repeated(self):
        self.refused(lambda e: [e.remove(x) for x in list(e) if x.get('id') == 9], 'HOLD', '0 deliberate requests', control=True)
        self.refused(lambda e: e.extend([{**x, 'id': 10} for x in e if x.get('id') == 9]), 'HOLD', '2 deliberate requests', control=True)

    def test_control_is_refused_in_an_ordinary_session(self):
        events, _ = session(control=True)
        self.refused(lambda e: e.extend(x for x in events if x.get('id') == 9), 'FAIL', 'unapproved request')

    # BR-PREP-03: nothing unexplained may be accepted, and nothing already seen may be lost.
    def test_headers(self):
        for engine, sent in SENT.items():
            self.assertEqual(watch.header_problems(sent, engine), [])
            for name, value in (('x-anything', '1'), ('cookie', 'a=b'), ('referer', BASE), ('authorization', 'x'), ('user-agent', sent['user-agent'] + ' rating=7'), ('accept-language', 'fr'), ('accept', 'rating/7')):
                self.assertEqual(watch.header_problems({**sent, name: value}, engine), [name])
            self.assertEqual(watch.header_problems([*sent.items(), ('User-Agent', sent['user-agent'])], engine), ['user-agent'])
        self.refused(lambda e: pick(e, 'request')['headers'].update({'x-anything': '1'}), 'FAIL', 'unexplained header x-anything')

    def test_other_channels(self):
        for kind in ('websocket', 'blocked-by-page-policy', 'page-error', 'crash', 'something-new'):
            self.refused(lambda e: e.append({'event': kind, 'phase': 'submit', 'detail': 'x'}), 'FAIL', kind)
        self.refused(lambda e: e.append({'event': 'page', 'phase': 'submit'}), 'FAIL', '2 browser pages')
        self.refused(lambda e: e.append({'event': 'violation', 'phase': 'submit', 'detail': 'seen live'}), 'FAIL', 'seen live')

    def test_uncertain_ending_keeps_the_violation(self):
        self.refused(lambda e: e.remove(pick(e, 'closed')), 'HOLD', 'did not close normally')
        result = self.judge(lambda e: (e.remove(pick(e, 'closed')), pick(e, 'request')['headers'].update({'x-anything': '1'})))
        self.assertEqual((result['status'], len(result['problems']), len(result['gaps'])), ('FAIL', 1, 1))

    def test_certificate_refusal(self):
        events, rules = session()
        rules.update(phases={'load': ['update.html']}, downloads=[], rejected=['CERT_DATE'])
        start = [e for e in events if e['event'] in ('page', 'closed') or (e.get('id') == 1 and e['event'] in ('request', 'route'))]
        failed = {'event': 'failed', 'phase': 'load', 'id': 1, 'detail': 'CERT_DATE_INVALID'}
        self.assertEqual(watch.check_run([*start, failed], rules)['status'], 'PASS')
        self.assertEqual(watch.check_run([*start, {**failed, 'detail': 'CONNECTION_RESET'}], rules)['status'], 'FAIL')
        self.assertEqual(watch.check_run([*start, failed, pick(events, 'receipt', last=False)], rules)['status'], 'FAIL')


class RunSummary(unittest.TestCase):
    SEEN = {'case': 'a', 'event': 'violation', 'detail': 'unapproved request'}
    END = {'event': 'runner-finished'}

    def summary(self, rows, code=0, left=(), tail=''):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'journal'
            path.write_text(''.join(json.dumps(r) + '\n' for r in rows) + tail)
            return watch.summarize(path, code, list(left))

    def test_normal_endings(self):
        self.assertEqual(self.summary([self.END])['status'], 'PASS')
        self.assertEqual(self.summary([self.END], 1)['status'], 'FAIL')
        self.assertEqual(self.summary([self.SEEN, self.END])['status'], 'FAIL')

    def test_uncertain_endings_keep_known_violations(self):
        for options in ({'code': None}, {'code': -9}, {'left': [123]}, {'tail': '{"cut'}, {'tail': '[]\n'}):
            with self.subTest(**options):
                rows = [self.SEEN] if options.get('code', 0) != 0 else [self.SEEN, self.END]
                result = self.summary(rows, **options)
                self.assertEqual((result['status'], result['ending'], result['known_violations']), ('HOLD', 'UNKNOWN', ['a: unapproved request']))
                self.assertEqual(self.summary(rows[1:], **options)['status'], 'HOLD')
        self.assertEqual(self.summary([])['status'], 'HOLD')

    def test_missing_journal(self):
        self.assertEqual(watch.summarize('/nonexistent/journal', 0, [])['status'], 'HOLD')

    def test_supervisor(self):
        """Real child processes: a clean run, a failure, a kill after a violation, and one that exceeds the time limit."""
        program = ('import json, os, signal, sys, time\nsys.path.insert(0, %r)\nimport browser_observer as w\nw.RUN_SECONDS = 2\njournal = w.supervised(__file__)\nhow = sys.argv[-1]\n'
                   'if how != "clean": journal.add({"case": "a", "event": "violation", "detail": "seen"})\nif how == "killed": os.kill(os.getpid(), signal.SIGKILL)\n'
                   'if how == "slow":\n    time.sleep(4)\n    open(sys.argv[2] + ".done", "w").close()\njournal.add({"event": "runner-finished"})\nsys.exit(how != "clean")\n') % str(Path(__file__).resolve().parent)
        for how, status, ending in (('clean', 'PASS', 'normal'), ('failed', 'FAIL', 'normal'), ('killed', 'HOLD', 'UNKNOWN'), ('slow', 'HOLD', 'UNKNOWN')):
            with self.subTest(how=how), tempfile.TemporaryDirectory() as d:
                script = Path(d) / 'program.py'
                script.write_text(program)
                env = {k: v for k, v in os.environ.items() if k != 'PLAYWRIGHT_BROWSERS_PATH'}
                run = subprocess.run([sys.executable, '-B', str(script), '--output', str(Path(d) / 'out.json'), how], stdout=subprocess.PIPE, text=True, timeout=60, env=env)
                line = json.loads(run.stdout.split('SUPERVISOR ', 1)[1].splitlines()[0])
                self.assertEqual((run.returncode, line['status'], line['ending'], line['known_violations']), (int(how != 'clean'), status, ending, [] if how == 'clean' else ['a: seen']))
                if how == 'slow':  # The late child was left to finish by itself: not stopped, not repeated.
                    done = Path(d) / 'out.json.done'
                    for _ in range(100):
                        if done.exists() and 'runner-finished' in (Path(d) / 'out.json.journal.jsonl').read_text():
                            break
                        watch.time.sleep(0.1)
                    self.assertTrue(done.exists())


class WorkflowOrder(unittest.TestCase):
    def test_monitor_proves_itself_first(self):
        text = (Path(__file__).resolve().parents[2] / '.github/workflows/validate.yml').read_text(encoding='utf-8')
        loop = text[text.index('for ENGINE in chromium firefox; do'):]
        order = [loop.index('isolated ' + name) for name in ('browser_privacy_probe.py', 'browser_tls_probe.py', 'browser_target_probe.py', 'release_browser.py')]
        self.assertEqual(order, sorted(order))
        self.assertIn('set -euo pipefail', text[:text.index('for ENGINE in chromium firefox; do')].rsplit('run: |', 1)[1])


if __name__ == '__main__':
    unittest.main()
