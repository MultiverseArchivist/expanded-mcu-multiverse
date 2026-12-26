# Public release validation (GH-008 / BL-016)

This is one shared validation interface for GitHub and Community Edition, not a second migration engine. It validates approved public artifacts only. Never copy a Personal Master or real marathon records into this repository or CI. `profile.json` lists exactly which published editions are accepted.

## Commands (Python 3.10+, run at repository root)

```
python -B tools/validation/validate.py
python -B tools/validation/test_gate.py
python -B tools/validation/regression.py
```

The standard-library suite needs no network. It generates synthetic test inputs in a temporary directory from the immutable public editions and the reviewed fictional progress specification. It independently checks target records by ID, official content, formulas, preserved non-sheet parts, calculation flags/caches and opening positions. It compares canonical progress digests across runs. An existing, extracted, verified v3.1.0 acceptance kit can be supplied with `--kit PATH` (keep it outside the repository). Use `--case duplicate_target` etc. to isolate failures. `--results PATH` writes JSON outside the repository. Results distinguish PASS, FAIL, BLOCKED and NOT TESTED. An attempted blocked browser run or failed test returns nonzero. Offline-only mode intentionally reports browser NOT TESTED.

For v3.2.0 focused browser acceptance use `release_browser.py` only after SEC-01D approval and the isolated Linux procedure below. The older regression harness is historical and cannot silently test a different automatic latest target. All browser entry points require the common guard. Chromium is not Edge; automation is not native application acceptance.

## Approval profile and file integrity

`profile.json` stores explicit approved byte hashes, workbook part/sheet inventories, formula signatures, semantic header aliases and expected counts. `allowed_paths.json` is the exact repository path inventory; `SHA256SUMS.txt` must cover every allowed file except itself. The approval profile is a reviewed trust input, not something that should be automatically regenerated from an untrusted candidate. Update it only after the Community Edition/Personal Master schema handoff and maintainer privacy/content review. Do not copy data from Personal Master into it. New workbook sheets, package parts, columns, nonempty shared strings, changed formulas, cross-sheet ID moves or removals require explicit review and profile revision. Current implementation recognizes the existing approved schema, not hypothetical franchise/series/retired identifiers. The synthetic historical regression remains fixed at v3.0.0 -> v3.1.0; add new approved version-pair specifications rather than changing historical expected values. Present verifier uses names/header aliases, not sheet numbers or fixed ID column letters. The migration engines are unchanged.

Run the gate on the exact staged export *before* pushing. Manifest integrity alone is not approval. The public allowlist plus independent hashes prevent unreviewed files, modified content at existing published paths, and nested distribution changes. Privacy gates cannot certify that new legitimately approved text contains no private information. Review new policy/code/text and profiles, inspect archive contents, and use an isolated public-only checkout. CI runs after commits are uploaded; it cannot undo disclosure in Git history. Do not publish QA logs, fixtures or private artifacts.

## BL-016 coordination

Share the profile contract, fixtures, expected counts and JSON result statuses. BL-016 owns workbook release ordering, source-to-public reconciliation, reference correctness, runtime/completion reporting and native calculation acceptance; GH-008 runs shared public checks, browser/offline parity and release consistency. A single public-only approved handoff should supply versioned schema, expected formulas/IDs/classifications, public data fields and native calculation expectations. No current rule permits auto-reassignment of IDs or retirement mapping. Keep future series/franchise keys independent from permanent entry IDs.

## Hosted workflow

`.github/workflows/validate.yml` is a non-deploying workflow using read-only contents permission, no secrets, no credential persistence, no artifacts uploaded, GitHub-hosted runners, no deployment, and a pinned checkout commit. Its only trigger is described under SEC-01D below. Review action and test dependencies (including transitive wheel hashes and runner availability) before enabling required checks. Do not run untrusted PRs on a personal self-hosted machine. The browser install requires network; no new network dependency in the shipped site.

### Staged input-security regression (Phase 4B)

