# Keep your progress when you upgrade

The offline upgrader uses Python’s standard library; its documented minimum technical compatibility is Python 3.9. Python 3.9 and 3.10 no longer receive upstream security fixes. Use a fully patched, upstream-supported Python installation from [python.org](https://www.python.org/downloads/) or a trusted operating-system vendor. Check the [current Python lifecycle](https://devguide.python.org/versions/). Prefer a maintained stable version that has passed project migration tests; the minimum is not a security recommendation and not every Python version or operating system has been tested. This guide covers upgrades from v3.0.0, v3.1.0 and v3.2.0 to the v3.3.0 workbook built 2026-12-26. If you already use v3.3.0, no migration is needed. See README for tested versions and limitations. No workbook macros, external workbook links, pip dependencies or uploads are required for offline migration.

1. Save and close your current Community workbook. Keep this copy as a backup.
2. Extract the whole v3.3.0 release ZIP and keep its files together. Use its `MCU_Expanded_Multiverse_Community_v3.3.0_262215DEC26_CST.xlsx` as the target. The upgrader checks that its SHA-256 is `d2ba6e5d111898d16086b595e32c8160e24a337f172048209dcbee2be379b11d`, and that the maintainer’s signature on `SHA256SUMS.txt` covers it. It stops if either check fails or if the target already has personal progress.
3. Copy your old workbook into the extracted folder. Open Terminal or PowerShell in that folder. Substitute your actual file names for the examples.

On Windows:

```powershell
py -3 migrate_progress.py "Old Community.xlsx" "MCU_Expanded_Multiverse_Community_v3.3.0_262215DEC26_CST.xlsx" --output "Upgraded Community.xlsx" --report "My Migration Report.json"
```

On macOS or Linux:

```sh
python3 migrate_progress.py "Old Community.xlsx" "MCU_Expanded_Multiverse_Community_v3.3.0_262215DEC26_CST.xlsx" --output "Upgraded Community.xlsx" --report "My Migration Report.json"
```

4. Open the report in a text editor. Check **review**, **removed**, and **missing_or_invalid_ids**. Duplicate IDs stop the migration and the report lists every duplicate location so you can correct a separate copy.
5. Open the upgraded workbook in Excel or Calc and check Dashboard and some recent entries before replacing your day-to-day copy. Force recalculation if necessary and save your personal upgraded copy. Retain the untouched fresh release as a backup.

## If an upgrade is interrupted

Your original workbooks are only read, never changed. If the upgrader is stopped, the computer shuts down, or the disk fills up, no upgraded workbook appears under the name you chose. That name is used only after both the workbook and its report are complete. A file named `unfinished-upgrade-….partial` may remain in your output folder after a forced stop. It can contain your progress, so keep it private and delete it, then run the same command again. If the upgrader says a file from an earlier run already has that name, move that file or choose another name.

In the browser, nothing is saved until you select **Download upgraded workbook**. If the page closes first, open it again and repeat the upgrade.

## Project IDs across releases

A Future or Canceled project that already has a permanent ID can be matched after it moves into another inventory, including a release checklist. The new edition supplies its title, release date, classification and runtime. When an older workbook has no project IDs on those sheets, the report flags that fact and the upgrader skips those project rows. If you edited them, review your copy manually.

## What transfers

The upgrader automatically transfers **status, ratings, and completion dates** for matching permanent content IDs, even if entries changed titles, dates, positions, or worksheets. New entries start with the new release’s default status and blank dates and ratings.

Column J contains **official planning estimates**. The upgrade uses the new edition’s estimates. Any edits you made to J stay in the old workbook. Keep a separate record of your actual viewing or reading times, personal notes, and customized links. The v3.3.0 workbook has no dedicated fields for these.

Optional and Documentary **Source / access reference** cells are official reference fields. The upgrader neither copies nor reports your edits to those cells, so review your old copy if you customized them. Changes in the old Main provider-link column can appear in the report for review. If you have an untouched older edition, add `--old-baseline "Untouched Old Community.xlsx"` to help identify edits to Main provider links, planning minutes, and official notes. The new workbook keeps its official metadata, formulas, and styling.

The migration report can contain personal notes, times, links, and dates. Keep it private. Choose a new filename for each output when repeating a migration.

The v3.3.0 upgrader selects the earliest unfinished entry (including In Progress or On Hold) on each released-content checklist after transferring progress by permanent ID. If all actionable entries are complete, the checklist opens at its first actionable row (or row 2 if no actionable entry exists). Dashboard and Marathon Hub retain A1; Version History retains the latest entry. Always use the authenticated utility distributed with the target edition; historical utilities are retained for historical releases, not recommended for new migrations.

The browser and offline updaters each contain the official workbook’s fingerprint and the maintainer’s public release key. They refuse any other workbook, and any release list without a valid signature. There is no option to turn the checks off. They cannot protect against a replaced updater, so get the release ZIP from the project website and compare the SHA-256 of `migrate_progress.py` with the release notes. The release key’s fingerprint is `b7e8198fb7ffe275cbca8ef94a2806d8cee658738e9735a32af94d2432d32271`. It is also published at thearchivistsatlas.com, which is a separate site. Keep your original workbook and migration report private.

## Supported input safety

Use ordinary Community Edition XLSX files. This utility rejects unsupported archive components (including macros, embedded objects and external workbook connections), malformed or duplicate members and excessive archive sizes. Ordinary HTTP(S) worksheet hyperlinks are allowed; they are not visited during migration. Standard worksheet, styles, shared strings, theme, document properties, calculation chain and dynamic-array metadata parts are supported. Your old workbook may also contain what Excel adds when you print, write a cell note or comment, or apply a sensitivity label. The upgrader does not read or copy these, so notes and comments stay in your old workbook, and the report says so. Other custom features (such as pictures, shapes or charts) may require keeping a separate original copy and contacting the maintainer. The limits per input are 25 MiB compressed, 512 members, 32 MiB per expanded member and 128 MiB total expanded data. These are resource bounds, not a guarantee against every hostile spreadsheet or memory exhaustion. Never enable macros or external content in an unfamiliar workbook. A blocked validation/processing result creates no upgraded workbook. The report identifies the rejected input or processing stage; replace a damaged target with a verified fresh download, omit a rejected optional comparison file, or retain your original and ask for help.

## Community Edition v3.3.0 eligibility

The target workbook remains authoritative for classification, parent-franchise/reporting IDs, asset roles, formula helpers and formatting. The upgrader matches permanent entry IDs, including records that move between released checklists. Historical aggregate markers and excluded unitemized units retain their own status, completion date and rating in the original checklist row; they do not become actionable and their progress is never assigned to individual episodes. Decimal ratings are supported. A historical progress count and the IDs/fields transferred are available in the private migration report (`historical_progress`). Legacy editions without an Asset role column continue to use their existing behavior. A role-aware released target with a missing or unknown asset role is rejected; use a verified fresh target. Opening positions skip historical rows; when all actionable rows are completed, the first actionable row is selected (or row 2 if there is no actionable row).

After upgrading, inspect the newly opened workbook under normal automatic calculation settings before forcing recalculation; verify report totals, historical exclusion, next-up navigation and ratings. Keep the original and the private migration report. Use the matching utility and guide supplied with the release. In LibreOffice Calc, type ISO dates normally (for example, 2024-02-29), without a leading apostrophe. Keep Ratings Insights column O minimally visible; do not hide it. Pasting may bypass validation, so review Link Integrity. 
