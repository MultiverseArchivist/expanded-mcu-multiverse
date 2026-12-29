"""Check in a real browser that the upgrade page refuses every workbook except the official one,
and every release list without a valid signature.

Serves a private copy of the website over the same guarded HTTPS as the other browser tests. Each case
changes only what is listed in CASES; update.html and its scripts are always the approved files.
Synthetic inputs only. No signing key is used.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import ce2c_regression as t
from browser_guard import file_sha, launch_options, preflight, release_target, require, verify_launched_browser
from browser_observer import Observer, page_files, signed_files, supervised
from qualification_https import https_server

DOWNLOAD_REFUSED = 'The official workbook could not be downloaded or verified.'
LOCAL_REFUSED = 'The workbook you selected to upgrade to is not the official blank Community Edition v3.3.0 workbook.'
SIGNATURE_REFUSED = 'The signature on this release could not be checked, so the upgrade did not start.'
# Case: (altered workbook or signed file to use, where it is used, expected message, or None when the upgrade must succeed)
CASES = {
    'official-download': (None, 'website', None),
    'one-byte-download': ('one-byte', 'website', DOWNLOAD_REFUSED),
    'edited-download': ('edited', 'website', DOWNLOAD_REFUSED),
    'edited-download-and-release-file': ('edited', 'website and latest.json', DOWNLOAD_REFUSED),
    'signed-list-changed': ('list', 'signed file', SIGNATURE_REFUSED),
    'signature-changed': ('signature', 'signed file', SIGNATURE_REFUSED),
    'one-byte-selected': ('one-byte', 'selected file', LOCAL_REFUSED),
    'edited-selected': ('edited', 'selected file', LOCAL_REFUSED),
}


def alter(official, kind, out):
    if kind == 'one-byte':  # Same size, so only the fingerprint can detect it.
        data = bytearray(official.read_bytes())
        data[len(data) // 2] ^= 1
        out.write_bytes(data)
    else:  # Still a valid workbook, with one visible text changed.
        changed = 0
        with zipfile.ZipFile(official) as source, zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as target:
            for info in source.infolist():
                data = source.read(info)
                if not changed and info.filename.startswith('xl/worksheets/') and b'>Dashboard<' in data:
                    changed += 1
                    data = data.replace(b'>Dashboard<', b'>Dashbord<', 1)
                target.writestr(info, data)
        require(changed > 0, 'altered workbook fixture is not different')
    require(file_sha(out) != file_sha(official), 'altered workbook fixture is not different')


def make_site(root, target, folder, case):
    kind, place, _ = CASES[case]
    site = folder / 'docs'
    shutil.copytree(root / 'docs', site)
    for p in [site, *site.rglob('*')]:
        p.chmod(0o700 if p.is_dir() else 0o600)
    selected = None
    if place == 'signed file':
        file = site / signed_files(site)[kind == 'signature']
        data = bytearray(file.read_bytes())
        data[-20] = ord('A') if data[-20] != ord('A') else ord('B')
        file.write_bytes(data)
    elif kind:
        altered = folder / 'altered.xlsx'
        alter(target, kind, altered)
        if place == 'selected file':
            selected = altered
        else:
            shutil.copyfile(altered, site / 'releases' / target.name)
        if place.endswith('latest.json'):
            manifest = site / 'releases/latest.json'
            release = json.loads(manifest.read_text(encoding='utf-8'))
            release['sha256'] = file_sha(altered)
            manifest.write_text(json.dumps(release, indent=2) + '\n', encoding='utf-8')
    return site, selected


def run_case(browser, root, target, old, case, folder, serve, engine, official, journal):
    site, selected = make_site(root, target, folder, case)
    expected = CASES[case][2]
    row = {'case': case, 'status': 'FAIL', 'records': []}
    received = []
    download = f'releases/{target.name}?sha256={official}'
    with serve(site, received) as url:
        watch = Observer(url, site, engine, journal, received, case, [*signed_files(site), download])
        row['records'] = watch.events
        try:
            page = watch.open(browser)
            try:
                watch.goto('update.html')
                watch.phase = 'select'
                page.locator('#old').set_input_files(old)
                if selected:
                    page.locator('input[value=local]').check()
                    page.locator('#local').set_input_files(selected)
                watch.settle()
                watch.phase = 'submit'
                page.locator('#run').click()
                page.locator('#run:not([disabled])').wait_for(timeout=120000)
                row['message'] = page.locator('#activity').inner_text()
                row['workbook_offered'] = page.locator('#file-link').is_visible() or page.locator('#file-link').get_attribute('href') is not None
                if expected is None:
                    require(row['workbook_offered'], 'the official workbook was refused, so refusals prove nothing')
                else:
                    require(row['message'].startswith(expected), 'the expected refusal message is missing')
                    require(not row['workbook_offered'] and page.locator('#results').is_hidden() and page.locator('#report-link').get_attribute('href') is None, 'an altered workbook produced a result')
            finally:
                watch.close()
            row['monitor'] = watch.judge({'load': page_files(site, 'update.html'), 'select': [], 'submit': [*signed_files(site), *([] if selected or CASES[case][1] == 'signed file' else [download])]})
            require(row['monitor']['status'] == 'PASS', 'monitor: ' + str(row['monitor']))
            row['status'] = 'PASS'
        except Exception as e:
            row['error'] = str(e)[:1000]
    return row


def main(journal):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--engine', choices=['chromium', 'firefox'], required=True)
    p.add_argument('--tls-receipt', type=Path, required=True)
    p.add_argument('--tls-receipt-sha256', required=True)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    root = Path(__file__).resolve().parents[2]
    approval = preflight(root)
    parent = a.output.parent
    if not a.output.is_absolute() or parent != parent.resolve(strict=True) or parent.is_relative_to(root) or parent.stat().st_uid != os.getuid() or parent.stat().st_mode & 0o077:
        p.error('Private owner-controlled evidence directory outside repo required')
    _, target = release_target(root, approval['target_sha256'])
    result = {'engine': a.engine, 'approval': approval, 'tls_receipt_sha256': a.tls_receipt_sha256, 'status': 'FAIL', 'tests': []}
    with a.output.open('x', encoding='utf-8') as out:
        try:
            from playwright.sync_api import sync_playwright
            with tempfile.TemporaryDirectory(prefix='mcu-target-') as scratch, sync_playwright() as pw:
                old = Path(scratch) / 'old.xlsx'
                t.synthetic(next((root / 'docs/releases').glob('*_v3.1.0_*.xlsx')), old, {'MCU-000001': {'status': 'Completed', 'completed_on': '2026-11-02', 'rating': 8.5}})
                browser = getattr(pw, a.engine).launch(**launch_options(a.engine))
                try:
                    result['browser_runtime'] = verify_launched_browser(browser, a.engine)
                    for case in CASES:
                        folder = Path(scratch) / case
                        folder.mkdir()
                        serve = lambda site, received: https_server(site, a.tls_receipt, a.tls_receipt_sha256, approval, a.engine, received=received)
                        row = run_case(browser, root, target, old, case, folder, serve, a.engine, approval['target_sha256'], journal)
                        result['tests'].append(row)
                        print(a.engine, case, row['status'], row.get('error', ''), flush=True)
                finally:
                    browser.close()
            if len(result['tests']) == len(CASES) and all(r['status'] == 'PASS' for r in result['tests']):
                result['status'] = 'PASS'
        except Exception as e:
            result['error'] = str(e)[:2000]
        finally:
            json.dump(result, out, indent=2)
            out.write('\n')
    journal.add({'event': 'runner-finished'})
    return 0 if result['status'] == 'PASS' else 1


if __name__ == '__main__':
    sys.exit(main(supervised(__file__)))