`security_fixtures.py` generates versioned, harmless synthetic cases from approved public releases. The existing shared `regression.py` runs them in the Python and browser workflows; no Personal Master data is used. Archive-resource cases forge declared sizes or counts without creating large expanded payloads. `--case hyperlink_source` checks an ordinary HTTP(S) source hyperlink; `--case hyperlink_target` checks that an ordinary worksheet hyperlink and relationship are preserved in a manually chosen target. The fixture policy must be reviewed when the approved schema changes. No new production dependency was added.

The historical v3.1.0 distribution remains immutable, while the staged offline script and instructions change. The default publication gate refuses a development-only profile. Do not regenerate approval hashes automatically from a candidate. Review the validator, workflows, profile and allowlist outside the candidate. The browser test dependencies are pinned by hash. No deployment or secret access is needed.

### Browser runner diagnostics

The shared browser runner now uses separate monitored contexts for interface communication, core migration and each recovery path, with one request interceptor per context and orderly unroute/close. Recovery uses CSP-compatible locator assertions and tests manual recovery on the same page. Structured diagnostics record unexpected requests, uncaught page errors, route errors, request failures and deliberately tampered responses. Recovery checks require all diagnostic error lists to be empty; core and interface checks retain request-failure diagnostics without automatically treating cancelled navigation as a privacy violation. Use `--browser chromium --browser-only --targeted --results ../phase4c-chromium.json` (repeat for Firefox) to retest interface and recovery without repeating core migration. Privacy checks cannot pass on an unexercised or failed workflow merely because diagnostic lists are empty. Full browser CI continues to run all cases. No security policy or migration engine changes are needed. The new runner requires local browser acceptance before release.

## Existing-schema transition regression (CE integration preparation)

The separate integration-preparation candidate adds `integration_transition.py` to exercise two previously untested synthetic ID-placement transitions using the existing immutable v3.0.0 and v3.1.0 public workbooks. No actual release classification or future schema is changed. Run after exact development-profile approval, or in a disposable proposed-profile review workspace only:

```
python -B tools/validation/integration_transition.py --results ../historical-transition-results.json
```

Optionally supply `--kit PATH` to use the verified historical acceptance kit, or `--case cross_classification` / `--case project_without_progress_fields` to run individual cases. The tests independently verify IDs, copied personal fields, target metadata/styles/formulas, navigation and source integrity using the shared regression verifier. The first checks two IDs moving between released checklists. The second deliberately places a completed synthetic ID on the existing Future Releases sheet, which has no dedicated status, rating or completion-date fields: the legacy upgrader reports these values for review rather than preserving them in workbook cells. A PASS for the second test confirms this legacy limitation, **not** acceptance of future historical eligibility behavior. Neither test establishes future reporting eligibility, new identifier namespaces, retirement semantics or actual CE v3.2.0 compatibility.

Await the separately approved public-only CE schema and sanitized target before extending migration or reporting rules. In particular, the current publication validator rejects all cross-sheet moves and lost published IDs. Future approved per-ID classification transitions and any retirement policy must be separately reviewed; do not regenerate approvals from an unreviewed workbook or disable the gate. No new production dependencies, runtime migration changes or live configuration are included here. Keep test outputs and synthetic workbooks outside the repository.

## CE-2C checkpoint migration integration

The independent accepted Phase4B repository and the CE integration-preparation candidate remain immutable. This separate candidate adds actual CE-2C migration tests against the external accepted public XLSX (verified SHA-256 in the script), using only generated synthetic progress.

Run individual cases to avoid long execution timeouts; write reports outside the repository:

```
python -B tools/validation/ce2c_regression.py --target /path/to/accepted-CE-2C.xlsx --case v310 --results ../ce2c-v310.json
python -B tools/validation/ce2c_regression.py --target /path/to/accepted-CE-2C.xlsx --case v300 --results ../ce2c-v300.json
python -B tools/validation/ce2c_regression.py --target /path/to/accepted-CE-2C.xlsx --case ce2c --results ../ce2c-roundtrip.json
python -B tools/validation/ce2c_regression.py --target /path/to/accepted-CE-2C.xlsx --case invalid_role --results ../ce2c-invalid.json
```

