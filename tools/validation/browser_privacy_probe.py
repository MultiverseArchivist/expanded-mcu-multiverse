"""Check in a real browser that the upgrade page keeps a workbook on the computer.

The first case deliberately sends one harmless synthetic request that must be stopped and recorded. If the monitor
misses it, no other case is run. The rest cover file selection, both manual upgrades and a damaged workbook.
Synthetic workbooks only. The automatic upgrade is covered by release_browser.py and browser_target_probe.py.
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import ce2c_regression as t
from browser_guard import launch_options, preflight, release_target, require, verify_launched_browser
from browser_observer import CONTROL_BODY, CONTROL_PATH, Observer, page_files, signed_files, supervised
from qualification_https import https_server

CASES = ('monitor-control', 'select-only', 'manual-v310', 'manual-v300', 'damaged-workbook')
NOTE = 'SYNTHETIC-PRIVATE-NOTE'
LINK = 'https://example.invalid/SYNTHETIC-PRIVATE-LINK'
REPORT, WORKBOOK = 'Migration_Report.json', 'Community_Migrated.xlsx'


def make_input(root, case, folder):
    version = '3.0.0' if case == 'manual-v300' else '3.1.0'
    original = next((root / 'docs/releases').glob(f'*_v{version}_*.xlsx'))
    old = folder / 'old.xlsx'
    progress = {'MCU-000001': {'status': 'Completed', 'completed_on': '2026-11-02', 'rating': 8.5}}
    if case == 'damaged-workbook':
        old.write_bytes((NOTE + ' this is not a workbook').encode())
    else:
        t.synthetic(original, old, {**progress, 'MCU-000002': {'legacy_notes': NOTE, 'legacy_access': LINK}})
    return version, original, old, progress


def run_case(browser, root, target, case, folder, base, received, engine, journal):
    row = {'case': case, 'status': 'FAIL', 'records': []}
    phases, downloads = {'load': page_files(root / 'docs', 'update.html')}, []
    watch = Observer(base, root / 'docs', engine, journal, received, case, signed_files(root / 'docs'), control=case == 'monitor-control')
    row['records'] = watch.events
    try:
        version, original, old, progress = make_input(root, case, folder)
        before = {p: t.sha(p) for p in (original, old, target)}
        page = watch.open(browser)
        try:
            watch.goto('update.html')
            if case == 'monitor-control':
                watch.phase = 'control'
                sent = page.evaluate("async ([path, body]) => { try { await fetch(path, { method: 'POST', body }); return true; } catch { return false; } }", [CONTROL_PATH, CONTROL_BODY])
                if sent is not False:
                    watch.violation('the deliberate request was not stopped')
                    raise ValueError('the deliberate request was not stopped')
            else:
                watch.phase, phases['select'] = 'select', []
                page.locator('#old').set_input_files(old)
                if case != 'select-only':
                    page.locator('input[value=local]').check()
                    page.locator('#local').set_input_files(target)
                    page.locator('#baseline').set_input_files(original)
                    watch.settle()
                    watch.phase, phases['submit'] = 'submit', signed_files(root / 'docs')
                    page.locator('#run').click()
                    page.locator('#run:not([disabled])').wait_for(timeout=120000)
                    page.locator('#results').wait_for(timeout=5000)
                    offered = page.locator('#file-link').get_attribute('href') is not None
                    require(offered == (case != 'damaged-workbook'), 'wrong result for this workbook')
                    downloads.append(REPORT)
                    watch.save('#report-link', folder / REPORT)
                    if offered:
                        downloads.append(WORKBOOK)
                        watch.save('#file-link', folder / WORKBOOK)
                else:
                    watch.settle()
                    require(page.locator('#results').is_hidden() and all(page.locator(x).get_attribute('href') is None for x in ('#file-link', '#report-link')), 'a result appeared before the upgrade was started')
        finally:
            watch.close()
        if downloads:
            report = json.loads((folder / REPORT).read_text(encoding='utf-8'))
            row['result'] = report['result']
        if WORKBOOK in downloads:
            row['workbook'] = t.structural_verify(target, folder / WORKBOOK, progress)
            require({x['id'] for x in report['moved']} == t.TARGETS[t.sha(target)]['moves'][version] and not report['removed'], 'wrong moved or removed entries')
            require(all(m in json.dumps(report) for m in (NOTE, LINK)), 'the private test values never reached the local report, so their absence elsewhere proves nothing')
        require(all(t.sha(p) == h for p, h in before.items()), 'an input file changed')
        row['monitor'] = watch.judge(phases, downloads, markers=(NOTE, LINK))
        wanted = 'CONTROL-PASS' if case == 'monitor-control' else 'PASS'
        require(row['monitor']['status'] == wanted, 'monitor: ' + str(row['monitor']))
        row['status'] = wanted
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
            received = []
            with tempfile.TemporaryDirectory(prefix='mcu-privacy-') as scratch, https_server(root / 'docs', a.tls_receipt, a.tls_receipt_sha256, approval, a.engine, received=received) as base, sync_playwright() as pw:
                browser = getattr(pw, a.engine).launch(**launch_options(a.engine))
                try:
                    result['browser_runtime'] = verify_launched_browser(browser, a.engine)
                    for case in CASES:
                        folder = Path(scratch) / case
                        folder.mkdir()
                        row = run_case(browser, root, target, case, folder, base, received, a.engine, journal)
                        result['tests'].append(row)
                        print(a.engine, case, row['status'], row.get('error', ''), flush=True)
                        require(case != 'monitor-control' or row['status'] == 'CONTROL-PASS', 'the monitor did not prove itself, so nothing else was run')
                finally:
                    browser.close()
            if [r['status'] for r in result['tests']] == ['CONTROL-PASS'] + ['PASS'] * (len(CASES) - 1):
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
