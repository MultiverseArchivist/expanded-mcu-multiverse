"""SEC-01D browser safety gate. No browser import or launch during preflight.
Administrative attestations are not machine proof of hypervisor isolation or approval.
"""
import argparse
import hashlib
import importlib.metadata as metadata
import json
import os
import platform
import re
import socket
import sys
import time
from pathlib import Path

EXPECTED_PACKAGES = {'playwright': '1.66.1', 'greenlet': '3.5.6'}
EXPECTED_CORE = '1.66.1'
EXPECTED_BROWSERS = {'chromium': ('1260', '161.0.8219.4'),
                     'chromium-headless-shell': ('1260', '161.0.8219.4'),
                     'firefox': ('1589', '162.0.1')}
HEX = re.compile(r'[0-9a-f]{64}\Z')
FORBIDDEN_ENV = {'GITHUB_TOKEN', 'GH_TOKEN', 'ACTIONS_RUNTIME_TOKEN', 'SSH_AUTH_SOCK',
                 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'DISPLAY',
                 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'PLAYWRIGHT_NODEJS_PATH',
                 'PLAYWRIGHT_HOST_PLATFORM_OVERRIDE', 'PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH',
                 'PLAYWRIGHT_FIREFOX_EXECUTABLE_PATH', 'NODE_OPTIONS', 'NODE_PATH',
                 'PYTHONPATH', 'PYTHONHOME', 'PYTHONOPTIMIZE', 'LD_PRELOAD', 'LD_LIBRARY_PATH'}
ALLOWED_ENV = {'HOME', 'PATH', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TMPDIR', 'PYTHONDONTWRITEBYTECODE', 'PYTHONNOUSERSITE',
               'PLAYWRIGHT_BROWSERS_PATH', 'MCU_TEST_MODE', 'MCU_TEST_ISOLATION_CONFIRMED', 'MCU_TEST_AUTHORIZATION',
               'MCU_TEST_MANIFEST_SHA256', 'MCU_TEST_TARGET_SHA256', 'MCU_TEST_BROWSER_MANIFEST_SHA256', 'MCU_TEST_CACHE_SHA256',
               'PLAYWRIGHT_FIREFOX_POLICIES_JSON', 'PWD', 'SHLVL', '_', 'USER', 'LOGNAME', 'SHELL'}
DISABLED_SANDBOX = {'--no-sandbox', '--disable-sandbox', '--disable-seccomp-filter-sandbox',
                    '--disable-namespace-sandbox', '--single-process'}


def require(ok, reason):
    if not ok:
        raise RuntimeError('SEC-01D BLOCKED: ' + reason)


def file_sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def expected_sha(env, key):
    value = env.get(key, '')
    require(HEX.fullmatch(value) is not None, 'missing or invalid ' + key)
    return value


def check_policy(facts, env):
    """Pure policy check; separately testable without the browser or host changes."""
    require(facts['system'] == 'Linux' and facts['machine'] == 'x86_64', 'Linux x64 required')
    require(facts['python'] in ((3, 12), (3, 13)) and facts['implementation'] == 'CPython', 'CPython 3.12/3.13 required')
    require(facts['venv'] and not facts['optimized'], 'isolated venv and assertions enabled required')
    require(facts['uid'] > 0 and facts['uid'] == facts['euid'], 'non-root equal real/effective UID required')
    require(not set(facts['groups']) & {'root', 'sudo', 'wheel', 'adm', 'docker', 'lxd', 'libvirt', 'disk', 'kvm'}, 'privileged group membership')
    require(facts['no_new_privs'] == '1' and all(facts[k] == 0 for k in ('cap_eff', 'cap_prm', 'cap_amb')), 'no-new-privileges and zero capabilities required')
    require(set(facts['interfaces']) == {'lo'} and facts['loopback_up'], 'dedicated loopback-only network namespace required')
    require(not any(k.upper() in FORBIDDEN_ENV or k.upper().startswith(('AWS_', 'AZURE_', 'GOOGLE_APPLICATION_CREDENTIALS', 'GCP_', 'ACTIONS_ID_TOKEN_')) for k in env), 'credential, proxy, display or runtime override environment present')
    require(set(env) <= ALLOWED_ENV and env.get('PATH') == '/usr/bin:/bin', 'use a scrubbed environment and fixed system PATH')
    require(env.get('MCU_TEST_MODE') in ('local-vm', 'hosted-maintainer'), 'unapproved execution mode')
    require(env.get('MCU_TEST_ISOLATION_CONFIRMED') == 'yes', 'administrative isolation attestation absent')
    approval = env.get('MCU_TEST_AUTHORIZATION', '')
    require(re.fullmatch(r'[A-Za-z0-9._-]{1,80}', approval) is not None and approval.lower() not in ('placeholder', 'pending', 'none', 'test'), 'actual administrative authorization reference required')
    for key in ('MCU_TEST_MANIFEST_SHA256', 'MCU_TEST_TARGET_SHA256', 'MCU_TEST_BROWSER_MANIFEST_SHA256', 'MCU_TEST_CACHE_SHA256'):
        expected_sha(env, key)


