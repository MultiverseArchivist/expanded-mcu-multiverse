// EXT-CLAUDE-005 synthetic regression tests (EXT-CLAUDE-007 corrective additions at end) for docs/assets/release-verifier.js,
// docs/assets/site.js and docs/assets/update.js.
//
// Run: node --test tools/validation/test_release_verifier.mjs   (Node.js >= 20, no dependencies)
//
// IMPORTANT: Signature acceptance in these tests uses MOCK verifiers
// (algorithm "MOCK-SHA256-NOT-CRYPTO"). A mock accepts a SHA-256 tag over the payload;
// it provides no cryptographic authentication. Mock PASS results demonstrate
// behavioral sequencing and rejection logic only, not cryptographic acceptance.
// Positive RSA-PSS vectors are pending separate authority and are reported as skipped.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import path from "node:path";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "../..");
const read = (rel) => readFileSync(path.join(ROOT, rel));
const VERIFIER_SOURCE = read("docs/assets/release-verifier.js").toString("utf8");
const SITE_SOURCE = read("docs/assets/site.js").toString("utf8");
const UPDATE_SOURCE = read("docs/assets/update.js").toString("utf8");
const FIXTURES = "tools/validation/fixtures/release_verifier/";
const PACKAGE = new Uint8Array(read(FIXTURES + "package.bin"));
const UNSIGNED_NEGATIVE = new Uint8Array(read(FIXTURES + "unsigned-negative.json"));

vm.runInThisContext(VERIFIER_SOURCE, { filename: "release-verifier.js" });
const V = globalThis.CommunityReleaseVerifier;
const { canonicalJson, encodeBase64Url } = V.internals;

const ORIGIN = "https://release.example.test";
const ENVELOPE_URL = ORIGIN + "/releases/latest.signed.json";
const MOCK_ALG = "MOCK-SHA256-NOT-CRYPTO";
const KEY_ID = "synthetic-mock-1";
const NOW = Date.parse("2026-12-21T12:00:00Z");
const sha = (bytes) => createHash("sha256").update(bytes).digest("hex");
const utf8 = (text) => new TextEncoder().encode(text);

// ---------- mock trust (NOT cryptography) ----------
function mockTag(keyId, payload) {
  return new Uint8Array(createHash("sha256").update("MOCK:" + keyId + ":").update(payload).digest());
}
function mockKey(keyId = KEY_ID, calls = []) {
  return {
    keyId, algorithm: MOCK_ALG,
    verify: async (payload, signature) => {
      calls.push("verify");
      return Buffer.from(signature).equals(Buffer.from(mockTag(keyId, payload)));
    },
  };
}
function mockTrust(overrides = {}, calls = []) {
  return {
    status: "configured", channel: "community", minimumSequence: 5,
    maxValiditySeconds: 30 * 86400, clockSkewSeconds: 300, keys: [mockKey(KEY_ID, calls)], ...overrides,
  };
}

// ---------- synthetic fixtures ----------
function payloadObject(overrides = {}) {
  return {
    schema: 1, channel: "community", sequence: 10,
    issuedAt: "2026-12-20T00:00:00Z", expiresAt: "2027-01-10T00:00:00Z",
    version: "3.2.0", file: "Synthetic_Test_Package.xlsx", size: PACKAGE.length, sha256: sha(PACKAGE),
    releaseDate: "2026-12-09",
    inventory: { main: 730, optional: 115, documentary: 146, future: 21 },
    distribution: { file: "Synthetic_Distribution.zip", sha256: "b".repeat(64), size: 4096 },
    compatibility: { format: "XLSX", tested: "Synthetic test fixture", excel: "Synthetic guidance" },
    releaseNotes: "v3.2.0.md",
    ...overrides,
  };
}
function envelopeBytes({ payload = payloadObject(), payloadBytes, keyId = KEY_ID, algorithm = MOCK_ALG,
  signature, version = 1, extra = {}, raw } = {}) {
  const bytes = payloadBytes ?? utf8(canonicalJson(payload));
  const sig = signature ?? mockTag(keyId, bytes);
  const env = { algorithm, keyId, payload: encodeBase64Url(bytes), signature: encodeBase64Url(sig), version, ...extra };
  return raw ? raw(env) : utf8(canonicalJson(env));
}

function memoryStore(initial = {}) {
  const data = new Map(Object.entries(initial).map(([k, v]) => [k, JSON.stringify(v)]));
  return {
    data, failRead: false, failWrite: false, dropWrite: false, writes: 0,
    read(channel) {
      if (this.failRead) throw new Error("synthetic read failure");
      return data.has(channel) ? JSON.parse(data.get(channel)) : null;
    },
    write(channel, record) {
      if (this.failWrite) throw new Error("synthetic write failure");
      this.writes += 1;
      if (!this.dropWrite) data.set(channel, JSON.stringify(record));
    },
  };
}

function mockFetch(routes) {
  const calls = [];
  const fn = async (url, init) => {
    const href = String(url);
    calls.push({ url: href, init });
    const route = routes[new URL(href).pathname];
    if (!route) return new Response("missing", { status: 404 });
    return route(href, init);
  };
  fn.calls = calls;
  return fn;
}
const bytesResponse = (bytes, headers = {}) => () => new Response(bytes, { status: 200, headers });

function setup({ envelope = envelopeBytes(), pkg = PACKAGE, pkgHeaders, trust = mockTrust(), store = memoryStore(),
  now = () => NOW, url = ENVELOPE_URL, routes = {}, subtle = globalThis.crypto.subtle,
  clientOptions = { allowTestLoopback: true } } = {}) {
  const fetch = mockFetch({
    "/releases/latest.signed.json": bytesResponse(envelope),
    "/releases/Synthetic_Test_Package.xlsx": bytesResponse(pkg, pkgHeaders),
    ...routes,
  });
  const client = V.createReleaseClient({ envelopeUrl: url, trust, fetch, store, now, subtle, ...clientOptions });
  return { client, fetch, store };
}
const packageFetches = (fetch) => fetch.calls.filter((c) => c.url.includes(".xlsx")).length;
async function rejects(promise, code) {
  await assert.rejects(promise, (error) => {
    assert.equal(error.code, code, `expected ${code}, got ${error.code}: ${error.message}`);
    return true;
  });
}

// ===================== positive (mock) =====================

