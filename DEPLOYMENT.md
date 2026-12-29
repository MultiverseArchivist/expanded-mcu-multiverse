# Local review and GitHub Pages deployment

## Review locally

From this extracted repository folder, serve the site with a static HTTP server. For a maintainer with Python installed, the existing OS terminal can run either command. Visitors to the hosted site need only a browser.

```powershell
py -3 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

```sh
python3 -m http.server 8000 --bind 127.0.0.1 --directory docs
```

Open **http://localhost:8000/**. Use HTTP on localhost or HTTPS. Opening the HTML as a file does not support the automatic workbook fetch and checksum flow.

## Prepare and approve a release

1. Keep a clean public-only checkout. Record the currently deployed commit SHA, tag, Pages source, approved repository ZIP and release asset hashes outside the checkout. Keep the prior accepted snapshot for rollback. Do not overwrite its tag or archive.
2. Integrate only approved release assets and update the manifest as a unit. Review [release maintenance](RELEASE_MAINTENANCE.md), [privacy](PRIVACY.md) and [licensing](LICENSING.md). Do not regenerate approval hashes from unreviewed files. The Owner signs the release list offline before the final build.
3. Run every check in [tools/validation/README.md](tools/validation/README.md) before any push. Also run the browser checks and open the workbook in desktop Excel and LibreOffice Calc. Record evidence outside the repository. A blocked test is not a pass.
4. With explicit branch authorization, use a reviewed development branch and non-deploying validation workflow. Do not upload private QA material. Confirm hosted CI and approval profile before merging; maintain the existing Pages configuration.
5. Obtain explicit publication approval for the exact candidate and date. Push/merge the accepted commit to the configured Pages source; verify the deployment workflow and published HTTPS site. Do not change visibility or Pages source merely to trigger a build.
6. Verify current inventory, live hashes, links, automatic/manual migration, synthetic results, mobile and reporting routes. Create the version tag at the verified commit and formal GitHub release with approved public notes and distribution. Replace authoritative public source packages only after successful production verification; keep Personal Master unchanged.

## Rollback

Trigger rollback for incorrect release assets, broken migration, material privacy exposure or inaccessible critical paths when a safe forward fix is not immediately accepted. Record the failure, deployed SHA and intended recovery target. Stop further pushes. For exposure, follow [Privacy](PRIVACY.md) and [Security](SECURITY.md); reverting alone does not remove sensitive Git history or cached copies.

Restore the prior accepted **complete repository tree** (including HTML, fingerprints, manifest, referenced workbook/distribution, validation profile and allowlist) in a new reviewed commit, preserving Git history and historical release assets where compatible. Do not force-push or move existing version tags. Prefer a revert of the release commit only if its resulting tree is the reviewed prior snapshot; otherwise restore from the verified backup and inspect the diff. Run that snapshot's own local gate and regression tests; do not validate old assets against the new release's profile. Obtain rollback authorization and push to the configured Pages branch. Check Pages deployment and confirm the previous version, download hashes, automatic/manual migration and historical assets over HTTPS. Mark the affected release as withdrawn or superseded with an explanatory note rather than silently replacing its bytes. Keep the incident and acceptance evidence outside the repository. Update authoritative sources only after the recovered production state is verified and approved.

A rollback of the website does not reverse a user's workbook upgrade. Users should retain originals; do not recommend migration to an older edition as a recovery method without separately validated compatibility.

[GitHub Pages documentation](https://docs.github.com/en/pages) · [Shared validation commands](tools/validation/README.md)

The Phase 4A disposable filesystem restoration demonstrated exact restoration of the v3.1.0 tree and a restored migration smoke test. It did not exercise Git revert, remote deployment, or live recovery. For legacy snapshots without the shared gate, verify their accepted external archive fingerprint and internal checksum manifest, then run a compatible externally retained regression verifier. Do not graft the new release profile onto a legacy snapshot.
