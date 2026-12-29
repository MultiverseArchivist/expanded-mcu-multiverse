"""Disposable v3.1.0-era repository fixture for the historical gate and transition tests.

TEST ONLY. The published v3.0.0 and v3.1.0 assets and the v3.1.0 release manifest are
authenticated against the fixed identities below. Text, code and path pins are derived
from the fixture itself, so they are not approval evidence. The generated profile and
allowlist exist only in the temporary fixture and never replace the active controls.
The fixture runs its own byte-identical copy of the actual validate.py.
"""
import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile
from validate import PROFILE, ROOT, require, sha

WORKBOOKS = {
    'MCU_Expanded_Multiverse_Community_v3.0.0_252142NOV26_CST.xlsx': 'ba4d079841d40e34f59520f8ca43cd3b75344eafa31820b033cd8f9d3a4df8fe',
    'MCU_Expanded_Multiverse_Community_v3.1.0_301018NOV26_CST.xlsx': '187a7ccb869321a0d9581e6819f742e7485de06088c6d49ca925f84978f41758'}
DISTRIBUTIONS = {
    'MCU_Community_v3.0.0_Distribution.zip': 'bcb59c7f8c892f84402f60491738383f2880c9153b4b45d7bb654a2539b09c2f',
    'MCU_Community_v3.1.0_Distribution.zip': '2cc956f506224411a5efd1ca6474b4a93a38fff21d2e89cbf25bdd9eeb238489'}
# Offline files that legitimately differ from the immutable v3.1.0 archive in development mode.
ARCHIVED_OFFLINE = {'UPGRADE.md': 'f900499c4fd21c4695d56b0e1d6774c5c2115211530c31a0ba157b4ebc4e79a8',
                    'migrate_progress.py': '9d8f9a069ac8911d91339380775ffcd07a8318ead4699137559b8af8110f3f85'}
MANIFEST_SHA = '1aa9045b6e0db2f34bdb32ebf09954b557f85b9baf7edad64aa912c6af6876f7'
MANIFEST = {
    'version': '3.1.0', 'file': 'MCU_Expanded_Multiverse_Community_v3.1.0_301018NOV26_CST.xlsx',
    'sha256': WORKBOOKS['MCU_Expanded_Multiverse_Community_v3.1.0_301018NOV26_CST.xlsx'], 'releaseDate': '2026-11-30',
    'inventory': {'main': 731, 'optional': 114, 'documentary': 145, 'future': 22},
    'distribution': {'file': 'MCU_Community_v3.1.0_Distribution.zip', 'sha256': DISTRIBUTIONS['MCU_Community_v3.1.0_Distribution.zip']},
    'compatibility': {'format': 'XLSX',
                      'tested': 'Structural QA; Python and Chromium migration; maintainer Excel, Calc and staged desktop/mobile browser acceptance',
                      'excel': 'Microsoft Excel and LibreOffice Calc acceptance passed on the release candidate.'},
    'releaseNotes': 'v3.1.0.md'}
CONTROLS = ('tools/validation/profile.json', 'tools/validation/allowed_paths.json')


def snapshot(root):
    return {p.relative_to(root).as_posix(): sha(p.read_bytes()) for p in sorted(root.rglob('*'))
            if p.is_file() and p.relative_to(root).parts[0] != '.git' and '__pycache__' not in p.parts}


def reseal(root):
    rows = {n: h for n, h in snapshot(root).items() if n != 'SHA256SUMS.txt'}
    (root/'SHA256SUMS.txt').write_text(''.join(h+'  '+n+'\n' for n, h in rows.items()), encoding='utf-8')