test("MOCK positive: signed metadata verified, package size/digest enforced, File returned", async () => {
  const { client, fetch, store } = setup();
  const file = await client.latestWorkbook();
  assert.equal(file.name, "Synthetic_Test_Package.xlsx");
  assert.equal(file.type, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  assert.deepEqual(new Uint8Array(await file.arrayBuffer()), PACKAGE);
  assert.equal(store.read("community").sequence, 10);
  assert.ok(fetch.calls[1].url.endsWith("Synthetic_Test_Package.xlsx?sha256=" + sha(PACKAGE)));
});

test("credential-free GET requests with redirect rejection and no upload", async () => {
  const { client, fetch } = setup();
  await client.latestWorkbook();
  assert.equal(fetch.calls.length, 2);
  for (const { init } of fetch.calls) {
    assert.equal(init.method, "GET");
    assert.equal(init.credentials, "omit");
    assert.equal(init.redirect, "error");
    assert.equal(init.body, undefined);
  }
  assert.equal(fetch.calls[0].init.cache, "no-store");
});

test("verified metadata is deeply frozen", async () => {
  const { client } = setup();
  const data = await client.refresh();
  assert.ok(Object.isFrozen(data) && Object.isFrozen(data.inventory) && Object.isFrozen(data.distribution));
});

// ===================== trust configuration =====================

const UNCONFIGURED_FIXTURE = Object.freeze({ status: "unconfigured", reason: "Synthetic test only" });

test("synthetic unconfigured trust fails closed with zero requests", async () => {
  const { client, fetch } = setup({ trust: V.buildTrust(UNCONFIGURED_FIXTURE, globalThis.crypto.subtle) });
  await rejects(client.refresh(), "trust-unconfigured");
  await rejects(client.latestWorkbook(), "trust-unconfigured");
  assert.equal(fetch.calls.length, 0);
});

test("invalid trust configurations are rejected", async () => {
  const bad = [
    null, {}, mockTrust({ status: "draft" }), mockTrust({ keys: [] }), mockTrust({ minimumSequence: 0 }),
    mockTrust({ maxValiditySeconds: 10 }), mockTrust({ clockSkewSeconds: 7200 }),
    mockTrust({ keys: [mockKey(), mockKey()] }), mockTrust({ keys: [{ keyId: KEY_ID, algorithm: MOCK_ALG }] }),
  ];
  for (const trust of bad) {
    const { client, fetch } = setup({ trust });
    await assert.rejects(client.refresh(), (e) => ["trust-unconfigured", "trust-invalid"].includes(e.code));
    assert.equal(fetch.calls.length, 0);
  }
});

test("buildTrust requires approval reference and a registered adapter; proposed adapter rejects malformed SPKI", async () => {
  const subtle = globalThis.crypto.subtle;
  const base = { status: "configured", channel: "community", minimumSequence: 1, maxValiditySeconds: 86400, clockSkewSeconds: 0 };
  await rejects(V.buildTrust({ ...base, keys: [{ keyId: "k", algorithm: V.PROPOSED_ALGORITHM, spki: "AAAA" }] }, subtle), "trust-invalid");
  await rejects(V.buildTrust({ ...base, policyApproval: "SYNTHETIC", keys: [{ keyId: "k", algorithm: MOCK_ALG, spki: "AAAA" }] }, subtle), "trust-invalid");
  // EXT-CLAUDE-007 C-5: keyId must now be SHA-256(SPKI DER); use the true fingerprint so the adapter is still exercised.
  await rejects(V.buildTrust({ ...base, policyApproval: "SYNTHETIC", keys: [{ keyId: sha(Buffer.from("AAAA", "base64")), algorithm: V.PROPOSED_ALGORITHM, spki: "AAAA" }] }, subtle), "trust-invalid");
  await rejects(V.createProposedRsaPssSha256Verifier(new Uint8Array([48, 3, 2, 1, 0]), subtle), "trust-invalid");
  await rejects(V.createProposedRsaPssSha256Verifier(new Uint8Array(0), undefined), "crypto-unavailable");
});

test("UNEXECUTED: proposed RSA-PSS-SHA256 positive vector (pending authorized nonproduction vector)", { skip: "Positive cryptographic vectors require separate authority; no keys generated." }, () => {});

// ===================== envelope =====================

test("missing envelope (HTTP 404) is rejected and no package is requested", async () => {
  const { client, fetch } = setup({ routes: { "/releases/latest.signed.json": () => new Response("", { status: 404 }) } });
  await rejects(client.latestWorkbook(), "http-error");
  assert.equal(packageFetches(fetch), 0);
});

test("supplied unsigned-negative.json fixture is rejected", async () => {
  const { client, fetch } = setup({ envelope: UNSIGNED_NEGATIVE });
  await rejects(client.latestWorkbook(), "envelope-schema");
  assert.equal(packageFetches(fetch), 0);
});

test("malformed envelope bytes are rejected", async () => {
  const good = new TextDecoder().decode(envelopeBytes());
  const cases = {
    "not JSON": utf8("not json"),
    "empty": new Uint8Array(0),
    "array": utf8("[]"),
    "truncated": utf8(good.slice(0, -1)),
    "two documents": utf8(good + good),
    "invalid UTF-8": new Uint8Array([...utf8(good.slice(0, 20)), 0xff, ...utf8(good.slice(20))]),
  };
  for (const [name, envelope] of Object.entries(cases)) {
    const { client } = setup({ envelope });
    await assert.rejects(client.refresh(), (e) => ["envelope-malformed", "envelope-schema"].includes(e.code), name);
  }
});

test("duplicate envelope key is rejected", async () => {
  const envelope = envelopeBytes({ raw: (env) => utf8(canonicalJson(env).replace('{"algorithm"', '{"algorithm":"OTHER","algorithm"')) });
  await rejects(setup({ envelope }).client.refresh(), "envelope-noncanonical");
});

test("unknown, missing and mistyped envelope fields are rejected", async () => {
  for (const envelope of [
    envelopeBytes({ extra: { comment: "x" } }),
    envelopeBytes({ raw: (env) => { delete env.keyId; return utf8(canonicalJson(env)); } }),
    envelopeBytes({ version: 2 }), envelopeBytes({ version: "1" }),
    envelopeBytes({ keyId: "bad key/id" }), envelopeBytes({ algorithm: "rsa-pss" }),
  ]) await rejects(setup({ envelope }).client.refresh(), "envelope-schema");
});

test("noncanonical envelope encoding, BOM and trailing data are rejected", async () => {
  const text = new TextDecoder().decode(envelopeBytes());
  const env = JSON.parse(text);
  for (const envelope of [
    utf8(JSON.stringify(env, null, 2)),
    utf8(JSON.stringify({ version: env.version, ...env })),
    utf8(text + "\n"), utf8(" " + text),
  ]) await rejects(setup({ envelope }).client.refresh(), "envelope-noncanonical");
  await rejects(setup({ envelope: utf8("\ufeff" + text) }).client.refresh(), "envelope-malformed");
});

test("oversized envelope stream is cancelled at the 128 KiB bound", async () => {
  let cancelled = false;
  const stream = new ReadableStream({
    pull(controller) { controller.enqueue(new Uint8Array(16 * 1024).fill(32)); },
    cancel() { cancelled = true; },
  });
  const { client, fetch } = setup({ routes: { "/releases/latest.signed.json": () => new Response(stream) } });
  await rejects(client.latestWorkbook(), "envelope-too-large");
  assert.ok(cancelled);
  assert.equal(packageFetches(fetch), 0);
});

test("payload and signature base64url encodings are strict and bounded", async () => {
  const good = JSON.parse(new TextDecoder().decode(envelopeBytes()));
  const withField = (field, value) => utf8(canonicalJson({ ...good, [field]: value }));
  for (const value of ["", good.payload + "=", good.payload.replace(/^./, "+"), good.payload + "A".repeat((5 - (good.payload.length % 4)) % 4), " " + good.payload]) {
    await rejects(setup({ envelope: withField("payload", value) }).client.refresh(), "envelope-payload-encoding");
  }
  // Noncanonical trailing bits: "e30" is canonical for "{}", "e31" decodes the same.
  assert.throws(() => V.internals.decodeBase64Url("e31", 10, "x"), (e) => e.code === "x");
  assert.equal(new TextDecoder().decode(V.internals.decodeBase64Url("e30", 10, "x")), "{}");
  const oversized = utf8(canonicalJson(payloadObject({ compatibility: { format: "x", tested: "x", excel: "x".repeat(70000) } })));
  await rejects(setup({ envelope: envelopeBytes({ payloadBytes: oversized }) }).client.refresh(), "envelope-payload-encoding");
  await rejects(setup({ envelope: withField("signature", "") }).client.refresh(), "envelope-signature-encoding");
  await rejects(setup({ envelope: withField("signature", "A".repeat(2000)) }).client.refresh(), "envelope-signature-encoding");
});

// ===================== signature =====================

test("bad signature is rejected and cannot initiate package acquisition", async () => {
  const envelope = envelopeBytes({ signature: new Uint8Array(32).fill(7) });
  const { client, fetch, store } = setup({ envelope });
  await rejects(client.latestWorkbook(), "signature-invalid");
  assert.equal(packageFetches(fetch), 0);
  assert.equal(store.writes, 0);
});

test("unknown key ID (wrong key) is rejected", async () => {
  const envelope = envelopeBytes({ keyId: "synthetic-other", signature: mockTag("synthetic-other", utf8(canonicalJson(payloadObject()))) });
  await rejects(setup({ envelope }).client.refresh(), "unknown-key");
});

test("signature from a different pinned key is rejected", async () => {
  const bytes = utf8(canonicalJson(payloadObject()));
  const trust = mockTrust({ keys: [mockKey(KEY_ID), mockKey("synthetic-mock-2")] });
  const envelope = envelopeBytes({ keyId: "synthetic-mock-2", payloadBytes: bytes, signature: mockTag(KEY_ID, bytes) });
  await rejects(setup({ envelope, trust }).client.refresh(), "signature-invalid");
});

test("algorithm substitution is rejected before the verifier runs", async () => {
  const calls = [];
  const envelope = envelopeBytes({ algorithm: V.PROPOSED_ALGORITHM });
  await rejects(setup({ envelope, trust: mockTrust({}, calls) }).client.refresh(), "algorithm-mismatch");
  assert.equal(calls.length, 0);
});

test("tampered payload bytes are rejected", async () => {
  const original = utf8(canonicalJson(payloadObject()));
  const tampered = utf8(canonicalJson(payloadObject({ sha256: "c".repeat(64) })));
  const envelope = envelopeBytes({ payloadBytes: tampered, signature: mockTag(KEY_ID, original) });
  const { client, fetch } = setup({ envelope });
  await rejects(client.latestWorkbook(), "signature-invalid");
  assert.equal(packageFetches(fetch), 0);
});

test("verifier exceptions and non-true results fail closed", async () => {
  for (const verify of [async () => { throw new Error("x"); }, async () => 1, async () => "true", () => undefined]) {
    const trust = mockTrust({ keys: [{ keyId: KEY_ID, algorithm: MOCK_ALG, verify }] });
    await rejects(setup({ trust }).client.refresh(), "signature-invalid");
  }
});

test("verification order: signature is checked before payload bytes are parsed", async () => {
  const junk = utf8("{not json");
  // Unsigned junk: signature failure is reported, not a parse failure.
  await rejects(setup({ envelope: envelopeBytes({ payloadBytes: junk, signature: new Uint8Array(32) }) }).client.refresh(), "signature-invalid");
  // Validly (mock) signed junk: only then is the payload parsed and rejected.
  await rejects(setup({ envelope: envelopeBytes({ payloadBytes: junk }) }).client.refresh(), "payload-malformed");
  // The verifier receives exact payload bytes, without reserialization.
  let seen;
  const payload = utf8(canonicalJson(payloadObject()));
  const trust = mockTrust({ keys: [{ keyId: KEY_ID, algorithm: MOCK_ALG, verify: async (p) => { seen = p; return false; } }] });
  await rejects(setup({ envelope: envelopeBytes({ payloadBytes: payload }), trust }).client.refresh(), "signature-invalid");
  assert.deepEqual(new Uint8Array(seen), payload);
});

// ===================== authenticated metadata =====================

const signedPayload = (obj) => envelopeBytes({ payloadBytes: utf8(typeof obj === "string" ? obj : canonicalJson(obj)) });

test("signed payload with duplicate keys is rejected", async () => {
  const text = canonicalJson(payloadObject()).replace('{"channel":"community"', '{"channel":"other","channel":"community"');
  await rejects(setup({ envelope: signedPayload(text) }).client.refresh(), "payload-noncanonical");
  const nested = canonicalJson(payloadObject()).replace('"inventory":{"documentary":146', '"inventory":{"documentary":1,"documentary":146');
  await rejects(setup({ envelope: signedPayload(nested) }).client.refresh(), "payload-noncanonical");
});

test("signed payload with unknown, missing or mistyped fields is rejected", async () => {
  const p = payloadObject();
  const without = (key) => { const copy = { ...p }; delete copy[key]; return copy; };
  const cases = [
    { ...p, extra: 1 }, without("size"), without("sequence"), without("expiresAt"),
    { ...p, schema: 2 }, { ...p, sequence: "10" }, { ...p, sequence: 10.5 }, { ...p, sequence: 0 },
    { ...p, sequence: 2147483648 }, { ...p, size: 0 }, { ...p, size: 25 * 1024 * 1024 + 1 }, { ...p, size: "32" },
    { ...p, version: "3.2" }, { ...p, releaseDate: "2026-02-30" }, { ...p, sha256: "A".repeat(64) },
    { ...p, sha256: "a".repeat(63) }, { ...p, inventory: { ...p.inventory, main: -1 } },
    { ...p, inventory: { ...p.inventory, extra: 1 } }, { ...p, distribution: { file: "d.zip", sha256: "b".repeat(64) } },
    { ...p, compatibility: { ...p.compatibility, format: "  " } }, { ...p, channel: "Community!" },
    { ...p, issuedAt: "2026-12-20T00:00:00+00:00" }, { ...p, issuedAt: "2026-12-20T00:00:00.000Z" },
    { ...p, expiresAt: "2027-02-30T00:00:00Z" }, { ...p, issuedAt: 1766188800 }, [p], null,
  ];
  for (const obj of cases) {
    await rejects(setup({ envelope: signedPayload(obj) }).client.refresh(), "payload-schema");
  }
});

test("signed payload with invalid filenames is rejected", async () => {
  for (const file of ["../evil.xlsx", "https://evil.example/x.xlsx", "//evil.example/x.xlsx", "dir/x.xlsx",
    "dir\\x.xlsx", "x.xlsm", ".x.xlsx", "x.xlsx?a=1", "x.xlsx#f", "%2e%2e.xlsx", "x .xlsx", ""]) {
    const { client, fetch } = setup({ envelope: signedPayload(payloadObject({ file })) });
    await rejects(client.latestWorkbook(), "payload-schema");
    assert.equal(packageFetches(fetch), 0, file);
  }
  await rejects(setup({ envelope: signedPayload(payloadObject({ releaseNotes: "../notes.md" })) }).client.refresh(), "payload-schema");
  await rejects(setup({ envelope: signedPayload(payloadObject({ distribution: { file: "../d.zip", sha256: "b".repeat(64), size: 1 } })) }).client.refresh(), "payload-schema");
});

test("noncanonical, BOM and invalid UTF-8 signed payloads are rejected", async () => {
  const text = canonicalJson(payloadObject());
  await rejects(setup({ envelope: signedPayload(JSON.stringify(payloadObject())) }).client.refresh(), "payload-noncanonical");
  await rejects(setup({ envelope: signedPayload(text + "\n") }).client.refresh(), "payload-noncanonical");
  await rejects(setup({ envelope: signedPayload(text.replace('"sequence":10', '"sequence":10.0')) }).client.refresh(), "payload-noncanonical");
  await rejects(setup({ envelope: signedPayload("\ufeff" + text) }).client.refresh(), "payload-malformed");
  const invalid = new Uint8Array([...utf8(text.slice(0, -2)), 0xc3, 0x28, ...utf8("}}")]);
  await rejects(setup({ envelope: envelopeBytes({ payloadBytes: invalid }) }).client.refresh(), "payload-malformed");
});

test("wrong channel is rejected", async () => {
  await rejects(setup({ envelope: signedPayload(payloadObject({ channel: "synthetic" })) }).client.refresh(), "channel-mismatch");
});

// ===================== freshness =====================

test("expired metadata is rejected", async () => {
  await rejects(setup({ now: () => Date.parse("2027-01-10T00:05:00Z") }).client.refresh(), "expired");
  await rejects(setup({ now: () => Date.parse("2027-01-11T00:00:00Z") }).client.refresh(), "expired");
});

// EXT-CLAUDE-007 C-1/C-2: replaces the EXT-CLAUDE-005 post-expiry grace boundary test (superseded by SP-04).
test("boundary: strict expiry - accepted immediately before expiresAt, rejected at and after it (no skew grace)", async () => {
  const expires = Date.parse("2027-01-10T00:00:00Z");
  await setup({ now: () => expires - 1 }).client.refresh();
  await setup({ now: () => expires - 1000 }).client.refresh();
  for (const t of [expires, expires + 1, expires + 1000, expires + 299999, expires + 300000]) {
    const { client, fetch, store } = setup({ now: () => t });
    await rejects(client.latestWorkbook(), "expired");
    assert.equal(packageFetches(fetch), 0, String(t));
    assert.equal(store.writes, 0, String(t));
  }
});

test("future issuance beyond skew is rejected; within skew is accepted", async () => {
  await rejects(setup({ now: () => Date.parse("2026-12-19T23:54:59Z") }).client.refresh(), "issued-in-future");
  await setup({ now: () => Date.parse("2026-12-19T23:55:00Z") }).client.refresh();
});

test("invalid or excessive validity intervals are rejected", async () => {
  await rejects(setup({ envelope: signedPayload(payloadObject({ expiresAt: "2026-12-20T00:00:00Z" })) }).client.refresh(), "validity-invalid");
  await rejects(setup({ envelope: signedPayload(payloadObject({ expiresAt: "2026-12-19T00:00:00Z" })) }).client.refresh(), "validity-invalid");
  await rejects(setup({ envelope: signedPayload(payloadObject({ expiresAt: "2027-02-01T00:00:00Z" })) }).client.refresh(), "validity-too-long");
});

test("unavailable clock fails closed", async () => {
  for (const now of [() => NaN, () => undefined, () => Infinity]) {
    await rejects(setup({ now }).client.refresh(), "clock-unavailable");
  }
});

test("freshness is rechecked immediately before package handoff", async () => {
  let t = NOW;
  const { client } = setup({ now: () => t });
  const data = await client.refresh();
  t = Date.parse("2027-01-11T00:00:00Z");
  await rejects(client.workbook(data), "expired");
});

// ===================== sequence and high-water =====================

test("new client: sequence below bundled minimum is rejected", async () => {
  const { client, store } = setup({ envelope: signedPayload(payloadObject({ sequence: 4 })) });
  await rejects(client.refresh(), "sequence-below-minimum");
  assert.equal(store.writes, 0);
});

test("sequence rollback below stored high-water is rejected", async () => {
  const store = memoryStore({ community: { payloadSha256: "d".repeat(64), sequence: 11 } });
  const { client, fetch } = setup({ store });
  await rejects(client.latestWorkbook(), "sequence-rollback");
  assert.equal(packageFetches(fetch), 0);
  assert.equal(store.read("community").sequence, 11);
});

test("equal sequence with a different payload digest is rejected", async () => {
  const store = memoryStore({ community: { payloadSha256: "d".repeat(64), sequence: 10 } });
  await rejects(setup({ store }).client.refresh(), "sequence-conflict");
});

test("equal sequence with identical payload is accepted while fresh, without rewrite", async () => {
  const bytes = utf8(canonicalJson(payloadObject()));
  const store = memoryStore({ community: { payloadSha256: sha(bytes), sequence: 10 } });
  const { client } = setup({ store });
  await client.latestWorkbook();
  assert.equal(store.writes, 0);
  await rejects(setup({ store, now: () => Date.parse("2027-02-01T00:00:00Z") }).client.refresh(), "expired");
});

test("higher sequence advances the high-water mark", async () => {
  const store = memoryStore({ community: { payloadSha256: "d".repeat(64), sequence: 9 } });
  await setup({ store }).client.refresh();
  assert.deepEqual(store.read("community"), { payloadSha256: sha(utf8(canonicalJson(payloadObject()))), sequence: 10 });
});

test("storage read failure fails closed before package acquisition", async () => {
  const store = memoryStore(); store.failRead = true;
  const { client, fetch } = setup({ store });
  await rejects(client.latestWorkbook(), "storage-unavailable");
  assert.equal(packageFetches(fetch), 0);
});

test("storage write failure and silently dropped writes fail closed", async () => {
  const a = memoryStore(); a.failWrite = true;
  await rejects(setup({ store: a }).client.latestWorkbook(), "storage-unavailable");
  const b = memoryStore(); b.dropWrite = true;
  await rejects(setup({ store: b }).client.latestWorkbook(), "storage-unavailable");
});

test("corrupt or tampered stored high-water fails closed", async () => {
  for (const record of [{ sequence: "11" }, { sequence: 11 }, { sequence: 11, payloadSha256: "x", extra: 1 }, [], "11"]) {
    const store = memoryStore({ community: record });
    await rejects(setup({ store }).client.refresh(), "storage-corrupt");
  }
});

test("localStorage adapter: blocked storage, corrupt JSON and round trip", async () => {
  const blocked = V.localStorageStore(() => { throw new Error("SecurityError"); });
  await rejects(setup({ store: blocked }).client.refresh(), "storage-unavailable");
  const map = new Map();
  const storage = { getItem: (k) => (map.has(k) ? map.get(k) : null), setItem: (k, v) => map.set(k, String(v)) };
  const store = V.localStorageStore(() => storage);
  await setup({ store }).client.latestWorkbook();
  assert.equal(JSON.parse(map.get("mcu.release.highWater.v1:community")).sequence, 10);
  map.set("mcu.release.highWater.v1:community", "{oops");
  await rejects(setup({ store }).client.refresh(), "storage-corrupt");
});

test("LIMITATION: storage reset falls back to the bundled minimum (older signed metadata above minimum is accepted)", async () => {
  const store = memoryStore({ community: { payloadSha256: "d".repeat(64), sequence: 20 } });
  await rejects(setup({ store }).client.refresh(), "sequence-rollback");
  store.data.clear();
  await setup({ store }).client.refresh();
  assert.equal(store.read("community").sequence, 10);
});

test("high-water change between verification and handoff (another tab) is rejected", async () => {
  const store = memoryStore();
  const { client } = setup({ store });
  const data = await client.refresh();
  store.write("community", { payloadSha256: "e".repeat(64), sequence: 11 });
  await rejects(client.workbook(data), "sequence-changed");
});

// ===================== transport =====================

test("redirects are rejected (fetch redirect error and redirected responses)", async () => {
  const redirectError = (href, init) => { assert.equal(init.redirect, "error"); throw new TypeError("redirect"); };
  await assert.rejects(setup({ routes: { "/releases/latest.signed.json": redirectError } }).client.refresh(), TypeError);
  const { client, fetch } = setup({ routes: { "/releases/Synthetic_Test_Package.xlsx": redirectError } });
  await assert.rejects(client.latestWorkbook(), TypeError);
  assert.equal(packageFetches(fetch), 1);
  const redirected = () => { const r = new Response(envelopeBytes()); Object.defineProperty(r, "redirected", { value: true }); return r; };
  await rejects(setup({ routes: { "/releases/latest.signed.json": redirected } }).client.refresh(), "redirected");
  const pkgRedirected = () => { const r = new Response(PACKAGE); Object.defineProperty(r, "redirected", { value: true }); return r; };
  await rejects(setup({ routes: { "/releases/Synthetic_Test_Package.xlsx": pkgRedirected } }).client.latestWorkbook(), "redirected");
});

test("insecure transport is rejected without any request; explicit loopback HTTP harness allowed", async () => {
  for (const url of ["http://release.example.test/releases/latest.signed.json", "http://192.168.1.2/releases/latest.signed.json",
    "file:///tmp/releases/latest.signed.json", "ftp://release.example.test/latest.signed.json"]) {
    const { client, fetch } = setup({ url });
    await rejects(client.latestWorkbook(), "insecure-transport");
    assert.equal(fetch.calls.length, 0, url);
  }
  for (const url of ["http://127.0.0.1:8000/releases/latest.signed.json", "http://localhost:8000/releases/latest.signed.json",
    "http://[::1]:8000/releases/latest.signed.json"]) {
    const file = await setup({ url }).client.latestWorkbook();
    assert.equal(file.size, PACKAGE.length);
  }
});

test("missing WebCrypto fails closed without requests", async () => {
  const { client, fetch } = setup({ subtle: null });
  await rejects(client.latestWorkbook(), "crypto-unavailable");
  assert.equal(fetch.calls.length, 0);
});

test("package HTTP error is rejected", async () => {
  await rejects(setup({ routes: { "/releases/Synthetic_Test_Package.xlsx": () => new Response("", { status: 500 }) } }).client.latestWorkbook(), "http-error");
});

// ===================== package =====================

test("truncated package is rejected (size mismatch)", async () => {
  await rejects(setup({ pkg: PACKAGE.slice(0, -1) }).client.latestWorkbook(), "size-mismatch");
});

test("extra package bytes are rejected while streaming", async () => {
  await rejects(setup({ pkg: new Uint8Array([...PACKAGE, 0]) }).client.latestWorkbook(), "size-mismatch");
});

test("Content-Length mismatch is rejected before reading; encoded transfer relies on streamed count", async () => {
  let cancelled = false;
  const stream = () => new Response(new ReadableStream({ start(c) { c.enqueue(PACKAGE); c.close(); }, cancel() { cancelled = true; } }),
    { headers: { "Content-Length": String(PACKAGE.length + 1) } });
  await rejects(setup({ routes: { "/releases/Synthetic_Test_Package.xlsx": stream } }).client.latestWorkbook(), "size-mismatch");
  assert.ok(cancelled);
  const encoded = () => new Response(PACKAGE, { headers: { "Content-Length": "7", "Content-Encoding": "gzip" } });
  const file = await setup({ routes: { "/releases/Synthetic_Test_Package.xlsx": encoded } }).client.latestWorkbook();
  assert.equal(file.size, PACKAGE.length);
});

test("digest mismatch with exact size is rejected", async () => {
  const altered = PACKAGE.slice(); altered[0] ^= 1;
  await rejects(setup({ pkg: altered }).client.latestWorkbook(), "digest-mismatch");
});

test("signed size and digest bind the package (boundary: 1-byte package)", async () => {
  const one = new Uint8Array([0x41]);
  const envelope = signedPayload(payloadObject({ size: 1, sha256: sha(one) }));
  const file = await setup({ envelope, pkg: one }).client.latestWorkbook();
  assert.equal(file.size, 1);
});

test("missing response body stream fails closed", async () => {
  const noBody = () => new Response(null, { status: 200 });
  await rejects(setup({ routes: { "/releases/Synthetic_Test_Package.xlsx": noBody } }).client.latestWorkbook(), "stream-unavailable");
});

// ===================== acquisition gating =====================

test("unverified metadata cannot initiate package acquisition", async () => {
  const { client, fetch } = setup();
  const verified = await client.refresh();
  const before = fetch.calls.length;
  const unsigned = JSON.parse(read("docs/releases/latest.json").toString("utf8"));
  for (const candidate of [unsigned, { ...verified }, structuredClone(verified), null, undefined, "x"]) {
    await rejects(client.workbook(candidate), "metadata-unverified");
  }
  assert.equal(fetch.calls.length, before);
  const other = setup().client;
  await rejects(other.workbook(verified), "metadata-unverified");
});

test("no unsigned fallback: unsigned latest.json is never requested", async () => {
  const routes = { "/releases/latest.json": bytesResponse(read("docs/releases/latest.json")) };
  const { client, fetch } = setup({ envelope: envelopeBytes({ signature: new Uint8Array(32) }), routes });
  await rejects(client.latestWorkbook(), "signature-invalid");
  assert.ok(fetch.calls.every((c) => !c.url.endsWith("/latest.json")));
});

// ===================== canonical interoperability =====================

test("JS canonical payload matches Python json.dumps(sort_keys, compact, ensure_ascii=False)", { skip: spawnSync("python3", ["--version"]).status !== 0 && "python3 unavailable" }, () => {
  const obj = payloadObject({ compatibility: { format: "XLSX", tested: "Excel — “quoted” ü \\ \"x\" \u0001 \t", excel: "line\nbreak" } });
  const py = spawnSync("python3", ["-I", "-c",
    "import json,sys;o=json.loads(sys.stdin.read());sys.stdout.buffer.write(json.dumps(o,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode('utf-8'))"],
    { input: JSON.stringify(obj) });
  assert.equal(py.status, 0, py.stderr.toString());
  assert.equal(py.stdout.toString("utf8"), canonicalJson(obj));
});

// ===================== site.js integration (DOM stub) =====================

function siteContext({ verifier = true, fetch, trust, declarationOverride, href = ORIGIN + "/update.html",
  navigator = { locks: { request: async (_name, action) => action() } }, storageHook } = {}) {
  const nodes = [];
  const node = (attrs) => { const n = { dataset: attrs, hidden: true, textContent: "", href: undefined }; nodes.push(n); return n; };
  const release = ["version", "main"].map((k) => node({ release: k }));
  const files = ["workbook", "distribution", "notes"].map((k) => node({ releaseFile: k }));
  const ready = node({}); const loading = node({}); const error = node({});
  const map = { "[data-release]": release, "[data-release-file]": files, "[data-release-ready]": [ready],
    "[data-release-loading]": [loading], "[data-release-error]": [error] };
  const storage = new Map();
  const context = vm.createContext({
    location: { href },
    document: { querySelectorAll: (s) => map[s] ?? [], querySelector: () => null },
    fetch, crypto: globalThis.crypto, URL, File, Response, ReadableStream, TextDecoder, TextEncoder, atob, btoa, Intl,
    localStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => { storageHook?.(k, v); storage.set(k, String(v)); } },
    console,
    ...(navigator === null ? {} : { navigator }),
  });
  context.window = context;
  if (verifier) {
    vm.runInContext(VERIFIER_SOURCE, context);
    if (trust || declarationOverride) {
      const real = context.CommunityReleaseVerifier;
      context.CommunityReleaseVerifier = { ...real, ...(trust ? { buildTrust: () => trust } : { PRODUCTION_TRUST: declarationOverride }) };
    }
  }
  vm.runInContext(SITE_SOURCE, context);
  return { context, release, files, ready, loading, error, storage };
}

