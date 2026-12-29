# Release checks

These checks use public release files and made-up progress only. Never put a Personal Master, real viewing records, test output or a private key in this repository.

A PASS here is not approval to publish. The Owner approves the exact files, by the fingerprint of `SHA256SUMS.txt`, outside this repository.

## Checks without a browser

Python 3.10 or later and Node.js 20 or later, from the repository root. No network and no extra packages are needed. The browser guard's own tests need Linux.

| Command | What it proves |
| --- | --- |
| `python3 -B tools/validation/validate.py --approved-manifest-sha256 HASH` | **The release gate.** Every file, workbook, ZIP and page is exactly what was approved, and the approved key signed the ZIP's contents. |
| `python3 -B tools/validation/test_successor_controls.py` | The gate stops each kind of wrong key, signature, list, workbook or ZIP. |
| `node --test tools/validation/test_release_signature.mjs` | The website and offline signature checks agree, and refuse altered lists, other keys and other methods. It makes throwaway keys in memory. |
| `python3 -B tools/validation/test_release_alignment.py` | Pages, guides, ZIP, licenses and both updaters name the same files, and an interrupted upgrade leaves nothing that looks finished. |
| `python3 -B tools/validation/ce2c_regression.py --target WORKBOOK --results FILE` | Offline upgrades from v3.0.0, v3.1.0, v3.2.0 and the same edition keep all progress and change nothing else. |
| `node tools/validation/ce2c_js_unit.mjs WORKBOOK FILE` | The website's migration code, function by function. |
| `python3 -B tools/validation/test_gate.py` | The gate rejects eight unapproved changes to a disposable v3.1.0 copy. |
| `python3 -B tools/validation/integration_transition.py --results FILE` and `offline_historical.py FILE` | Older editions: moved entries, damaged workbooks and unsafe input. |
| `python3 -B tools/validation/test_browser_guard.py`, `test_browser_observer.py` and `test_https_framing.py` | The browser tests' own safeguards. |

`WORKBOOK` is the current workbook in `docs/releases/`. `FILE` is a new results file outside the repository.

## Approval records

`profile.json` lists the approved editions, fingerprints, formulas, counts, release key and text files. `allowed_paths.json` lists every allowed file. `activation` stays `PROPOSED` until the Owner approves the finished files, and the gate refuses a proposed profile. Review both files as trust decisions. Do not regenerate them from a candidate that nobody has reviewed.

New sheets, package parts, columns, formulas, moved entries or removed entries each need a reviewed change to the profile.

Tests that need an altered or older upgrade target run `test_only_target.py`, which turns off the updater's own checks in memory. It is not on the website or in the release ZIP. The shipped updaters have no such switch.

## Browser checks

These run Chromium and Firefox against the real pages with Playwright 1.66.1. Do not use Playwright 1.65.3 with Node.js 26.14.0 again.

`browser_guard.py` refuses to start unless it finds Linux x64, an ordinary account without privileges, loopback-only networking, a clean environment, read-only files, and the approved manifest, workbook, Playwright and browser fingerprints. Never weaken it to get a result. A blocked run is not a pass.

`disposable_tls.py` makes two-hour certificates for loopback addresses only. The programs then run in this order for each browser:

1. `browser_privacy_probe.py` sends one harmless request that must be stopped and recorded. If that fails, nothing else runs. It then checks that a workbook and private test values never leave the page.
2. `browser_tls_probe.py` checks that three bad certificates are refused.
3. `browser_target_probe.py` checks that altered workbooks, lists and signatures are refused.
4. `release_browser.py` upgrades v3.2.0 and v3.1.0 with the automatic download, and v3.0.0 with a selected workbook.

`browser_observer.py` watches every request, response, download and header. PASS means everything matched the expected list. FAIL means something unexpected was seen. HOLD means the evidence is incomplete. An interrupted run is never retried or counted as a pass.

## Hosted workflow

`.github/workflows/validate.yml` runs only for a push to `release/v3.3.0`, by the approved maintainer, at the approved commit, in this repository or one named private test repository. It needs separate approval variables for the browser job. It has read-only access, uses no secrets, uploads no files and publishes nothing. It cannot undo a push, so check the files before pushing.

These checks do not replace opening the workbook in desktop Excel and LibreOffice Calc.
