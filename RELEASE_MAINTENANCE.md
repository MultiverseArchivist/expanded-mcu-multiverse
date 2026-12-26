# Refresh a release

1. Copy the approved blank-progress Community XLSX, public distribution ZIP, and public release notes Markdown into `docs/releases/`. Keep private workbooks and internal material outside this repository. Use filenames made from letters, digits, periods, underscores, and hyphens.
2. Update `docs/releases/latest.json` in the same change. Set `version`, `releaseDate` (YYYY-MM-DD), inventory counts, workbook filename and SHA-256, ZIP filename and SHA-256, compatibility details, and the release-notes filename. In the same change, update the built-in official workbook identity: `OFFICIAL_TARGET` in `docs/assets/update.js`, and `OFFICIAL_TARGET_VERSION` and `OFFICIAL_TARGET_SHA256` in `docs/offline/migrate_progress.py`. Update the version named in the updater page and messages, the package link and checksum on the homepage and changelog, and the offline updater checksum in the release notes and updater page. `test_method_a_alignment.py` fails if any of these disagree. The site does not read this manifest while signing is deferred; the release checks do. The staged manifest may use a package date only in an isolated candidate. Before publication set releaseDate to the actual approved publication date; record the workbook build DTG separately in the release notes. Never deploy a pending candidate as latest.
3. Run `python3 tools/fingerprint_assets.py` after changes to HTML, JavaScript, CSS, the favicon, or the bundled library. Then run `python3 tools/fingerprint_assets.py --check` before packaging. Commit the refreshed HTML and asset files together. Each URL fingerprint is calculated from the asset bytes, so edits refresh the resource even when the public version is unchanged. GitHub Pages serves the generated HTML directly. Visitors need no Python installation.
4. Verify both manifest hashes against the committed files, run the browser acceptance checklist, and confirm navigation under the repository path. The updater revalidates its cached workbook on every attempt. The workbook URL includes the checksum, and both updaters verify SHA-256 before migration. The Download section publishes both checksums.
5. Keep prior public release notes for historical reference and add any historic entries to `docs/changelog.html`. Current release details are written in the pages. Refresh the repository README when the public scope or instructions change.
6. To update JSZip, replace the local versioned file and its exact license notice, and authenticate bundled components and their applicable notices before approval, update the script path in `docs/update.html`, refresh its fingerprint, and rerun the migration and browser tests. Keep the Python alternative and its guide in `docs/offline/`.

For rollback restore the prior accepted tree, not only the manifest; follow [Deployment and rollback](DEPLOYMENT.md). GitHub Pages serves the repository files without a backend.

## Workbook opening positions

Before calculating the download hashes, confirm the blank-progress release opens on Dashboard at A1. Marathon Hub and the analysis tabs open at A1; released-content checklist panes select and show the first unfinished entry (row 2 for a fresh workbook); Version History selects the latest entry. Use the updated browser and offline migration engines to calculate the earliest unfinished row from the actual migrated statuses. If every actionable entry on a checklist is complete, select its first actionable row (or row 2 if none exist). Preserve frozen panes and the target Dashboard/Marathon Hub views. Revalidate views after saving or repackaging.

Validate the resulting workbook before packaging. Excel may open Internet downloads in Protected View. Keep the application's normal security settings in place.

## Publication governance

Apply [Privacy and publication safeguards](PRIVACY.md), [Licensing](LICENSING.md) and [Security](SECURITY.md) before approving any release. Keep development candidates and maintainer-only evidence outside the production branch. Verify the private vulnerability reporting route before publishing the security policy.

## Automated public-only validation

Before pushing any release candidate, run the shared validation tools described in [tools/validation/README.md](tools/validation/README.md). Review the approved profile and exact path inventory independently; do not bless an unknown candidate by merely regenerating its hashes. Keep test inputs and outputs outside the checkout. Proposed GitHub Actions validate but do not deploy. Native first-open and final production acceptance remain separate gates.