def status_fields(path):
    return dict((k, v.strip()) for line in Path(path).read_text().splitlines() if ':' in line for k, v in [line.split(':', 1)])


def host_facts():
    require(platform.system() == 'Linux', 'Windows and non-Linux browser execution prohibited')
    import fcntl
    import grp
    import struct
    fields = status_fields('/proc/self/status')
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        flags = struct.unpack_from('H', fcntl.ioctl(s.fileno(), 0x8913, struct.pack('256s', b'lo')), 16)[0]
    return {'system': platform.system(), 'machine': platform.machine(), 'implementation': platform.python_implementation(),
            'python': sys.version_info[:2], 'venv': sys.prefix != sys.base_prefix, 'optimized': bool(sys.flags.optimize),
            'uid': os.getuid(), 'euid': os.geteuid(), 'groups': [grp.getgrgid(g).gr_name for g in set(os.getgroups()) | {os.getegid()}],
            'no_new_privs': fields.get('NoNewPrivs'), 'cap_eff': int(fields['CapEff'], 16),
            'cap_prm': int(fields['CapPrm'], 16), 'cap_amb': int(fields['CapAmb'], 16),
            'interfaces': [name for _, name in socket.if_nameindex()], 'loopback_up': bool(flags & 1)}


def verify_repository(root, manifest_sha):
    root = Path(root).resolve()
    manifest = root / 'SHA256SUMS.txt'
    require(manifest.is_file() and not manifest.is_symlink() and file_sha(manifest) == manifest_sha, 'repository manifest not the independently authorized bytes')
    seen = {}
    for line in manifest.read_text(encoding='utf-8-sig').splitlines():
        m = re.fullmatch(r'([0-9a-f]{64})  ([^\\\r\n]+)', line)
        require(m is not None, 'malformed repository manifest entry')
        digest, name = m.groups(); p = Path(name)
        require(not p.is_absolute() and p.as_posix() == name and all(x not in ('.', '..', '.git') for x in p.parts) and ':' not in name and name != 'SHA256SUMS.txt' and name not in seen, 'unsafe/duplicate repository manifest path')
        seen[name] = digest
    actual = {}
    for p in root.rglob('*'):
        require(not p.is_symlink() and '.git' not in p.relative_to(root).parts, 'symlink or Git metadata in test export')
        if p.is_file() and p != manifest:
            actual[p.relative_to(root).as_posix()] = file_sha(p)
        else:
            require(p.is_dir() or p == manifest, 'special file in test export')
    require(actual == seen, 'repository content or exact path set differs from approved manifest')
    return len(seen)