test("site.js: synthetic unconfigured declaration fails closed, preserves CommunityRelease interface, makes no request", async () => {
  const fetch = mockFetch({});
  const s = siteContext({ fetch, declarationOverride: UNCONFIGURED_FIXTURE });
  const api = s.context.CommunityRelease;
  assert.ok(Object.isFrozen(api));
  assert.deepEqual(Object.keys(api), ["latest", "latestWorkbook"]);
  assert.equal(typeof api.latest.then, "function");
  await assert.rejects(api.latest, (e) => e.code === "trust-unconfigured");
  await assert.rejects(api.latestWorkbook(), (e) => e.code === "trust-unconfigured");
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(s.error.hidden, false);
  assert.equal(s.ready.hidden, true);
  assert.ok(fetch.calls.every((c) => !c.url.includes("/releases/")));
});

test("site.js: missing verifier script fails closed", async () => {
  const fetch = mockFetch({});
  const s = siteContext({ verifier: false, fetch });
  await assert.rejects(s.context.CommunityRelease.latest);
  await assert.rejects(s.context.CommunityRelease.latestWorkbook());
  assert.equal(fetch.calls.length, 0);
});

test("site.js MOCK positive: verified metadata fills page, latestWorkbook returns File", async () => {
  const fetch = mockFetch({
    "/releases/latest.signed.json": bytesResponse(envelopeBytes()),
    "/releases/Synthetic_Test_Package.xlsx": bytesResponse(PACKAGE),
  });
  const s = siteContext({ fetch, trust: mockTrust() });
  const data = await s.context.CommunityRelease.latest;
  assert.equal(data.version, "3.2.0");
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(s.release[0].textContent, "v3.2.0");
  assert.equal(s.release[1].textContent, (730).toLocaleString());
  assert.equal(String(s.files[0].href), ORIGIN + "/releases/Synthetic_Test_Package.xlsx?sha256=" + sha(PACKAGE));
  assert.equal(s.ready.hidden, false);
  const file = await s.context.CommunityRelease.latestWorkbook();
  assert.equal(file.name, "Synthetic_Test_Package.xlsx");
  assert.equal(file.size, PACKAGE.length);
  assert.ok(fetch.calls.every((c) => !c.url.endsWith("/latest.json")));
});

