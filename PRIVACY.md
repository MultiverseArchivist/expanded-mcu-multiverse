# Privacy and publication safeguards

The project is a static GitHub Pages site. Its workbook upgrader reads selected files locally in the browser, uses bundled JavaScript, and generates workbook and JSON report downloads locally. It downloads the official blank workbook from the same website, or uses a copy you select, and in both cases checks the exact size, SHA-256 fingerprint and release signature first. The updater does not store your progress in the browser. The project does not operate a workbook upload service, accounts, database or analytics. The hosting provider may process ordinary request information under its own [privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement); external links and GitHub issues are separate services.

Before selecting any files, users can read the upgrader’s local-processing notice and expand its explanation of automatic and manual modes. Automatic downloading retrieves official public assets; it does not upload selected workbooks. Selecting a file grants the browser page access to that file for local processing.

Migration reports may contain filenames, notes, links, dates, ratings and unmatched progress. Keep originals and reports private; use synthetic or redacted examples when reporting problems. Do not include credentials or private access links. Local processing does not protect files against other software on your device, browser extensions or deliberate sharing.

## Maintainer publication gate

- Keep Personal Master, private research, acquisition records, personal progress and internal test evidence outside the public repository and distribution.
- Build only from approved public assets; verify all released progress defaults, blank ratings/dates, personal fields, hidden sheets, metadata, comments, external links and archive contents. Inspect nested ZIPs and workbook XML; check for personal identifiers, secrets and private provenance. Use synthetic fixtures only and retain them outside published assets.
- Verify permanent IDs, release manifest hashes, file fingerprints, historic assets and original source integrity. Inspect diffs and staged files before commit; never publish a development candidate as stable.
- Test automatic and manual migration, network requests, failure handling and offline local processing. Never introduce telemetry, workbook uploads or external runtime dependencies without explicit approval and privacy review.
- If private data is exposed, halt publication, restrict access where possible, investigate history and caches, rotate exposed credentials and coordinate remediation before resuming. Never claim removal from all copies.

Report suspected exposure privately via [SECURITY.md](SECURITY.md); see [MODERATION.md](MODERATION.md) for abuse reports.
