"""Release controls for the current edition: approval, the official workbook, the release key and the signed list.

Nothing here approves a release. The approval is `activation` in profile.json plus the manifest fingerprint that
the Owner approves outside this repository.
"""
import base64
import hashlib
import importlib.util
import io
import json
import re
from pathlib import Path
from zipfile import ZipFile

RELEASE = '3.3.0'
TARGET = {'file': 'MCU_Expanded_Multiverse_Community_v3.3.0_262215DEC26_CST.xlsx',
          'sha256': 'd2ba6e5d111898d16086b595e32c8160e24a337f172048209dcbee2be379b11d', 'size': 1629492}
LIST, SIGNATURE = 'SHA256SUMS.txt', 'SHA256SUMS.sig.json'
# Throwaway keys used while a candidate is built. A release that contains one is always refused.
TEST_KEYS = frozenset({'7b820fe4890bfbb30b5aaa046e02a0153eb6fea6fc977e9db351618da27329af',
                       '9d51d0952fb7ada2ef00e20c0dea373c5884312c3a866df1b25f6e4f8fe3ed9e',
                       '7d21b73ee36d7b6bb4f12948cc586871f35dc472cb6427fd534eeb528371abd8',
                       '359f686021ed943f8689d96f36d437578359596b1d2b00fb20be0d84654679ea'})
# Release keys that were lost or replaced. Add the old fingerprint here before building with a new key.
RETIRED_KEYS = frozenset()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(data):
    def pairs(rows):
        out = {}
        for k, v in rows:
            require(k not in out, 'Duplicate JSON key')
            out[k] = v
        return out
    return json.loads(data.decode('utf-8'), object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))


def verify_controls(root, profile, approved_manifest):
    require(profile.get('activation') == 'APPROVED' and not profile.get('development_only_offline_divergence'),
            'Successor profile unapproved or staged divergence remains')
    require(isinstance(approved_manifest, str) and re.fullmatch('[0-9a-f]{64}', approved_manifest),
            'Independently approved manifest fingerprint required')
    require(sha((root/'SHA256SUMS.txt').read_bytes()) == approved_manifest, 'Unapproved manifest')
    require(profile['approved_release'] == RELEASE, 'Unapproved successor release')
    require(profile['alignment_target'] == TARGET, 'Wrong approved workbook')
    require(profile['approved_workbooks'][TARGET['file']]['sha256'] == TARGET['sha256'], 'Wrong alignment pin')
    require(re.fullmatch('[0-9a-f]{64}', str(profile.get('release_key'))) is not None, 'Release key not approved')


def updater_pins(root):
    """The workbook identity and release key built into each updater."""
    script = (root/'docs/assets/update.js').read_text(encoding='utf-8')
    checker = (root/'docs/assets/signature.js').read_text(encoding='utf-8')
    offline = (root/'docs/offline/migrate_progress.py').read_text(encoding='utf-8')

    def one(pattern, text):
        found = re.findall(pattern, text, re.M)
        require(len(found) == 1, 'Built-in updater fingerprint or release key missing or ambiguous')
        return found[0]
    file, size, digest = one(r'const OFFICIAL_TARGET = Object\.freeze\(\{\s*file: "([^"]+)",\s*size: (\d+),\s*sha256: "([0-9a-f]{64})",\s*\}\);', script)
    keys = {one(r'^    id: "([0-9a-f]{64})",\n    spki: "([A-Za-z0-9+/=]+)",$', checker),
            (one(r"^RELEASE_KEY_ID = '([0-9a-f]{64})'$", offline), one(r"^RELEASE_KEY_SPKI = '([A-Za-z0-9+/=]+)'$", offline))}
    require(len(keys) == 1, 'The two updaters contain different release keys')
    key, spki = keys.pop()
    require(sha(base64.b64decode(spki, validate=True)) == key, 'Release key fingerprint does not match the key')
    return {'browser': {'file': file, 'size': int(size), 'sha256': digest}, 'key': key,
            'offline': (one(r"^OFFICIAL_TARGET_FILE = '([^']+)'$", offline), one(r"^OFFICIAL_TARGET_SHA256 = '([0-9a-f]{64})'$", offline))}


def shipped_check(root):
    """The offline updater's own signature check, loaded from the files being released."""
    spec = importlib.util.spec_from_file_location('released_updater', root/'docs/offline/migrate_progress.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.pss_valid


def release_signature(root, profile, manifest):
    """The approved key must have signed the exact list of files in this release's ZIP."""
    target, pins, rel = profile['alignment_target'], updater_pins(root), root/'docs/releases'
    require(pins['key'] == profile['release_key'], 'Release key differs from the approved key')
    require(pins['key'] not in TEST_KEYS, 'A throwaway test key can never sign a release')
    require(pins['key'] not in RETIRED_KEYS, 'A replaced release key can never sign a new release')
    require(pins['browser'] == target and pins['offline'] == (target['file'], target['sha256']), 'Built-in updater fingerprint differs from the approved workbook')
    require((manifest['file'], manifest['sha256']) == (target['file'], target['sha256']), 'Manifest differs from the approved workbook')
    listing, signature = ((rel/f'v{manifest["version"]}_{n}').read_bytes() for n in (LIST, SIGNATURE))
    envelope = strict_json(signature)
    require('practice' not in envelope, 'A practice signature can never be in a release')
    require(set(envelope) == {'algorithm', 'keyId', 'signature'} and envelope['algorithm'] == 'RSA-PSS-SHA256' and envelope['keyId'] == pins['key'], 'Release list signed with another key or method')
    require(shipped_check(root)(listing, base64.b64decode(envelope['signature'], validate=True)), 'Release list signature is not valid')
    with ZipFile(io.BytesIO((rel/manifest['distribution']['file']).read_bytes())) as z:
        require((z.read(LIST), z.read(SIGNATURE)) == (listing, signature), 'The website and the ZIP carry different signed lists')
        signed = dict(reversed(line.split('  ', 1)) for line in listing.decode('utf-8').splitlines())
        require(signed == {n: sha(z.read(n)) for n in z.namelist() if n not in (LIST, SIGNATURE)}, 'The signed list does not match the ZIP contents')
    require(signed.get(target['file']) == target['sha256'], 'The signed list does not name the official workbook')


def verify_transitions(old, new, exceptions):
    require(set(old) <= set(new), 'Previously published ID lost')
    actual = sorted((pid, old[pid][0], new[pid][0]) for pid in old if old[pid][0] != new[pid][0])
    expected = []
    for r in exceptions:
        require(type(r) is dict and set(r) == {'id', 'from', 'to'} and all(type(v) is str and v for v in r.values()) and r['from'] != r['to'], 'Malformed transition approval')
        expected.append((r['id'], r['from'], r['to']))
    require(len({r[0] for r in expected}) == len(expected) and sorted(expected) == actual, 'Unapproved or unused cross-sheet ID transition')


def clean_progress(index, roles, sheets, blank_roles):
    observed = {}
    for pid, (sheet, _, personal) in index.items():
        blank = blank_roles.get(pid)
        if blank is not None:
            require(blank == {'sheet': sheet, 'role': roles[pid]} and roles[pid] in ('aggregate marker', 'excluded unitemized unit'), 'Historical role mismatch')
            observed[pid] = blank
        else:
            require(roles[pid] not in ('aggregate marker', 'excluded unitemized unit'), 'Unapproved historical role')
        require(all(v == 'Not Started' if f == 'status' and sheets[sheet] != 'future' and blank is None else not v for f, v in personal.items()), 'Public workbook contains nondefault progress')
    require(observed == blank_roles, 'Missing historical role')