// ===================== update.js built-in official workbook check (DOM stub) =====================

const OFFICIAL = JSON.parse(read("docs/releases/latest.json").toString("utf8"));
const OFFICIAL_BYTES = new Uint8Array(read("docs/releases/" + OFFICIAL.file));
const altered = () => { const bytes = new Uint8Array(OFFICIAL_BYTES); bytes[5000] ^= 1; return bytes; };

function updateContext(response) {
  const listeners = {};
  const el = (id) => ({
    id, textContent: "", hidden: false, required: false, disabled: false, files: [], value: "",
    classList: { add() {}, remove() {} }, contains: () => false, removeAttribute() {}, focus() {}, replaceChildren() {}, append() {},
    addEventListener(name, fn) { (listeners[id] ??= {})[name] = fn; }, dispatchEvent() {},
  });
  const ids = ["upgrade-form", "latest-status", "old", "drop-zone", "selected", "activity", "local", "baseline", "file-link",
    "report-link", "results", "run", "working", "result-title", "outcome", "success-guidance", "counts", "issues", "details"];
  const elements = Object.fromEntries(ids.map((id) => [id, el(id)]));
  elements["upgrade-form"].elements = { target: { value: "latest" } };
  const migrateCalls = [];
  const requests = [];
  class StubURL extends URL { static createObjectURL() { return "blob:x"; } static revokeObjectURL() {} }
  const context = vm.createContext({
    document: { getElementById: (id) => elements[id], createElement: () => el("x") },
    fetch: async (url, init) => { requests.push({ url: String(url), init }); if (response instanceof Error) throw response; return response; },
    location: { href: ORIGIN + "/update.html" }, crypto: globalThis.crypto, File,
    CommunityMigration: { migrate: async (...args) => { migrateCalls.push(args); return { report: { copied_fields: {}, new_entries: [], moved: [], removed: [] }, workbook: new Uint8Array(1) }; } },
    MigrationMessages: { describe: () => ({ outcome: "ok", issues: [] }) },
    Event: class { constructor(t) { this.type = t; } }, URL: StubURL, Blob,
  });
  vm.runInContext(UPDATE_SOURCE, context);
  const submit = () => listeners["upgrade-form"].submit({ preventDefault() {} });
  return { elements, submit, migrateCalls, requests };
}