def build(destination, source=ROOT):
    """Create the fixture in a new directory outside the source repository."""
    source, root = Path(source).resolve(), Path(destination).resolve()
    require(not root.exists() and not root.is_relative_to(source), 'Fixture must be a new directory outside the repository')
    shutil.copytree(source, root, ignore=shutil.ignore_patterns('.git', '__pycache__', '*v3.2.0*', '*v3.3.0*'))
    rel = root/'docs/releases'
    # The v3.2.0 and v3.3.0 files are left out above, so the fixture's pages must not link to them.
    for page in (root/'docs').glob('*.html'):
        page.write_text(re.sub(r' href="releases/[^"]*v3\.[23]\.0[^"]*"', '', page.read_text(encoding='utf-8')), encoding='utf-8')
    for name, digest in {**WORKBOOKS, **DISTRIBUTIONS}.items():
        require(sha((rel/name).read_bytes()) == digest, 'Historical asset identity mismatch: '+name)
    with ZipFile(rel/MANIFEST['distribution']['file']) as z:
        for name, digest in ARCHIVED_OFFLINE.items():
            require(sha(z.read(name)) == digest, 'Archived offline identity mismatch: '+name)
    manifest = (json.dumps(MANIFEST, indent=2)+'\n').encode()
    require(sha(manifest) == MANIFEST_SHA, 'Historical release manifest identity mismatch')
    (rel/'latest.json').write_bytes(manifest)
    profile = {k: copy.deepcopy(PROFILE[k]) for k in ('inventory_sheets', 'id_headers', 'personal_headers', 'title_headers', 'vendor')}
    profile.update(
        test_only_fixture='Not release approval', profile_version=1, approved_release='3.1.0',
        approved_workbooks={n: copy.deepcopy(PROFILE['approved_workbooks'][n]) for n in WORKBOOKS},
        approved_distributions={n: copy.deepcopy(PROFILE['approved_distributions'][n]) for n in DISTRIBUTIONS},
        approved_inventory={v: copy.deepcopy(PROFILE['approved_inventory'][v]) for v in ('3.0.0', '3.1.0')},
        development_only_offline_divergence={n: {'archived_sha256': h, 'development_sha256': sha((root/'docs/offline'/n).read_bytes())}
                                             for n, h in ARCHIVED_OFFLINE.items()})
    for group, expected in (('approved_workbooks', WORKBOOKS), ('approved_distributions', DISTRIBUTIONS)):
        require({n: row['sha256'] for n, row in profile[group].items()} == expected, 'Active historical pin mismatch')
    binaries = {'docs/releases/'+n for n in (*WORKBOOKS, *DISTRIBUTIONS)}
    files = snapshot(root)
    profile['approved_public_text_and_code'] = {n: h for n, h in files.items() if n not in {*binaries, *CONTROLS, 'SHA256SUMS.txt'}}
    (root/CONTROLS[0]).write_text(json.dumps(profile, indent=2)+'\n', encoding='utf-8')
    (root/CONTROLS[1]).write_text(json.dumps(sorted(files), indent=2)+'\n', encoding='utf-8')
    reseal(root)
    require((root/'tools/validation/validate.py').read_bytes() == (source/'tools/validation/validate.py').read_bytes(), 'Gate implementation differs')
    return root


def gate(root, development=True):
    """Run the fixture's own, unmodified gate command. Returns (accepted, mode or rejection reason)."""
    command = [sys.executable, '-B', str(Path(root)/'tools/validation/validate.py')]+(['--development'] if development else [])
    r = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if r.returncode == 0:
        result = json.loads(r.stdout)
        require(result['status'] == 'PASS', 'Unexpected gate output')
        return True, result['mode']
    require(r.returncode == 1 and r.stderr.startswith('FAIL: '), 'Gate did not finish normally: '+r.stderr[-500:])
    return False, r.stderr[6:].strip()


def require_clean(root):
    """Clean precondition: accepted for staged checks, still refused for publication."""
    accepted, mode = gate(root)
    require(accepted and mode == 'development only', 'Clean historical fixture rejected: '+mode)
    accepted, reason = gate(root, development=False)
    require(not accepted and reason.startswith('Development-only profile'), 'Historical fixture must not pass publication: '+reason)
