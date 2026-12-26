(() => {
  "use strict";
  // Release metadata is trusted only after CommunityReleaseVerifier authenticates the
  // signed envelope (assets/release-verifier.js, loaded before this script). Signing is
  // deferred: while trust is unconfigured this makes no request, and update.js checks
  // its one supported workbook against a built-in fingerprint instead.
  const verifier = globalThis.CommunityReleaseVerifier;
  const manifestUrl = new URL("releases/latest.signed.json", location.href);
  const client = verifier ? verifier.createReleaseClient({
    envelopeUrl: manifestUrl,
    trust: verifier.buildTrust(verifier.PRODUCTION_TRUST, globalThis.crypto?.subtle),
    fetch: (url, init) => fetch(url, init),
    store: verifier.localStorageStore(() => globalThis.localStorage),
    now: () => Date.now(),
    withSequenceLock: (channel, action) => {
      // Fail closed without Web Locks; never fall back to unserialized history updates.
      if (typeof globalThis.navigator?.locks?.request !== "function") throw new verifier.ReleaseVerificationError("locking-unavailable");
      return navigator.locks.request("mcu.release.highWater.v1:" + channel, action);
    },
    subtle: globalThis.crypto?.subtle,
  }) : null;
  function releaseUrl(file, checksum) {
    const url = new URL(file, manifestUrl);
    if (checksum) url.searchParams.set("sha256", checksum.toLowerCase());
    return url;
  }
  function request(url, cache = "no-cache") {
    return fetch(url, { cache, credentials: "omit", redirect: "error" }).then((response) => {
      if (!response.ok) throw new Error("The release file could not be loaded.");
      return response;
    });
  }
  const refresh = () => client ? client.refresh()
    : Promise.reject(new Error("Automatic release verification is unavailable."));
  const latest = refresh();
  function fill(data) {
    const date = new Intl.DateTimeFormat("en-US", { dateStyle: "long", timeZone: "UTC" })
      .format(new Date(data.releaseDate + "T00:00:00Z"));
    const text = {
      version: "v" + data.version, date, ...data.inventory, ...data.compatibility,
      sha256: data.sha256, distributionSha256: data.distribution.sha256,
    };
    for (const node of document.querySelectorAll("[data-release]")) {
      const value = text[node.dataset.release];
      if (value !== undefined) node.textContent = typeof value === "number" ? value.toLocaleString() : value;
    }
    const files = { workbook: data.file, distribution: data.distribution.file, notes: data.releaseNotes };
    const checksums = { workbook: data.sha256, distribution: data.distribution.sha256 };
    for (const link of document.querySelectorAll("[data-release-file]")) {
      const key = link.dataset.releaseFile;
      if (files[key]) { link.href = releaseUrl(files[key], checksums[key]); link.hidden = false; }
    }
    for (const node of document.querySelectorAll("[data-release-ready]")) node.hidden = false;
    for (const node of document.querySelectorAll("[data-release-loading]")) node.hidden = true;
  }
  latest.then(fill).catch(() => {
    for (const node of document.querySelectorAll("[data-release-loading]")) node.hidden = true;
    for (const node of document.querySelectorAll("[data-release-error]")) node.hidden = false;
  });
  async function configureIssues() {
    try {
      const config = await request(new URL("site-config.json", location.href)).then((response) => response.json());
      if (!/^[A-Za-z0-9-]+\/[A-Za-z0-9_.-]+$/.test(config?.githubRepository) ||
          /(?:^|\/)\.{1,2}$/.test(config.githubRepository)) return;
      for (const link of document.querySelectorAll("[data-issue-link]")) {
        const url = new URL("https://github.com/" + config.githubRepository + "/issues/new");
        url.searchParams.set("template", link.dataset.issueLink);
        link.href = url;
        link.hidden = false;
      }
    } catch { /* The issue guide remains readable before a repository is configured. */ }
  }
  if (document.querySelector("[data-issue-link]")) configureIssues();
  async function latestWorkbook() {
    const data = await refresh();
    fill(data);
    return client.workbook(data);
  }
  window.CommunityRelease = Object.freeze({ latest, latestWorkbook });
})();