test("update.js: one click downloads, verifies and migrates the official workbook", async () => {
  const u = updateContext(new Response(OFFICIAL_BYTES));
  assert.equal(u.requests.length, 0, "nothing is fetched before the user starts an upgrade");
  const old = { name: "old.xlsx" };
  u.elements.old.files = [old];
  await u.submit();
  assert.equal(u.requests.length, 1);
  assert.equal(u.requests[0].url, ORIGIN + "/releases/" + OFFICIAL.file + "?sha256=" + OFFICIAL.sha256);
  assert.deepEqual({ ...u.requests[0].init }, { cache: "no-cache", credentials: "omit", redirect: "error" });
  assert.equal(u.migrateCalls.length, 1);
  assert.equal(u.migrateCalls[0][0], old);
  assert.equal(sha(new Uint8Array(await u.migrateCalls[0][1].arrayBuffer())), OFFICIAL.sha256);
});

test("update.js: a failed, altered or truncated download is never migrated and offers the manual route", async () => {
  for (const response of [new Response("", { status: 404 }), new TypeError("network"), new Response(altered()),
    new Response(OFFICIAL_BYTES.subarray(0, 900000)), new Response(PACKAGE)]) {
    const u = updateContext(response);
    u.elements.old.files = [{ name: "old.xlsx" }];
    await u.submit();
    assert.equal(u.migrateCalls.length, 0);
    assert.equal(u.elements["upgrade-form"].elements.target.value, "local");
    assert.equal(u.elements.local.hidden, false);
    assert.equal(u.elements.local.required, true);
    assert.match(u.elements.activity.textContent, /could not be downloaded or verified/);
    await u.submit();
    assert.equal(u.migrateCalls.length, 0, "no migration without a selected workbook");
  }
});

test("update.js: a manually selected workbook must be the official file", async () => {
  const u = updateContext(new Error("the manual route must not use the network"));
  u.elements["upgrade-form"].elements.target.value = "local";
  u.elements.old.files = [{ name: "old.xlsx" }];
  for (const bytes of [altered(), OFFICIAL_BYTES.subarray(1), PACKAGE]) {
    u.elements.local.files = [new File([bytes], OFFICIAL.file)];
    await u.submit();
    assert.equal(u.migrateCalls.length, 0);
    assert.match(u.elements.activity.textContent, /not the official blank Community Edition/);
  }
  const chosen = new File([OFFICIAL_BYTES], "renamed.xlsx");
  u.elements.local.files = [chosen];
  await u.submit();
  assert.equal(u.migrateCalls.length, 1);
  assert.equal(u.migrateCalls[0][1], chosen);
  assert.equal(u.requests.length, 0);
});

