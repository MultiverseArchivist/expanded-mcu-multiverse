"""Create or destroy one run's disposable loopback HTTPS trust for the browser tests.

Test only: not part of the website or the release ZIP. Run as root on a disposable Linux runner,
before the browser tests start. It creates no release-signing key and never touches the website's
trust settings. The certificates are valid for loopback addresses only, for two hours, and each
CA private key is deleted before any browser starts.

prepare  creates the certificates, trusts one CA for the test account only, writes the pinned receipts
         read by qualification_https.py, and prints public fingerprints.
destroy  removes the leaf keys, certificates, receipts and browser trust.
"""
import argparse
import datetime as dt
import grp
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Every certificate, including each CA, is valid for two hours at most.
# Case: which CA signs it, the address it is valid for, and start/end relative to now in minutes.
CASES = {'trusted': ('trusted', '127.0.0.1', -5, 115), 'untrusted-ca': ('unknown', '127.0.0.1', -5, 115),
         'wrong-san': ('trusted', '127.0.0.2', -5, 115), 'expired-leaf': ('trusted', '127.0.0.1', -120, -60)}
NICKNAME = 'MCU disposable loopback test CA'
PROFILES = {'chromium': 'chromium_profile_evidence.txt', 'firefox': 'firefox_policies.json'}
CA_CONFIG = """[ca]
default_ca=d
[d]
new_certs_dir={d}
database={d}/index.txt
rand_serial=yes
unique_subject=no
default_md=sha256
policy=p
[p]
commonName=supplied
[req]
distinguished_name=n
prompt=no
[n]
CN={name}
[root]
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign
subjectKeyIdentifier=hash
nameConstraints=critical,permitted;IP:127.0.0.0/255.0.0.0
[leaf]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=IP:{san}
"""


def require(ok, reason):
    if not ok:
        raise SystemExit('Disposable TLS BLOCKED: ' + reason)


