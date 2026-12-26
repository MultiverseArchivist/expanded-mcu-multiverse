# Security policy

## Supported versions

Security triage focuses on the latest stable public release (currently v3.2.0) and the currently deployed website/upgrader. Older releases are retained for history and migration compatibility; fixes are not guaranteed for historical versions. Development candidates are not supported public releases.

## What protects an upgrade

The browser and offline updaters contain the official workbook’s SHA-256 fingerprint and refuse any other upgrade target. This catches damaged, outdated or altered workbook files. It cannot protect against someone who can change the website code itself, so control of the GitHub account and repository is the main safeguard. Releases are not cryptographically signed yet. The release page publishes checksums for the downloads, and the release notes publish the checksum of the offline updater.

## Report privately

Use the repository’s [Security advisories page](https://github.com/MultiverseArchivist/expanded-mcu-multiverse/security/advisories) and choose **Report a vulnerability** when private vulnerability reporting is enabled. If unavailable, open a public issue asking only for a private reporting channel, with no vulnerability details, files or identifying data. Never disclose exploit details, credentials or personal workbooks in a public issue or pull request.

Include affected version, browser/application, impact, minimal synthetic reproduction, and suggested mitigation if known. Redact logs and reports. Test only systems and files you are authorized to test; do not access other users’ data or disrupt production.

The maintainer will review reports, coordinate remediation and disclosure where practical, and may publish a security advisory. No guaranteed response time, bounty or safe-harbor commitment is offered. Ordinary bugs and content corrections belong in the existing issue templates. See [Privacy](PRIVACY.md).