The remaining cases are `blank_role`, `unexpected_component`, `external_relationship`. Historical commands accept `--browser chromium` or `--browser firefox` only in an independently approved isolated Linux environment, and `--compare-python` pointing to a matching case JSON. No custom executable overrides are permitted. The browser harness uses the real manual-target workflow; it rejects unexpected network requests and records page errors. Historical browser execution now requires separate authorization and the SEC-01D guard; custom executables are prohibited. Do not repeat closed CE-2C acceptance for this release. A browser-startup block is not a test pass. The structural verifier checks IDs and personal values, complete target sheet trees excluding only permitted progress-cell changes, stale formula caches and intended navigation attributes; all other package parts must be unchanged. It does not evaluate formulas in a native spreadsheet application.

The schema requires explicit valid roles for released target records when a role column is present; project lifecycle roles are not interpreted as released eligibility. Legacy targets retain their original behavior. The additional worksheet part-name allowance is limited to the three CE-2C parts and their worksheet relationship counterparts, with existing type/relationship and size checks retained. Final CE-3 workbook approval, exact profile review, matching distribution assets, final strict gate and native/browser acceptance remain mandatory.

Optional Node unit checks (standard library plus the already bundled JSZip; no new dependency):

```sh
node tools/validation/ce2c_js_unit.mjs /path/to/accepted-CE-2C.xlsx ../ce2c-js-results.json
```

These run the actual browser source functions for ZIP preflight/bounded CRC, decimal values, target-role rejection, historical progress and navigation. Logic tests use small DOM-shaped doubles, not actual browser XML parsing or browser release acceptance.

## SEC-01D: mandatory browser isolation and strict hosted release gate

Browser execution needs explicit residual-risk and environment approval for each release. Retain Playwright 1.65.3 and Greenlet 3.5.6 with the existing wheel hashes. The accepted Windows installation is historical evidence only; CVE-2026-137197 affects the bundled Windows command execution path. Do not launch browsers on Windows with this dependency set. Use a disposable Linux x64 VM, fully patched Ubuntu 24.04, CPython 3.12/3.13, a dedicated nonprivileged account, no host shares/credentials/personal inputs, read-only authenticated repository and locked environment, and a loopback-only network namespace. Provision dependencies separately, then disconnect external networking before execution. `browser_guard.py --inventory-cache PATH` records the downloaded browser cache without launching browsers. Browser downloads and OS packages are not wheel-locked; separately approve their actual Linux cache inventory and browser metadata before execution. Never copy administrative attestations or internal results into the repository.

All browser entry points call the guard before importing Playwright or opening the local server. The guard checks Linux x64, non-root identity, no-new-privileges, zero process capabilities, a scrubbed environment, loopback-only networking, exact externally approved repository manifest and target, installed dependency/browser metadata, approved browser cache and read-only inputs. Chromium explicitly enables its sandbox and requires observed renderer process evidence before loading release content. A blocked guard, unsupported sandbox or unavailable binary is a failure to obtain acceptance, never an invitation to disable safeguards. Firefox sandbox completeness, hypervisor containment, absence of host mounts/credentials, and actual administrative authorization require independent confirmation; an environment variable is not proof of them.

`release_browser.py --root PATH --output PRIVATE_EXTERNAL_PATH --engine chromium` (repeat for firefox) is the focused v3.2.0 runner: v3.1.0 automatic latest and v3.0.0 manual target, synthetic fixtures only. It derives release filenames from the authenticated manifest but requires the independently approved target and repository-manifest SHA-256. It does not approve the trust profile. The historical `regression.py` now defaults to strict publication gating; `--development` is an explicit offline-only diagnostic and cannot constitute release acceptance. The legacy browser harness is not a substitute for v3.2.0 focused tests.