def release_target(root, approved_target):
    rel = Path(root) / 'docs/releases'
    m = json.loads((rel / 'latest.json').read_text(encoding='utf-8'))
    for name in (m['file'], m['distribution']['file']):
        require(Path(name).name == name and '/' not in name and '\\' not in name, 'unsafe release filename')
    target = rel / m['file']
    require(m['version'] == '3.3.0' and target.suffix == '.xlsx' and m['sha256'] == approved_target and file_sha(target) == approved_target, 'current target fingerprint not independently authorized')
    require(file_sha(rel / m['distribution']['file']) == m['distribution']['sha256'], 'distribution fingerprint mismatch')
    return m, target


def cache_inventory(cache):
    """Canonical Linux cache inventory; .links is nonbinary installer bookkeeping."""
    cache = Path(cache).resolve()
    require(cache.is_dir(), 'browser cache missing')
    for name in ('chromium-1260', 'chromium_headless_shell-1260', 'firefox-1589'):
        require((cache / name).is_dir() and not (cache / name).is_symlink(), 'expected browser revision missing: ' + name)
    rows = []
    for p in sorted(cache.rglob('*')):
        rel = p.relative_to(cache).as_posix()
        if p.relative_to(cache).parts[0] == '.links':
            require(not p.is_symlink(), 'unexpected symlink in installer bookkeeping')
            continue
        if p.is_symlink():
            require(p.resolve(strict=True).is_relative_to(cache), 'browser-cache symlink escapes cache')
            rows.append([rel, 'link', os.readlink(p)])
        elif p.is_file():
            rows.append([rel, 'file', file_sha(p)])
        else:
            require(p.is_dir(), 'special browser-cache file')
    for name in ('chromium-1260', 'chromium_headless_shell-1260', 'firefox-1589'):
        require(any(row[0].startswith(name + '/') and row[1] == 'file' for row in rows), 'empty browser revision directory: ' + name)
    digest = hashlib.sha256(json.dumps(rows, ensure_ascii=True, separators=(',', ':')).encode()).hexdigest()
    return {'sha256': digest, 'files_and_links': rows}


def check_browser_metadata(manifest, core):
    require(core == EXPECTED_CORE, 'bundled Playwright Core version changed')
    entries = {b['name']: b for b in manifest['browsers']}
    for name, (revision, version) in EXPECTED_BROWSERS.items():
        b = entries.get(name, {})
        require(str(b.get('revision')) == revision and b.get('browserVersion') == version, 'unexpected browser metadata: ' + name)
        # Platform-specific overrides may be legitimate, but require independent review.
        require(not any(str(v) != revision for k, v in b.get('revisionOverrides', {}).items() if 'ubuntu' in k.lower() or 'linux' in k.lower()), 'unreviewed Linux browser revision override: ' + name)


def readonly_tree(root):
    root = Path(root)
    require(not os.access(root, os.W_OK), 'test input directory must be read-only to test account: ' + root.name)
    for p in root.rglob('*'):
        require(not os.access(p, os.W_OK), 'writable test input: ' + p.name)


def check_firefox_policy(path, owner=0):
    """The only browser policy allowed is one that adds one read-only test certificate."""
    path = Path(path)
    require(path.is_absolute() and path == path.resolve() and path.is_file() and path.stat().st_uid == owner and not os.access(path, os.W_OK) and not os.access(path.parent, os.W_OK), 'read-only administrator-owned Firefox policy file required')
    policy = json.loads(path.read_text(encoding='utf-8'))
    try:
        installed, = policy['policies']['Certificates']['Install']
    except (KeyError, TypeError, ValueError):
        installed = None
    require(type(installed) is str and policy == {'policies': {'Certificates': {'Install': [installed]}}}, 'Firefox policy may only install one test certificate')
    certificate = Path(installed)
    require(certificate.is_absolute() and certificate.is_relative_to(path.parent) and certificate.is_file() and not os.access(certificate, os.W_OK), 'read-only test certificate required')


