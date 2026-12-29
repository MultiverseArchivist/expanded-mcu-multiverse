# Release a new edition

Publishing, signing and creating a key are each the Owner's decision. Preparing a candidate approves nothing.

## 1. Prepare the files

1. Copy the approved blank-progress Community workbook and its public release notes into `docs/releases/`. Keep private workbooks and internal material outside this repository. Use file names made from letters, digits, periods, underscores and hyphens.
2. Update the official workbook's identity in both updaters. They must agree:
   - `docs/assets/update.js`: `OFFICIAL_TARGET` (file, size, SHA-256) and the `SIGNED_LIST` and `SIGNATURE` file names.
   - `docs/offline/migrate_progress.py`: `OFFICIAL_TARGET_VERSION`, `OFFICIAL_TARGET_FILE` and `OFFICIAL_TARGET_SHA256`.
3. Update the version and workbook fingerprint in the pages, guides, README, changelog and release notes. Update the offline updater's checksum in the release notes and on the updater page.
4. Finish every file that goes into the release ZIP. Any later change to one of them needs a new signature.

## 2. Sign the release list

The signature proves that a release came from the maintainer. It does not expire. Sign once for each new edition.

1. Write `SHA256SUMS.txt`: one line for every other file in the release ZIP, in the form `sha256`, two spaces, name.
2. The Owner signs that one file, offline, with the release key tool. The private key and its passphrase never enter this repository, a GitHub setting, a chat or an automated job.
3. Save the result as `SHA256SUMS.sig.json`. Put the list and the signature in the release ZIP, and the same two files in `docs/releases/` with the version in front of their names.
4. Put the ZIP's checksum on the homepage and changelog.

The public key and its fingerprint are in `docs/assets/signature.js` and `docs/offline/migrate_progress.py`. The fingerprint is also in [SECURITY.md](SECURITY.md), on the homepage and in the release notes. Release checks refuse the throwaway keys that are used while a candidate is built.

**If the private key is lost:** published releases stay valid. Nobody can recover it. Add the old fingerprint to `RETIRED_KEYS` in `tools/validation/successor_gate.py` and list it as replaced at https://thearchivistsatlas.com/key. Make a new key, and put its public half in both updaters with the next edition.

**If the private key may have been copied:** stop using it, and add its fingerprint to `RETIRED_KEYS`. Make a new key, publish an edition signed with it, replace the fingerprint everywhere it appears, and explain the change on the website. Copies of an older updater still trust the old key. Every run of the offline updater points to https://thearchivistsatlas.com/key, so list the replaced key there first, with the date and what to do. Also say it on the homepage and in the release notes.

## 3. Set the dates

- `releaseDate` in `docs/releases/latest.json` is the day the edition is published, in U.S. Central time. Set it in the last build before approval.
- The workbook build date is separate. It is in the workbook's file name and the release notes.
- If publication moves to another day, change `releaseDate`, rebuild the checksums and have the new manifest fingerprint approved. `latest.json` is not in the signed list, so no new signature is needed.

## 4. Finish and check

1. Update `docs/releases/latest.json`: version, inventory, workbook and ZIP names and checksums, compatibility text and release-notes name. The website does not read this file. The release checks do.
2. Run `python3 tools/fingerprint_assets.py` after any change to HTML, JavaScript, CSS, the icon or the bundled library, then run it again with `--check`.
3. Review and update `tools/validation/profile.json` and `allowed_paths.json`, then rebuild the repository `SHA256SUMS.txt`. Never approve an unknown candidate by regenerating its fingerprints.
4. Run the checks in [tools/validation/README.md](tools/validation/README.md). Keep test files and results outside the repository.
5. Open the workbook in desktop Excel and LibreOffice Calc. The release notes must say what was actually tested.

To update JSZip, replace the versioned file and its license notice, check its bundled parts and their notices, update the script path in `docs/update.html`, and repeat the migration and browser tests.

Keep earlier release notes and files. To undo a release, restore the whole earlier tree; see [Deployment and rollback](DEPLOYMENT.md).

## Workbook opening positions

The blank workbook opens on Dashboard at A1. Marathon Hub and the analysis sheets open at A1. Checklists open at the first unfinished entry (row 2 in a blank workbook), and Version History at the latest entry. Both updaters set the checklist positions from the copied progress, and keep frozen panes and the Dashboard and Marathon Hub views. Check the positions again after saving or repackaging a workbook.

Excel may open downloads in Protected View. Keep its normal security settings.

## Publication safeguards

Apply [Privacy](PRIVACY.md), [Licensing](LICENSING.md) and [Security](SECURITY.md) before approving any release. Confirm that private vulnerability reporting works. The GitHub workflow checks a release branch. It does not publish anything.