// =====================================================================================
// EXT-CLAUDE-007 corrective regression coverage (C-1 to C-6).
// Authority ADM-EXT-CLAUDE-007-CORRECTIVE-AUTH-21DEC26. All signature acceptance below is
// still MOCK. "MOCK LOCK" tests use an in-process FIFO lock manager that models the Web
// Locks exclusive-mode contract; they do not demonstrate real browser cross-tab enforcement.
// =====================================================================================

const DAY = 86400 * 1000;
const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
const ISSUED = Date.parse("2026-12-20T00:00:00Z");

// ---------- C-1 / C-2: freshness policy (SP-04) ----------

test("C-1: verifier limits encode SP-04 (90-day maximum validity, 300-second issuance tolerance)", () => {
  assert.equal(V.LIMITS.maxValiditySeconds, 90 * 86400);
  assert.equal(V.LIMITS.maxClockSkewSeconds, 300);
});

test("C-1: trust configuration bounds - 90 days and 300 s accepted; 90 days + 1 s and 301 s rejected", async () => {
  await setup({ trust: mockTrust({ maxValiditySeconds: 90 * 86400, clockSkewSeconds: 300 }) }).client.refresh();
  for (const trust of [mockTrust({ maxValiditySeconds: 90 * 86400 + 1 }), mockTrust({ clockSkewSeconds: 301 }),
    mockTrust({ maxValiditySeconds: 366 * 86400 }), mockTrust({ clockSkewSeconds: 3600 }), mockTrust({ clockSkewSeconds: -1 })]) {
    const { client, fetch } = setup({ trust });
    await rejects(client.refresh(), "trust-invalid");
    assert.equal(fetch.calls.length, 0);
  }
});

test("C-2: maximum validity boundary - exactly 90 days accepted, 90 days + 1 s rejected", async () => {
  const trust = mockTrust({ maxValiditySeconds: 90 * 86400 });
  const exact = payloadObject({ expiresAt: iso(ISSUED + 90 * DAY) });
  await setup({ trust, envelope: signedPayload(exact) }).client.refresh();
  const over = payloadObject({ expiresAt: iso(ISSUED + 90 * DAY + 1000) });
  await rejects(setup({ trust, envelope: signedPayload(over) }).client.refresh(), "validity-too-long");
});

test("C-2: future-issuance tolerance boundary - issued exactly now + 300 s accepted; now + 300.001 s and + 301 s rejected", async () => {
  await setup({ now: () => ISSUED - 300000 }).client.refresh();
  for (const t of [ISSUED - 300001, ISSUED - 301000]) {
    const { client, fetch } = setup({ now: () => t });
    await rejects(client.latestWorkbook(), "issued-in-future");
    assert.equal(packageFetches(fetch), 0);
  }
});

test("C-2: zero tolerance configuration - issuance at now accepted, 1 ms in future rejected, expiry still strict", async () => {
  const trust = mockTrust({ clockSkewSeconds: 0 });
  await setup({ trust, now: () => ISSUED }).client.refresh();
  await rejects(setup({ trust, now: () => ISSUED - 1 }).client.refresh(), "issued-in-future");
  await rejects(setup({ trust, now: () => Date.parse("2027-01-10T00:00:00Z") }).client.refresh(), "expired");
});

test("C-2: tolerance never extends expiry - metadata whose expiry is inside the tolerance window is rejected", async () => {
  // Valid issuance, expiry 1 s in the past: rejected even though |now - expiresAt| < skew.
  const p = payloadObject({ issuedAt: iso(NOW - 3600000), expiresAt: iso(NOW - 1000) });
  await rejects(setup({ envelope: signedPayload(p) }).client.refresh(), "expired");
});

test("C-2: handoff recheck - download completing at expiresAt is rejected; 1 ms before is accepted", async () => {
  const expires = Date.parse("2027-01-10T00:00:00Z");
  let t = expires - 10000;
  const a = setup({ now: () => t });
  const data = await a.client.refresh();
  t = expires;
  await rejects(a.client.workbook(data), "expired");
  t = expires - 10000;
  const b = setup({ now: () => t });
  const data2 = await b.client.refresh();
  t = expires - 1;
  const file = await b.client.workbook(data2);
  assert.equal(file.size, PACKAGE.length);
});

test("C-2: renewal must carry a higher sequence - renewed payload at equal sequence conflicts; higher sequence advances", async () => {
  const original = payloadObject();
  const store = memoryStore();
  await setup({ store, envelope: signedPayload(original) }).client.refresh();
  const renewedSame = payloadObject({ issuedAt: "2026-12-27T00:00:00Z", expiresAt: "2027-03-27T00:00:00Z" });
  const trust = mockTrust({ maxValiditySeconds: 90 * 86400 });
  const now = () => Date.parse("2026-12-28T00:00:00Z");
  await rejects(setup({ store, trust, now, envelope: signedPayload(renewedSame) }).client.refresh(), "sequence-conflict");
  const renewedHigher = { ...renewedSame, sequence: 11 };
  await setup({ store, trust, now, envelope: signedPayload(renewedHigher) }).client.refresh();
  assert.equal(store.read("community").sequence, 11);
  // The superseded payload is now a rollback even while it is unexpired.
  await rejects(setup({ store, trust, now, envelope: signedPayload(original) }).client.refresh(), "sequence-rollback");
});

// ---------- C-3: transport (default denial and explicit test-only opt-in) ----------

const LOOPBACK_URLS = ["http://127.0.0.1:8000/releases/latest.signed.json", "http://localhost:8000/releases/latest.signed.json",
  "http://[::1]:8000/releases/latest.signed.json", "http://LOCALHOST/releases/latest.signed.json", "http://127.1/releases/latest.signed.json"];

test("C-3: loopback HTTP is denied by default (no opt-in) with zero requests", async () => {
  for (const url of LOOPBACK_URLS) {
    const { client, fetch } = setup({ url, clientOptions: {} });
    await rejects(client.latestWorkbook(), "insecure-transport");
    assert.equal(fetch.calls.length, 0, url);
  }
});

test("C-3: opt-in must be the boolean true; truthy look-alikes are denied", async () => {
  for (const allowTestLoopback of ["true", 1, {}, [true], "yes", false, null]) {
    const { client, fetch } = setup({ url: LOOPBACK_URLS[0], clientOptions: { allowTestLoopback } });
    await rejects(client.refresh(), "insecure-transport");
    assert.equal(fetch.calls.length, 0, JSON.stringify(allowTestLoopback));
  }
});

test("C-3: with opt-in, deceptive and non-loopback hosts are still denied", async () => {
  for (const url of ["http://localhost.example.test/releases/latest.signed.json", "http://127.0.0.1.example.test/releases/latest.signed.json",
    "http://localhost@release.example.test/releases/latest.signed.json", "http://127.0.0.2/releases/latest.signed.json",
    "http://0.0.0.0/releases/latest.signed.json", "http://[::ffff:127.0.0.1]/releases/latest.signed.json",
    "http://localhost./releases/latest.signed.json", "http://10.0.0.1/releases/latest.signed.json",
    "ws://localhost/releases/latest.signed.json", "file://localhost/releases/latest.signed.json", "data:,x"]) {
    const { client, fetch } = setup({ url, clientOptions: { allowTestLoopback: true } });
    await rejects(client.refresh(), "insecure-transport");
    assert.equal(fetch.calls.length, 0, url);
  }
});

test("C-3: HTTPS works without any opt-in; opt-in does not relax redirect, origin or credential rules", async () => {
  const plain = setup({ clientOptions: {} });
  assert.equal((await plain.client.latestWorkbook()).size, PACKAGE.length);
  const optIn = setup({ url: LOOPBACK_URLS[0] });
  await optIn.client.latestWorkbook();
  for (const call of optIn.fetch.calls) {
    assert.equal(call.init.redirect, "error");
    assert.equal(call.init.credentials, "omit");
    assert.equal(call.init.mode, "same-origin");
    assert.equal(call.init.method, "GET");
  }
  assert.throws(() => optIn.client.packageUrl("https://release.example.test/x.xlsx"), (e) => e.code === "payload-schema");
});

test("C-3: site.js never opts in to loopback HTTP (static and behavioral)", async () => {
  assert.doesNotMatch(SITE_SOURCE, /allowTestLoopback/);
  const fetch = mockFetch({ "/releases/latest.signed.json": bytesResponse(envelopeBytes()) });
  const s = siteContext({ fetch, trust: mockTrust(), href: "http://127.0.0.1:8000/update.html" });
  await assert.rejects(s.context.CommunityRelease.latest, (e) => e.code === "insecure-transport");
  assert.equal(fetch.calls.length, 0);
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(s.error.hidden, false);
});

// ---------- C-6: transport messaging ----------