`browser_observer.py` is the one monitor that every v3.2.0 browser test uses. It compares each request, response, redirect, download and header with an exact expected list, and separately with what the test server received. PASS means everything matched. HOLD means the evidence is incomplete, and any violation already seen is still reported. An interrupted run is never retried or counted as a pass. It cannot see traffic outside the page and the test server; the loopback-only network contains that.

`browser_privacy_probe.py` runs first for each engine. It sends one harmless synthetic request that must be stopped and recorded; if that fails, nothing else runs. It then checks file selection, both manual upgrades and a damaged workbook, and that private test values appear only in the local report. `test_browser_observer.py` tests the monitor's rules without a browser.

Hosted validation runs only for a push to `release/v3.2.0` in the canonical repository, or in one private test repository named in its settings, by the independently approved maintainer, at the exact authorized commit. No contributor PR trigger, privileged PR context, schedule or manual-dispatch shortcut. The normal strict validator must report `mode=publication` before provisioning and running browsers. Both browser cases per engine are mandatory in the aggregate `SEC-01D strict release acceptance` job, which fails if any prerequisite is failed, skipped or cancelled. The workflow requires separately configured exact approval variables (see internal procedure); no browser approval means no browser execution. Provision under an unprivileged dedicated account; create the loopback-only namespace using controlled guest-administrator setup, no automatic privileged Playwright install-deps. Run the test process with a clean environment and no-new-privileges. If hosted isolation or sandbox support cannot be established, stop and return the blocker; no fallback to weaker execution.

Do not configure required checks until a successful authorized hosted run establishes the actual check identity/source and PR head/base association, and PUB-01 recovery compatibility is independently approved/rehearsed. Exact v3.1.0 restoration removes this workflow; it cannot be assumed to report new checks. Do not merge to obtain a check or temporarily disable protections without separate recovery authorization.

## Method A alignment: exact v3.2.0 workbook

`docs/releases` now stages the exact published December 18 workbook (`181209DEC26`) in place of the earlier staged build, with a regenerated integrated distribution. `profile.json` and `allowed_paths.json` are reviewed and approved separately from the files they pin.

```
python -B tools/validation/test_method_a_alignment.py
python -B tools/validation/ce2c_regression.py --target docs/releases/MCU_Expanded_Multiverse_Community_v3.2.0_181209DEC26_CST.xlsx --results ../v320-python.json
node tools/validation/ce2c_js_unit.mjs docs/releases/MCU_Expanded_Multiverse_Community_v3.2.0_181209DEC26_CST.xlsx ../v320-js.json
```

`test_gate.py` and `integration_transition.py` keep their historical v3.0.0 and v3.1.0 cases. `legacy_fixture.py` builds a disposable v3.1.0-era tree for them from authenticated public assets, with test-only path and text pins. The actual gate must accept that clean tree in development mode and refuse it for publication before any case runs. The fixture controls are never written to this repository and approve nothing.

`LICENSING.md` is byte-identical here and in the distribution. Its local links use `licenses/`, which exists in both places; the alignment test checks those links and requires the `docs/licenses/` website copies to match.

The regression accepts only the two pinned targets and keeps separate expectations for each. For v3.2.0, the `ce2c` case is a same-edition round trip: it confirms no additions, moves or removals. It is a safety check, not a required migration, because an exact v3.2.0 workbook does not need one.

## Built-in official workbook check

Both updaters refuse any upgrade target that is not the official workbook. Tests that deliberately migrate into altered or historical targets run `test_only_target.py`, which replaces the check in memory. That file stays in `tools/validation`; it is not on the website or in the release ZIP. The shipped updaters have no switch, so `ce2c_regression.py --browser` expects altered targets to be refused by the page.

Release signing is deferred past v3.2.0. A successor profile must say so explicitly, as `"signed_metadata": {"deferred": "<decision reference>"}`. The gate then requires that no signed envelope exists, that production trust is unconfigured, and that both updaters contain the approved workbook's identity. Any other value still needs an approved envelope, payload and sequence.