def run(*args, **options):
    done = subprocess.run([str(a) for a in args], capture_output=True, text=True, **options)
    require(done.returncode == 0, f'{Path(args[0]).name} failed: {done.stderr.strip()[-400:]}')
    return done.stdout


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def as_account(account, *args):
    env = {'HOME': account.pw_dir, 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
    return run('/usr/bin/setpriv', f'--reuid={account.pw_uid}', f'--regid={account.pw_gid}', '--clear-groups',
               '--no-new-privs', *args, env=env, cwd='/')


def new_key(path):
    run('openssl', 'genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-256', '-out', path)


def stamp(now, minutes):
    return (now + dt.timedelta(minutes=minutes)).strftime('%Y%m%d%H%M%SZ')


def make_ca(work, name, now):
    folder = work / name
    folder.mkdir()
    (folder / 'index.txt').touch()
    config = folder / 'ca.cnf'
    config.write_text(CA_CONFIG.format(d=folder, name=f'{NICKNAME} ({name})', san='127.0.0.1'))
    new_key(folder / 'ca.key')
    run('openssl', 'req', '-new', '-key', folder / 'ca.key', '-config', config, '-out', folder / 'ca.csr')
    run('openssl', 'ca', '-batch', '-notext', '-selfsign', '-config', config, '-keyfile', folder / 'ca.key', '-extensions', 'root',
        '-startdate', stamp(now, -5), '-enddate', stamp(now, 115), '-in', folder / 'ca.csr', '-out', folder / 'ca.crt')
    return folder


def make_leaf(ca, folder, san, start, end, now):
    config = ca / 'leaf.cnf'
    config.write_text(CA_CONFIG.format(d=ca, name='MCU disposable loopback test', san=san))
    new_key(folder / 'leaf.key')
    run('openssl', 'req', '-new', '-key', folder / 'leaf.key', '-config', config, '-out', ca / 'leaf.csr')
    run('openssl', 'ca', '-batch', '-notext', '-config', config, '-cert', ca / 'ca.crt', '-keyfile', ca / 'ca.key',
        '-extensions', 'leaf', '-startdate', stamp(now, start), '-enddate', stamp(now, end), '-in', ca / 'leaf.csr',
        '-out', folder / 'leaf.crt')


def trust_for_account(account, certificate):
    """Trust the CA for the test account only. Nothing is added to the system CA store.

    Chromium reads the account's certificate database. The pinned Firefox build has no system policy folder,
    so it reads the policy file named by PLAYWRIGHT_FIREFOX_POLICIES_JSON, which browser_guard.py checks.
    """
    database = Path(account.pw_dir) / '.pki/nssdb'
    require(not database.exists(), 'test account already has a certificate database')
    as_account(account, '/usr/bin/mkdir', '-p', database)
    as_account(account, '/usr/bin/certutil', '-N', '-d', f'sql:{database}', '--empty-password')
    as_account(account, '/usr/bin/certutil', '-A', '-d', f'sql:{database}', '-n', NICKNAME, '-t', 'C,,', '-i', certificate)
    listing = as_account(account, '/usr/bin/certutil', '-L', '-d', f'sql:{database}')
    entries = [row.split() for row in listing.splitlines() if row.strip() and not row.startswith(('Certificate Nickname', ' '))]
    require(entries == [[*NICKNAME.split(), 'C,,']], 'unexpected certificate database contents')
    return {'chromium': listing, 'firefox': json.dumps({'policies': {'Certificates': {'Install': [str(certificate)]}}}, indent=2) + '\n'}


def prepare(a):
    account = pwd.getpwnam(a.account)
    group = grp.getgrgid(account.pw_gid)
    require(account.pw_uid > 0 and Path(account.pw_dir).stat().st_uid == account.pw_uid, 'dedicated ordinary test account required')
    require(a.trust.is_absolute() and not a.trust.exists() and a.trust.parent == a.trust.parent.resolve(strict=True), 'new absolute trust directory required')
    require(re.fullmatch(r'[0-9a-f]{64}', a.manifest_sha256) is not None, 'approved manifest fingerprint required')
    require(re.fullmatch(r'[A-Za-z0-9._-]{1,80}', a.authorization) is not None, 'authorization reference required')
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    os.umask(0o077)
    a.trust.mkdir(mode=0o755)
    a.trust.chmod(0o755)
    with tempfile.TemporaryDirectory(prefix='mcu-ca-', dir='/dev/shm') as scratch:
        cas = {name: make_ca(Path(scratch), name, now) for name in ('trusted', 'unknown')}
        for case, (signer, san, start, end) in CASES.items():
            folder = a.trust / case
            folder.mkdir()
            shutil.copyfile(cas[signer] / 'ca.crt', folder / 'ca.crt')
            make_leaf(cas[signer], folder, san, start, end, now)
    # Both CA private keys are gone here; nothing further can be signed.
    for case in CASES:
        folder = a.trust / case
        for name, mode in (('ca.crt', 0o444), ('leaf.crt', 0o444), ('leaf.key', 0o440)):
            os.chown(folder / name, 0, group.gr_gid)
            (folder / name).chmod(mode)
        folder.chmod(0o755)
    profiles = trust_for_account(account, a.trust / 'trusted/ca.crt')
    summary = {'certificates': {case: {'ca': sha(a.trust / case / 'ca.crt'), 'leaf': sha(a.trust / case / 'leaf.crt'),
                                       'issuer': CASES[case][0], 'address': CASES[case][1],
                                       'dates': run('openssl', 'x509', '-in', a.trust / case / 'leaf.crt', '-noout', '-dates').split('\n')[:2],
                                       'ca_dates': run('openssl', 'x509', '-in', a.trust / case / 'ca.crt', '-noout', '-dates').split('\n')[:2]}
                                for case in CASES}, 'trusted_ca_only': 'trusted', 'ca_private_keys_retained': False}
    evidence = json.dumps(summary, sort_keys=True).encode()
    (a.trust / 'trust_evidence.json').write_bytes(evidence)
    pins = {}
    for engine in PROFILES:
        profile = a.trust / PROFILES[engine]
        profile.write_text(profiles[engine])
        for case in CASES:
            folder = a.trust / case
            receipt = {'schema': 1, 'authorization': a.authorization, 'engine': engine, 'repo_manifest_sha256': a.manifest_sha256,
                       'scenario': case, 'expires_utc': (now + dt.timedelta(minutes=115)).strftime('%Y-%m-%dT%H:%M:%SZ'),
                       'files': {k: {'name': n, 'sha256': sha(folder / n)} for k, n in (('ca', 'ca.crt'), ('leaf', 'leaf.crt'), ('key', 'leaf.key'))},
                       'trust_evidence_sha256': hashlib.sha256(evidence).hexdigest(), 'browser_profile_evidence_sha256': sha(profile)}
            path = folder / f'receipt-{engine}.json'
            path.write_text(json.dumps(receipt, indent=2) + '\n')
            path.chmod(0o444)
            pins[f'{engine} {case}'] = sha(path)
    (a.trust / 'pins.txt').write_text(''.join(f'{key} {value}\n' for key, value in pins.items()))
    for name in ('trust_evidence.json', 'pins.txt', *PROFILES.values()):
        (a.trust / name).chmod(0o444)
    print(json.dumps({**summary, 'receipts': pins}, sort_keys=True))


def destroy(a):
    account = pwd.getpwnam(a.account)
    require(a.trust.is_absolute() and a.trust == a.trust.resolve() and a.trust.is_dir() and a.trust.stat().st_uid == 0 and
            {p.name for p in a.trust.iterdir()} <= {*CASES, 'trust_evidence.json', 'pins.txt', *PROFILES.values()},
            'not a trust directory made by this tool')
    shutil.rmtree(a.trust)
    shutil.rmtree(Path(account.pw_dir) / '.pki', ignore_errors=True)
    require(not a.trust.exists() and not (Path(account.pw_dir) / '.pki').exists(), 'test trust was not removed')
    print('Disposable test trust removed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('action', choices=['prepare', 'destroy'])
    parser.add_argument('--trust', type=Path, required=True)
    parser.add_argument('--account', required=True)
    parser.add_argument('--authorization', default='')
    parser.add_argument('--manifest-sha256', default='')
    options = parser.parse_args()
    require(sys.platform == 'linux' and os.geteuid() == 0, 'root on a disposable Linux runner required')
    {'prepare': prepare, 'destroy': destroy}[options.action](options)
