(() => {
  "use strict";
  function request(url, cache = "no-cache") {
    return fetch(url, { cache, credentials: "omit", redirect: "error" }).then((response) => {
      if (!response.ok) throw new Error("The release file could not be loaded.");
      return response;
    });
  }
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
})();