test("C-6: transport error message gives no localhost or insecure fallback guidance", () => {
  const message = new V.ReleaseVerificationError("insecure-transport").message;
  assert.match(message, /HTTPS/);
  assert.doesNotMatch(message, /localhost|127\.0\.0\.1|loopback|http:/i);
  assert.match(message, /verified local workbook/);
  for (const code of ["insecure-transport", "storage-corrupt", "locking-unavailable", "storage-unavailable"]) {
    assert.doesNotMatch(new V.ReleaseVerificationError(code).message, /clear (this )?site('s)? data|disable|bypass/i, code);
  }
});

// ---------- C-4: Web Locks (MOCK LOCK) ----------

// FIFO exclusive lock manager modelling navigator.locks.request(name, callback).
function lockManager() {
  const queues = new Map();
  const events = [];
  let active = 0; let maxActive = 0;
  return {
    events,
    get maxActive() { return maxActive; },
    held: new Set(),
    request(name, callback) {
      const previous = queues.get(name) ?? Promise.resolve();
      let release;
      const gate = new Promise((r) => { release = r; });
      queues.set(name, previous.then(() => gate));
      return previous.then(async () => {
        this.held.add(name); active += 1; maxActive = Math.max(maxActive, active); events.push(["acquire", name]);
        try { return await callback({ name, mode: "exclusive" }); }
        finally { this.held.delete(name); active -= 1; events.push(["release", name]); release(); }
      });
    },
  };
}
const LOCK_NAME = "mcu.release.highWater.v1:community";
const tick = () => new Promise((r) => setTimeout(r, 1));
// Shared "browser storage" whose reads and writes yield, so unserialized tabs interleave.
function slowStore(locks) {
  const store = memoryStore();
  const read = store.read.bind(store); const write = store.write.bind(store);
  store.unlockedWrites = 0;
  store.read = async (c) => { await tick(); return read(c); };
  store.write = async (c, r) => { if (locks && !locks.held.has(LOCK_NAME)) store.unlockedWrites += 1; await tick(); write(c, r); };
  return store;
}
const lockOption = (locks) => ({ allowTestLoopback: true, withSequenceLock: (channel, action) => locks.request("mcu.release.highWater.v1:" + channel, action) });

test("C-4 MOCK LOCK: high-water read/compare/write/readback runs only while the named lock is held", async () => {
  const locks = lockManager();
  const store = slowStore(locks);
  await setup({ store, clientOptions: lockOption(locks) }).client.latestWorkbook();
  assert.equal(store.unlockedWrites, 0);
  assert.equal(store.writes, 1);
  assert.deepEqual(locks.events, [["acquire", LOCK_NAME], ["release", LOCK_NAME]]);
});

test("C-4 MOCK LOCK: concurrent tabs with different sequences serialize; the high-water never decreases", async () => {
  for (let round = 0; round < 10; round += 1) {
    const locks = lockManager();
    const store = slowStore(locks);
    const older = setup({ store, clientOptions: lockOption(locks), envelope: signedPayload(payloadObject({ sequence: 10 })) });
    const newer = setup({ store, clientOptions: lockOption(locks), envelope: signedPayload(payloadObject({ sequence: 11 })) });
    // Alternate which tab starts first.
    const first = round % 2 ? older : newer; const second = round % 2 ? newer : older;
    const settled = await Promise.allSettled([first.client.refresh(), second.client.refresh()]);
    const [a, b] = round % 2 ? settled : [settled[1], settled[0]]; // a = older tab, b = newer tab
    assert.equal(b.status, "fulfilled");
    if (a.status === "rejected") assert.equal(a.reason.code, "sequence-rollback");
    assert.equal((await store.read("community")).sequence, 11);
    assert.equal(locks.maxActive, 1);
    assert.equal(store.unlockedWrites, 0);
  }
});

test("C-4 MOCK LOCK: conflicting equal sequences - exactly one tab wins, the other gets sequence-conflict", async () => {
  const locks = lockManager();
  const store = slowStore(locks);
  const one = payloadObject({ releaseNotes: "one.md" });
  const two = payloadObject({ releaseNotes: "two.md" });
  const results = await Promise.allSettled([
    setup({ store, clientOptions: lockOption(locks), envelope: signedPayload(one) }).client.refresh(),
    setup({ store, clientOptions: lockOption(locks), envelope: signedPayload(two) }).client.refresh(),
  ]);
  const won = results.filter((r) => r.status === "fulfilled");
  const lost = results.filter((r) => r.status === "rejected");
  assert.equal(won.length, 1);
  assert.equal(lost.length, 1);
  assert.equal(lost[0].reason.code, "sequence-conflict");
  assert.equal((await store.read("community")).payloadSha256, sha(utf8(canonicalJson(won[0].value.releaseNotes === "one.md" ? one : two))));
  assert.equal(store.writes, 1);
});

test("C-4 CHARACTERIZATION (no lock): the same equal-sequence race is not guaranteed to resolve as a conflict", async () => {
  // Demonstrates that the MOCK LOCK result above depends on serialization: without a lock both
  // tabs can read an empty history before either writes. Outcomes still fail closed or agree
  // with the stored record, but the conflict is not reliably detected.
  const store = slowStore(null);
  const one = payloadObject({ releaseNotes: "one.md" });
  const two = payloadObject({ releaseNotes: "two.md" });
  const results = await Promise.allSettled([
    setup({ store, envelope: signedPayload(one) }).client.refresh(),
    setup({ store, envelope: signedPayload(two) }).client.refresh(),
  ]);
  assert.equal(store.writes, 2, "both unserialized tabs wrote");
  assert.ok(!results.some((r) => r.status === "rejected" && r.reason.code === "sequence-conflict"), "conflict not detected without a lock");
});

test("C-4 MOCK LOCK: lock request failure fails closed with no history write and no package request", async () => {
  const store = memoryStore();
  const withSequenceLock = async () => { throw new Error("synthetic lock failure"); };
  const { client, fetch } = setup({ store, clientOptions: { allowTestLoopback: true, withSequenceLock } });
  await assert.rejects(client.latestWorkbook(), /synthetic lock failure/);
  assert.equal(store.writes, 0);
  assert.equal(packageFetches(fetch), 0);
  const aborting = setup({ store, clientOptions: { allowTestLoopback: true, withSequenceLock: () => Promise.reject(new DOMException("aborted", "AbortError")) } });
  await assert.rejects(aborting.client.refresh(), (e) => e.name === "AbortError");
  assert.equal(store.writes, 0);
});

test("C-4 MOCK LOCK: concurrent page-load refresh and user acquisition in one tab serialize and hand off a File", async () => {
  const locks = lockManager();
  const store = slowStore(locks);
  const { client, fetch } = setup({ store, clientOptions: lockOption(locks) });
  const [meta, file] = await Promise.all([client.refresh(), client.latestWorkbook()]);
  assert.equal(meta.sequence, 10);
  assert.equal(file.size, PACKAGE.length);
  assert.equal(locks.maxActive, 1);
  assert.equal(locks.events.filter(([e]) => e === "acquire").length, 2);
  assert.equal(store.writes, 1, "second refresh is an equal-sequence, equal-digest no-op");
  assert.equal(packageFetches(fetch), 1);
});

test("C-4 MOCK LOCK: another tab advancing the high-water during download blocks handoff (sequence-changed)", async () => {
  const locks = lockManager();
  const store = slowStore(locks);
  let releasePackage;
  const gate = new Promise((r) => { releasePackage = r; });
  const tabA = setup({ store, clientOptions: lockOption(locks),
    routes: { "/releases/Synthetic_Test_Package.xlsx": async () => { await gate; return new Response(PACKAGE); } } });
  const data = await tabA.client.refresh();
  const download = tabA.client.workbook(data);
  await setup({ store, clientOptions: lockOption(locks), envelope: signedPayload(payloadObject({ sequence: 11 })) }).client.refresh();
  releasePackage();
  await rejects(download, "sequence-changed");
  assert.equal((await store.read("community")).sequence, 11);
});

test("C-4 site.js MOCK LOCK: requests the per-channel lock and writes history only while it is held", async () => {
  const locks = lockManager();
  const names = [];
  const navigator = { locks: { request: (name, action) => { names.push(name); return locks.request(name, action); } } };
  let unlocked = 0;
  const fetch = mockFetch({
    "/releases/latest.signed.json": bytesResponse(envelopeBytes()),
    "/releases/Synthetic_Test_Package.xlsx": bytesResponse(PACKAGE),
  });
  const s = siteContext({ fetch, trust: mockTrust(), navigator, storageHook: () => { if (!locks.held.has(LOCK_NAME)) unlocked += 1; } });
  await s.context.CommunityRelease.latest;
  const file = await s.context.CommunityRelease.latestWorkbook();
  assert.equal(file.size, PACKAGE.length);
  assert.deepEqual(names, [LOCK_NAME, LOCK_NAME]);
  assert.equal(unlocked, 0);
  assert.equal(JSON.parse(s.storage.get(LOCK_NAME)).sequence, 10);
});

test("C-4 site.js: missing Web Locks fails closed with locking-unavailable, no history write and no package request", async () => {
  for (const navigator of [null, {}, { locks: {} }, { locks: { request: "x" } }]) {
    const fetch = mockFetch({
      "/releases/latest.signed.json": bytesResponse(envelopeBytes()),
      "/releases/Synthetic_Test_Package.xlsx": bytesResponse(PACKAGE),
    });
    const s = siteContext({ fetch, trust: mockTrust(), navigator });
    await assert.rejects(s.context.CommunityRelease.latest, (e) => e.code === "locking-unavailable");
    await assert.rejects(s.context.CommunityRelease.latestWorkbook(), (e) => e.code === "locking-unavailable");
    await new Promise((r) => setTimeout(r, 0));
    assert.equal(s.storage.size, 0);
    assert.equal(packageFetches(fetch), 0);
    assert.equal(s.error.hidden, false);
    assert.equal(s.ready.hidden, true);
  }
});

test("C-4 site.js: lock request rejection fails closed with no history write", async () => {
  const navigator = { locks: { request: async () => { throw new DOMException("denied", "SecurityError"); } } };
  const fetch = mockFetch({ "/releases/latest.signed.json": bytesResponse(envelopeBytes()) });
  const s = siteContext({ fetch, trust: mockTrust(), navigator });
  await assert.rejects(s.context.CommunityRelease.latest, (e) => e.name === "SecurityError");
  assert.equal(s.storage.size, 0);
});

// ---------- C-5: key ID bound to SHA-256 of exact DER SPKI ----------

// Records whether a key import was attempted. digest() is real; importKey always fails
// (no key material exists or is generated in this increment).
function recordingSubtle() {
  const real = globalThis.crypto.subtle;
  const calls = [];
  return {
    calls,
    digest: (alg, data) => { calls.push("digest"); return real.digest(alg, data); },
    importKey: async () => { calls.push("importKey"); throw new DOMException("synthetic", "DataError"); },
    verify: real.verify.bind(real),
  };
}
const SPKI = new Uint8Array([48, 3, 2, 1, 0, 9, 8, 7]);
const SPKI_B64 = encodeBase64Url(SPKI);
const FINGERPRINT = sha(SPKI);
const declaration = (keys) => ({ status: "configured", channel: "community", minimumSequence: 1, maxValiditySeconds: 90 * 86400,
  clockSkewSeconds: 300, policyApproval: "SYNTHETIC-TEST-ONLY", keys });

test("C-5: keyId equal to SHA-256(SPKI DER) proceeds to key import (adapter then rejects the synthetic SPKI)", async () => {
  const subtle = recordingSubtle();
  await rejects(V.buildTrust(declaration([{ keyId: FINGERPRINT, algorithm: V.PROPOSED_ALGORITHM, spki: SPKI_B64 }]), subtle), "trust-invalid");
  assert.deepEqual(subtle.calls, ["digest", "importKey"]);
});

test("C-5: fingerprint mismatches and malformed key IDs are rejected before any key import", async () => {
  const wrongBytes = new Uint8Array(SPKI); wrongBytes[7] ^= 1;
  for (const keyId of [sha(wrongBytes), FINGERPRINT.toUpperCase(), FINGERPRINT.slice(0, 63), FINGERPRINT + "0",
    "synthetic-mock-1", "", " " + FINGERPRINT, sha(utf8(SPKI_B64))]) {
    const subtle = recordingSubtle();
    await rejects(V.buildTrust(declaration([{ keyId, algorithm: V.PROPOSED_ALGORITHM, spki: SPKI_B64 }]), subtle), "trust-invalid");
    assert.ok(!subtle.calls.includes("importKey"), keyId);
  }
});

test("C-5: unsupported key declarations are rejected before key import", async () => {
  const good = { keyId: FINGERPRINT, algorithm: V.PROPOSED_ALGORITHM, spki: SPKI_B64 };
  for (const entry of [null, "x", [], { ...good, extra: 1 }, { keyId: good.keyId, algorithm: good.algorithm },
    { ...good, algorithm: MOCK_ALG }, { ...good, algorithm: "RSA-PSS-SHA512" }, { ...good, algorithm: "__proto__" },
    { ...good, spki: SPKI_B64 + "=" }, { ...good, spki: "" }, { ...good, verify: async () => true }]) {
    const subtle = recordingSubtle();
    await rejects(V.buildTrust(declaration([entry]), subtle), "trust-invalid");
    assert.ok(!subtle.calls.includes("importKey"), JSON.stringify(entry));
  }
  // A declaration whose second key mismatches is rejected as a whole.
  const subtle = recordingSubtle();
  await rejects(V.buildTrust(declaration([good, { ...good, keyId: sha(utf8("other")) }]), subtle), "trust-invalid");
});

test("C-5: buildTrust without WebCrypto fails closed; synthetic unconfigured trust rejects", async () => {
  await rejects(V.buildTrust(declaration([{ keyId: FINGERPRINT, algorithm: V.PROPOSED_ALGORITHM, spki: SPKI_B64 }]), undefined), "crypto-unavailable");
  assert.ok(Object.isFrozen(V.PRODUCTION_TRUST));
  await rejects(V.buildTrust(UNCONFIGURED_FIXTURE, globalThis.crypto.subtle), "trust-unconfigured");
});

test("buildTrust output is accepted by createReleaseClient and reaches signature verification", async () => {
  // A real public key (C2SP Wycheproof rsa_pss_3072_sha256_mgf1_32, first group; no private key here)
  // with a wrong signature. Earlier tests passed hand-made trust to the client, so they could not see
  // that the client rejected everything buildTrust returned.
  const spki = "MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAxv4jeSVmAjwmUofFrG9xVBwJlNEdBZ7mQDmG76IcJLUb2R2IYvnfeaTjKOPifIPfJgslqbQ0IK_8RLUejXUltvKcNypAUQRzIAdSemLtgvrHP0iSqA4JaCpBpYzTRwF_O-fYATNPktkyGq_VO1G_-r_HUs_Mrgse4Dva_55CjMHBF_GslrT-I_jCPmOBGGpm_VkokzmuVcS82tv_hKvapTIkDU4dKLLQSB2t07JGVXyo_hgJKBdzCznm7jeP_MhbGf_ckWqbmRprZtSpx7q19eejciEBFC56QQjBXVc7FSieB-RurqB7QsKry6Mw6ZVUtGVhZbtMDbK2OToH7KV1xRqTxOFb2w90eQlEfj7-NMZ8qJVLUw5WogobbYTUXtG806pY7AbxhO5YV6qoGeHMqaJvTijWuXfTORbbmJbSUtGvp2Lih8sNOEzHW_5T9Oki0C3QpIHAQuLTBrSzwYk3HldbJeAAWhZM9p3Ql25NW-R2gG6mvmCE5xq09axcGxIDAgMBAAE";
  const keyId = sha(Buffer.from(spki, "base64url"));
  const trust = await V.buildTrust(declaration([{ keyId, algorithm: V.PROPOSED_ALGORITHM, spki }]), globalThis.crypto.subtle);
  const payload = utf8(canonicalJson(payloadObject()));
  const envelope = utf8(canonicalJson({ version: 1, algorithm: V.PROPOSED_ALGORITHM, keyId,
    payload: encodeBase64Url(payload), signature: encodeBase64Url(new Uint8Array(384).fill(1)) }));
  const { client, fetch } = setup({ trust, envelope });
  await rejects(client.refresh(), "signature-invalid");
  assert.equal(fetch.calls.length, 1);
});

test("integration: expired verified metadata cannot initiate a package request", async () => {
  let time = NOW;
  const {client, fetch} = setup({now: () => time});
  const data = await client.refresh();
  time = Date.parse(data.expiresAt);
  await rejects(client.workbook(data), "expired");
  assert.equal(packageFetches(fetch), 0);
});

test("integration: expiry during high-water read prevents File handoff", async () => {
  let time = NOW, advance = false;
  const store = memoryStore(), read = store.read.bind(store);
  store.read = async channel => {
    const record = read(channel);
    if (advance) time = Date.parse("2027-01-10T00:00:00Z");
    return record;
  };
  const {client} = setup({store, now: () => time});
  const data = await client.refresh();
  advance = true;
  await rejects(client.workbook(data), "expired");
});

test("integration: expiry while awaiting the sequence lock prevents history mutation", async () => {
  let time = NOW;
  const withSequenceLock = async (_channel, action) => {
    time = Date.parse("2027-01-10T00:00:00Z");
    return action();
  };
  const {client, store} = setup({now: () => time, clientOptions: {allowTestLoopback:true, withSequenceLock}});
  await rejects(client.refresh(), "expired");
  assert.equal(store.writes, 0);
});
