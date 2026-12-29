(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const form = $("upgrade-form");
  let objectUrls = [];
  let running = false;

  // The only upgrade target this page accepts. Update it with every release; the
  // release tests require it to match docs/releases/latest.json and the offline utility.
  const OFFICIAL_TARGET = Object.freeze({
    file: "MCU_Expanded_Multiverse_Community_v3.3.0_262215DEC26_CST.xlsx",
    size: 1629492,
    sha256: "d2ba6e5d111898d16086b595e32c8160e24a337f172048209dcbee2be379b11d",
  });
  const SIGNED_LIST = "releases/v3.3.0_SHA256SUMS.txt", SIGNATURE = "releases/v3.3.0_SHA256SUMS.sig.json";

  async function isOfficial(file) {
    return file.size === OFFICIAL_TARGET.size && await CommunitySignature.sha256(await file.arrayBuffer()) === OFFICIAL_TARGET.sha256;
  }

  // The maintainer's signature must cover this exact workbook, whichever way it was chosen.
  async function checkSignature() {
    const [list, signature] = await Promise.all([SIGNED_LIST, SIGNATURE].map(async (path) => {
      const response = await fetch(new URL(path, location.href), { cache: "no-cache", credentials: "omit", redirect: "error" });
      if (!response.ok) throw new Error("The signed release list could not be loaded.");
      return response.arrayBuffer();
    }));
    const files = await CommunitySignature.verifyList(list, new TextDecoder().decode(signature));
    if (files.get(OFFICIAL_TARGET.file) !== OFFICIAL_TARGET.sha256) throw new Error("The signed release list does not name this workbook.");
  }

  async function officialWorkbook() {
    const url = new URL(`releases/${OFFICIAL_TARGET.file}?sha256=${OFFICIAL_TARGET.sha256}`, location.href);
    const response = await fetch(url, { cache: "no-cache", credentials: "omit", redirect: "error" });
    if (!response.ok) throw new Error("The release file could not be loaded.");
    const file = new File([await response.blob()], OFFICIAL_TARGET.file);
    if (!await isOfficial(file)) throw new Error("The release file did not match the official fingerprint.");
    return file;
  }

  function offerLocal() {
    $("latest-status").textContent = "The workbook could not be downloaded or verified. Try again, or select it manually.";
    form.elements.target.value = "local";
    updateTarget();
  }

  const oldPicker = $("old");
  const zone = $("drop-zone");
  for (const name of ["dragenter", "dragover"]) zone.addEventListener(name, (event) => {
    event.preventDefault();
    zone.classList.add("is-dragging");
  });
  zone.addEventListener("dragleave", (event) => {
    if (!zone.contains(event.relatedTarget)) zone.classList.remove("is-dragging");
  });
  zone.addEventListener("drop", (event) => {
    event.preventDefault();
    zone.classList.remove("is-dragging");
    if (running) return;
    const files = event.dataTransfer.files;
    if (files.length !== 1 || !/\.xlsx$/i.test(files[0].name)) {
      $("activity").textContent = "Choose one .xlsx workbook.";
      return;
    }
    oldPicker.files = files;
    oldPicker.dispatchEvent(new Event("change", { bubbles: true }));
  });
  oldPicker.addEventListener("change", () => {
    $("selected").textContent = oldPicker.files[0] ? `Selected: ${oldPicker.files[0].name}` : "";
    if (!running) $("activity").textContent = "";
  });

  function updateTarget() {
    const local = form.elements.target.value === "local";
    $("local").hidden = !local;
    $("local").required = local;
  }

  function resetResults() {
    for (const url of objectUrls) URL.revokeObjectURL(url);
    objectUrls = [];
    for (const id of ["file-link", "report-link"]) $(id).removeAttribute("href");
    $("results").hidden = true;
  }

  function download(file, bytes, type) {
    const url = URL.createObjectURL(new Blob([bytes], { type }));
    objectUrls.push(url);
    $(file).href = url;
  }

  function showResults({ report, workbook }) {
    $("results").hidden = false;
    $("result-title").textContent = workbook ? "Your upgraded workbook is ready" : "The upgrade stopped";
    const { outcome, issues } = MigrationMessages.describe(report, Boolean(workbook));
    $("outcome").textContent = outcome;
    $("success-guidance").hidden = !workbook;
    const fields = { status: "Statuses copied", rating: "Ratings copied", completed_on: "Completion dates copied",
      actual_minutes: "Actual times copied", personal_notes: "Personal notes copied", custom_access: "Personal links copied" };
    const numbers = Object.entries(workbook ? (report.copied_fields ?? {}) : {}).map(([field, number]) => [fields[field], number]);
    if (workbook) {
      numbers.push(["Entries added", report.new_entries.length], ["Entries moved", report.moved.length], ["Entries not in target", report.removed.length]);
      if (report.historical_progress?.length) numbers.push(["Historical records preserved", report.historical_progress.length]);
    }
    $("counts").replaceChildren(...numbers.flatMap(([label, count]) => {
      const term = document.createElement("dt");
      term.textContent = label;
      const value = document.createElement("dd");
      value.textContent = count;
      return [term, value];
    }));
    $("issues").replaceChildren(...issues.slice(0, 100).map((issue) => {
      const row = document.createElement("li");
      const heading = document.createElement("strong");
      heading.textContent = issue.title;
      row.append(heading);
      if (issue.location) {
        const place = document.createElement("p");
        place.className = "hint";
        place.textContent = issue.location;
        row.append(place);
      }
      const detail = document.createElement("p");
      detail.textContent = issue.detail;
      row.append(detail);
      if (issue.id) {
        const id = document.createElement("p");
        id.className = "hint";
        id.textContent = `Permanent ID: ${issue.id}`;
        row.append(id);
      }
      return row;
    }));
    if (issues.length > 100) {
      const row = document.createElement("li");
      row.textContent = `${issues.length - 100} further items are in the download report.`;
      $("issues").append(row);
    }
    $("details").hidden = !issues.length;
    $("details").open = Boolean(issues.length && !workbook);
    $("file-link").hidden = !workbook;
    if (workbook) download("file-link", workbook, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    download("report-link", JSON.stringify(report, null, 2) + "\n", "application/json");
    $("result-title").focus();
  }

  form.addEventListener("change", () => {
    updateTarget();
    if (!running) resetResults();
  });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (running) return;
    const old = $("old").files[0];
    const baseline = $("baseline").files[0];
    const useLocal = form.elements.target.value === "local";
    const local = $("local").files[0];
    if (!old || (useLocal && !local)) return;
    resetResults();
    running = true;
    $("run").disabled = true;
    $("working").hidden = false;
    $("activity").textContent = "Preparing the upgrade…";
    try {
      $("activity").textContent = "Checking the release signature…";
      try { await checkSignature(); }
      catch {
        $("activity").textContent = "The signature on this release could not be checked, so the upgrade did not start. Reload the page and try again. If it keeps happening, use the release ZIP and report it. Your originals are unchanged.";
        return;
      }
      let target = local;
      if (!useLocal) {
        $("activity").textContent = "Downloading and verifying the latest Community workbook…";
        try { target = await officialWorkbook(); }
        catch {
          offerLocal();
          $("activity").textContent = "The official workbook could not be downloaded or verified. Try again, or download it and select it manually. Your originals are unchanged.";
          return;
        }
      }
      if (useLocal && !await isOfficial(target)) {
        $("activity").textContent = "The workbook you selected to upgrade to is not the official blank Community Edition v3.3.0 workbook. If you downloaded it, do not open it. Choose Latest Community Edition above, or download a fresh copy from this website. Your originals are unchanged.";
        return;
      }
      $("activity").textContent = "Matching entries and preparing your download…";
      const { report, workbook } = await CommunityMigration.migrate(old, target, baseline);
      showResults({ report, workbook });
      $("activity").textContent = "";
    } catch {
      resetResults();
      $("activity").textContent = "The upgrade could not finish during processing or download preparation. Keep your originals, try again, or use the offline tool.";
    } finally {
      running = false;
      $("run").disabled = false;
      $("working").hidden = true;
    }
  });
  updateTarget();
})();