def preflight(root, executable=None, external_target=None):
    require(executable is None, 'custom executable override prohibited')
    env = os.environ
    facts = host_facts(); check_policy(facts, env)
    if 'PLAYWRIGHT_FIREFOX_POLICIES_JSON' in env:
        check_firefox_policy(env['PLAYWRIGHT_FIREFOX_POLICIES_JSON'])
    root = Path(root).resolve()
    count = verify_repository(root, expected_sha(env, 'MCU_TEST_MANIFEST_SHA256'))
    readonly_tree(root)
    approved_target = expected_sha(env, 'MCU_TEST_TARGET_SHA256')
    if external_target is None:
        _, target = release_target(root, approved_target)
    else:
        target = Path(external_target).resolve()
        require(file_sha(target) == approved_target and not os.access(target, os.W_OK), 'external historical target not approved or read-only')
    require({k: metadata.version(k) for k in EXPECTED_PACKAGES} == EXPECTED_PACKAGES, 'wrong locked Python dependency versions')
    dist = metadata.distribution('playwright')
    driver = Path(dist.locate_file('playwright/driver/package'))
    manifest = driver / 'browsers.json'
    require(file_sha(manifest) == expected_sha(env, 'MCU_TEST_BROWSER_MANIFEST_SHA256'), 'installed browser manifest differs from independently approved manifest')
    check_browser_metadata(json.loads(manifest.read_text()), json.loads((driver / 'package.json').read_text())['version'])
    readonly_tree(Path(sys.prefix))
    cache_env = env.get('PLAYWRIGHT_BROWSERS_PATH', '')
    require(bool(cache_env) and Path(cache_env).is_absolute() and not Path(cache_env).is_symlink(), 'explicit external browser cache required')
    cache = Path(cache_env).resolve()
    require(not cache.is_relative_to(root) and not root.is_relative_to(cache), 'cache and repository must be separate')
    require(cache_inventory(cache)['sha256'] == expected_sha(env, 'MCU_TEST_CACHE_SHA256'), 'browser cache not the approved inventory')
    readonly_tree(cache)
    for key in ('HOME', 'TMPDIR'):
        value = env.get(key, '')
        p = Path(value).resolve()
        require(bool(value) and p.is_dir() and p.stat().st_uid == os.getuid() and not (p.stat().st_mode & 0o077) and not p.is_relative_to(root) and not p.is_relative_to(cache), 'private dedicated ' + key + ' required')
    return {'authorization': env['MCU_TEST_AUTHORIZATION'], 'mode': env['MCU_TEST_MODE'], 'facts': facts,
            'repository_manifest_sha256': env['MCU_TEST_MANIFEST_SHA256'], 'repository_files': count,
            'target_sha256': approved_target, 'browser_manifest_sha256': env['MCU_TEST_BROWSER_MANIFEST_SHA256'],
            'cache_inventory_sha256': env['MCU_TEST_CACHE_SHA256'], 'packages': EXPECTED_PACKAGES, 'core': EXPECTED_CORE,
            'expected_browsers': EXPECTED_BROWSERS, 'administrative_attestation_not_machine_proof': True}


def launch_options(engine, executable=None):
    require(executable is None and engine in ('chromium', 'firefox'), 'unapproved engine or executable override')
    return {'headless': True, **({'chromium_sandbox': True} if engine == 'chromium' else {})}


def descendant_processes():
    """Observe current process descendants; unreadable evidence cannot establish a pass."""
    processes = {}
    for p in Path('/proc').iterdir():
        if not p.name.isdecimal():
            continue
        try:
            fields = status_fields(p / 'status')
            processes[int(p.name)] = (int(fields['PPid']), p, fields)
        except (FileNotFoundError, ProcessLookupError, PermissionError, KeyError):
            continue
    parents = {os.getpid()}
    while True:
        more = {pid for pid, (ppid, _, _) in processes.items() if ppid in parents} - parents
        if not more:
            break
        parents |= more
    out = []
    for pid in sorted(parents - {os.getpid()}):
        _, p, fields = processes[pid]
        try:
            args = (p / 'cmdline').read_bytes().decode('utf-8', errors='replace').strip('\0').split('\0')
        except (FileNotFoundError, ProcessLookupError):
            continue
        if len(args) == 1:  # Chromium child processes rewrite their command line as one space-separated string.
            args = args[0].split(' ')
        out.append({'pid': pid, 'args': args, 'Seccomp': fields.get('Seccomp'), 'NoNewPrivs': fields.get('NoNewPrivs'), 'Seccomp_filters': fields.get('Seccomp_filters')})
    return out


def check_chromium_processes(rows, cache, parent_filters):
    base = Path(cache).resolve()
    chromium = []
    for row in rows:
        args = row['args']
        if not args or not args[0].startswith('/'):
            continue
        p = Path(args[0]).resolve()
        if p.is_relative_to(base) and p.relative_to(base).parts[0] in ('chromium-1260', 'chromium_headless_shell-1260'):
            chromium.append(row)
    require(chromium, 'cannot observe launched Chromium processes in approved cache')
    require(all(not (set(a.split('=', 1)[0] for a in row['args']) & DISABLED_SANDBOX) for row in rows), 'Chromium descendant uses disabling sandbox argument')
    renderers = [row for row in rows if '--type=renderer' in row['args']]
    require(renderers and all(r in chromium and r['Seccomp'] == '2' and r['NoNewPrivs'] == '1' and str(r.get('Seccomp_filters','')).isdigit() and int(r['Seccomp_filters']) > parent_filters for r in renderers), 'renderer path or additional seccomp/no-new-privileges evidence absent')
    return {'chromium_processes': len(chromium), 'renderer_processes': len(renderers), 'renderer_seccomp_filter': True, 'renderer_no_new_privs': True, 'parent_seccomp_filters': parent_filters, 'renderer_seccomp_filters': [int(r['Seccomp_filters']) for r in renderers]}


def check_firefox_processes(rows, cache, parent_filters):
    base = Path(cache).resolve() / 'firefox-1589'
    firefox = [row for row in rows if row['args'] and row['args'][0].startswith('/') and Path(row['args'][0]).resolve().is_relative_to(base)]
    require(firefox, 'cannot observe Firefox in approved revision directory')
    tabs = [row for row in firefox if '-contentproc' in row['args'] and row['args'][-1] == 'tab']
    require(tabs and all(r['Seccomp'] == '2' and r['NoNewPrivs'] == '1' and str(r.get('Seccomp_filters','')).isdigit() and int(r['Seccomp_filters']) > parent_filters for r in tabs), 'Firefox web content process sandbox evidence absent')
    return {'firefox_processes': len(firefox), 'content_processes': len(tabs), 'content_seccomp_filter': True, 'content_no_new_privs': True,
            'parent_seccomp_filters': parent_filters, 'content_seccomp_filters': [int(r['Seccomp_filters']) for r in tabs]}


def verify_launched_browser(browser, engine):
    require(browser.version == EXPECTED_BROWSERS[engine][1], 'actual browser version differs from approved metadata')
    result = {'actual_browser_version': browser.version}
    check = check_chromium_processes if engine == 'chromium' else check_firefox_processes
    # Empty, local page creates a renderer. No release content is loaded until this passes.
    ctx = browser.new_context(service_workers='block')
    try:
        page = ctx.new_page(); page.goto('about:blank'); page.evaluate('1 + 1')
        parent = status_fields('/proc/self/status').get('Seccomp_filters', '')
        require(parent.isdigit(), 'parent seccomp filter count unavailable')
        deadline = time.monotonic() + 10
        while True:  # A spare process that is still starting has not entered its sandbox yet.
            try:
                result.update(check(descendant_processes(), os.environ['PLAYWRIGHT_BROWSERS_PATH'], int(parent)))
                break
            except RuntimeError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.25)
    finally:
        ctx.close()
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory-cache', type=Path, required=True, help='Static inventory only; does not start Playwright')
    args = parser.parse_args()
    print(json.dumps(cache_inventory(args.inventory_cache), indent=2))
