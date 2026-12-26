/*
 * Release acquisition and verification boundary (EXT-CLAUDE-005; EXT-CLAUDE-007 corrections).
 *
 * Authenticates a detached-signature envelope over exact payload bytes before any
 * release metadata is parsed or trusted, enforces signed freshness and a release
 * sequence high-water mark, then downloads the workbook with exact authenticated
 * size and SHA-256 enforcement.
 *
 * PRODUCTION TRUST IS DELIBERATELY UNCONFIGURED. The signing algorithm, key format,
 * key custody, rotation/revocation, validity interval and high-water policy are
 * pending approval. Until PRODUCTION_TRUST is replaced under separate authority,
 * automatic acquisition fails closed and the explicit manual route remains.
 *
 * Threat-model limits (see RELEASE_VERIFIER.md):
 *  - Protects against release-asset compromise (altered or replayed metadata or
 *    packages under docs/releases) when trust is configured.
 *  - Does NOT protect against complete website compromise: this script and any
 *    trust anchor embedded in it are delivered by the same origin.
 *  - Browser storage is not tamper-proof. Clearing or editing site data resets the
 *    high-water mark to the bundled minimum sequence.
 *  - Local clocks are untrusted. Freshness depends on the device clock.
 */
(function (root) {
  "use strict";

  const LIMITS = Object.freeze({
    envelopeBytes: 128 * 1024,
    payloadBytes: 64 * 1024,
    signatureBytes: 1024,
    workbookBytes: 25 * 1024 * 1024,
    distributionBytes: 1024 * 1024 * 1024,
    sequence: 2147483647,
    inventory: 1000000,
    text: 4096,
    // SP-04 (Owner-approved): at most 90 days of signed validity and at most five
    // minutes of future-issuance tolerance. Expiry has no tolerance.
    maxValiditySeconds: 90 * 86400,
    maxClockSkewSeconds: 300,
  });
  const ENVELOPE_VERSION = 1;
  const PAYLOAD_SCHEMA = 1;
  const PROPOSED_ALGORITHM = "RSA-PSS-SHA256";
  const WORKBOOK_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]"]);

  // Pending policy approval. Do not replace without explicit authority.
  const PRODUCTION_TRUST = Object.freeze({
    status: "unconfigured",
    reason: "Release signing policy and trust anchors are pending approval.",
  });

  const MESSAGES = Object.freeze({
    "trust-unconfigured": "Automatic release verification is not configured yet.",
    "insecure-transport": "Automatic download requires the secure (HTTPS) website. Choose a verified local workbook instead.",
    "locking-unavailable": "This browser cannot safely record verified release history.",
    "crypto-unavailable": "This browser cannot verify the release automatically.",
    "storage-unavailable": "This browser cannot record verified release history.",
    "storage-corrupt": "The stored release history is damaged. Choose a verified local workbook; reset only under approved recovery guidance.",
    "sequence-rollback": "The published release information is older than one already verified.",
    "sequence-conflict": "The published release information conflicts with one already verified.",
    "sequence-below-minimum": "The published release information is older than this website accepts.",
    "sequence-changed": "The verified release changed during download. Try again.",
    expired: "The published release information has expired.",
    "issued-in-future": "The published release information is dated in the future. Check this device's clock.",
    "clock-unavailable": "This device's clock is unavailable.",
    "size-mismatch": "The workbook size did not match the verified release.",
    "digest-mismatch": "The workbook checksum did not match the verified release.",
    "metadata-unverified": "Only verified release information can start a download.",
    "stream-unavailable": "This browser cannot stream the release download.",
    "http-error": "The release file could not be loaded.",
    redirected: "The release file was redirected and was not trusted.",
  });

  class ReleaseVerificationError extends Error {
    constructor(code) {
      super(MESSAGES[code] || "The release information could not be verified.");
      this.name = "ReleaseVerificationError";
      this.code = code;
    }
  }
  function fail(code) { throw new ReleaseVerificationError(code); }

  // ---------- strict encoding helpers ----------

  function isPlainObject(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
  }
  function exactKeys(value, keys) {
    return isPlainObject(value) && Object.keys(value).length === keys.length &&
      keys.every((key) => Object.prototype.hasOwnProperty.call(value, key));
  }
  function boundedInteger(value, min, max) {
    return Number.isSafeInteger(value) && value >= min && value <= max;
  }

  // Compact JSON with recursively sorted keys. Equivalent to Python
  // json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
  // for the ASCII keys, strings and integers this schema permits.
  function canonicalJson(value) {
    if (Array.isArray(value)) return "[" + value.map(canonicalJson).join(",") + "]";
    if (isPlainObject(value)) {
      return "{" + Object.keys(value).sort()
        .map((key) => JSON.stringify(key) + ":" + canonicalJson(value[key])).join(",") + "}";
    }
    return JSON.stringify(value);
  }

  function toBytes(view) {
    if (!ArrayBuffer.isView(view)) fail("stream-invalid");
    return new Uint8Array(view.buffer, view.byteOffset, view.byteLength);
  }

  function encodeBase64Url(bytes) {
    let binary = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function decodeBase64Url(text, maxBytes, code) {
    if (typeof text !== "string" || text.length === 0 || text.length % 4 === 1 ||
        text.length > Math.ceil(maxBytes / 3) * 4 || !/^[A-Za-z0-9_-]+$/.test(text)) fail(code);
    let binary;
    try { binary = atob(text.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((text.length + 3) % 4)); }
    catch { fail(code); }
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    if (bytes.length > maxBytes || encodeBase64Url(bytes) !== text) fail(code);
    return bytes;
  }

  function strictJson(bytes, maxBytes, code) {
    if (bytes.length === 0 || bytes.length > maxBytes) fail(code);
    let text;
    try { text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes); }
    catch { fail(code); }
    if (text.charCodeAt(0) === 0xfeff) fail(code);
    try { return { value: JSON.parse(text), text }; }
    catch { fail(code); }
  }

  async function sha256Hex(subtle, bytes) {
    const digest = new Uint8Array(await subtle.digest("SHA-256", bytes));
    return Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("");
  }

  // ---------- envelope ----------

  const ENVELOPE_KEYS = ["algorithm", "keyId", "payload", "signature", "version"];

  function parseEnvelope(bytes) {
    const { value, text } = strictJson(bytes, LIMITS.envelopeBytes, "envelope-malformed");
    if (!exactKeys(value, ENVELOPE_KEYS) || value.version !== ENVELOPE_VERSION ||
        typeof value.algorithm !== "string" || !/^[A-Z0-9-]{1,32}$/.test(value.algorithm) ||
        typeof value.keyId !== "string" || !/^[A-Za-z0-9._-]{1,64}$/.test(value.keyId)) {
      fail("envelope-schema");
    }
    // Rejects duplicate keys, reordering, whitespace and trailing data.
    if (canonicalJson(value) !== text) fail("envelope-noncanonical");
    return Object.freeze({
      algorithm: value.algorithm,
      keyId: value.keyId,
      payloadBytes: decodeBase64Url(value.payload, LIMITS.payloadBytes, "envelope-payload-encoding"),
      signatureBytes: decodeBase64Url(value.signature, LIMITS.signatureBytes, "envelope-signature-encoding"),
    });
  }

  async function authenticate(envelope, trust) {
    const key = trust.keys.get(envelope.keyId);
    if (!key) fail("unknown-key");
    if (key.algorithm !== envelope.algorithm) fail("algorithm-mismatch");
    let verified = false;
    try { verified = await key.verify(envelope.payloadBytes.slice(), envelope.signatureBytes.slice()); }
    catch { verified = false; }
    if (verified !== true) fail("signature-invalid");
  }

  // ---------- authenticated metadata ----------

  const PAYLOAD_KEYS = ["channel", "compatibility", "distribution", "expiresAt", "file", "inventory",
    "issuedAt", "releaseDate", "releaseNotes", "schema", "sequence", "sha256", "size", "version"];
  const filename = (value, extension) => typeof value === "string" && value.length <= 200 &&
    new RegExp("^[a-z0-9][a-z0-9._-]+\\." + extension + "$", "i").test(value);
  const digest = (value) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  const text = (value) => typeof value === "string" && value.trim() !== "" && value.length <= LIMITS.text;

  function timestamp(value) {
    if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value)) return NaN;
    const ms = Date.parse(value);
    return Number.isFinite(ms) && new Date(ms).toISOString() === value.slice(0, -1) + ".000Z" ? ms : NaN;
  }

  function deepFreeze(value) {
    if (isPlainObject(value)) for (const key of Object.keys(value)) deepFreeze(value[key]);
    return Object.freeze(value);
  }

  function validatePayload(bytes, trust) {
    const { value: data, text: source } = strictJson(bytes, LIMITS.payloadBytes, "payload-malformed");
    const date = new Date(data?.releaseDate + "T00:00:00Z");
    if (!exactKeys(data, PAYLOAD_KEYS) || data.schema !== PAYLOAD_SCHEMA ||
        typeof data.channel !== "string" || !/^[a-z0-9-]{1,32}$/.test(data.channel) ||
        !boundedInteger(data.sequence, 1, LIMITS.sequence) ||
        Number.isNaN(timestamp(data.issuedAt)) || Number.isNaN(timestamp(data.expiresAt)) ||
        typeof data.version !== "string" || !/^\d{1,6}\.\d{1,6}\.\d{1,6}$/.test(data.version) ||
        typeof data.releaseDate !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(data.releaseDate) ||
        Number.isNaN(+date) || date.toISOString().slice(0, 10) !== data.releaseDate ||
        !filename(data.file, "xlsx") || !digest(data.sha256) ||
        !boundedInteger(data.size, 1, LIMITS.workbookBytes) ||
        !exactKeys(data.distribution, ["file", "sha256", "size"]) ||
        !filename(data.distribution.file, "zip") || !digest(data.distribution.sha256) ||
        !boundedInteger(data.distribution.size, 1, LIMITS.distributionBytes) ||
        !filename(data.releaseNotes, "md") ||
        !exactKeys(data.inventory, ["documentary", "future", "main", "optional"]) ||
        !Object.values(data.inventory).every((n) => boundedInteger(n, 0, LIMITS.inventory)) ||
        !exactKeys(data.compatibility, ["excel", "format", "tested"]) ||
        !Object.values(data.compatibility).every(text)) {
      fail("payload-schema");
    }
    if (canonicalJson(data) !== source) fail("payload-noncanonical");
    if (data.channel !== trust.channel) fail("channel-mismatch");
    return deepFreeze(data);
  }

  function checkFreshness(metadata, nowMs, trust) {
    if (!Number.isFinite(nowMs)) fail("clock-unavailable");
    const issued = timestamp(metadata.issuedAt);
    const expires = timestamp(metadata.expiresAt);
    const skew = trust.clockSkewSeconds * 1000;
    if (expires <= issued) fail("validity-invalid");
    if (expires - issued > trust.maxValiditySeconds * 1000) fail("validity-too-long");
    // Tolerance applies to issuance only (SP-04). Expiration is strict: metadata is
    // rejected at and after expiresAt, with no post-expiry grace period.
    if (issued > nowMs + skew) fail("issued-in-future");
    if (nowMs >= expires) fail("expired");
  }

  // ---------- high-water state ----------

  function validRecord(record) {
    return exactKeys(record, ["payloadSha256", "sequence"]) &&
      boundedInteger(record.sequence, 1, LIMITS.sequence) && digest(record.payloadSha256);
  }

  async function readHighWater(store, channel) {
    let record;
    try { record = await store.read(channel); }
    catch { fail("storage-unavailable"); }
    if (record === null) return null;
    if (!validRecord(record)) fail("storage-corrupt");
    return record;
  }

  async function enforceSequence(metadata, payloadSha256, trust, store, now) {
    if (metadata.sequence < trust.minimumSequence) fail("sequence-below-minimum");
    const current = await readHighWater(store, trust.channel);
    checkFreshness(metadata, now(), trust);
    if (current) {
      if (metadata.sequence < current.sequence) fail("sequence-rollback");
      if (metadata.sequence === current.sequence) {
        if (payloadSha256 !== current.payloadSha256) fail("sequence-conflict");
        return;
      }
    }
    const next = { payloadSha256, sequence: metadata.sequence };
    try { await store.write(trust.channel, next); }
    catch { fail("storage-unavailable"); }
    const stored = await readHighWater(store, trust.channel);
    if (!stored || stored.sequence !== next.sequence || stored.payloadSha256 !== next.payloadSha256) {
      fail("storage-unavailable");
    }
  }

  function localStorageStore(getStorage, prefix = "mcu.release.highWater.v1:") {
    return Object.freeze({
      read(channel) {
        const raw = getStorage().getItem(prefix + channel);
        if (raw === null) return null;
        try { return JSON.parse(raw); } catch { return { corrupt: true }; }
      },
      write(channel, record) {
        getStorage().setItem(prefix + channel, JSON.stringify(record));
      },
    });
  }

  // ---------- trust anchors ----------

  function validateTrust(trust) {
    if (!trust || trust.status !== "configured") fail("trust-unconfigured");
    if (typeof trust.channel !== "string" || !/^[a-z0-9-]{1,32}$/.test(trust.channel) ||
        !boundedInteger(trust.minimumSequence, 1, LIMITS.sequence) ||
        !boundedInteger(trust.maxValiditySeconds, 60, LIMITS.maxValiditySeconds) ||
        !boundedInteger(trust.clockSkewSeconds, 0, LIMITS.maxClockSkewSeconds) ||
        !Array.isArray(trust.keys) || trust.keys.length === 0 || trust.keys.length > 8) {
      fail("trust-invalid");
    }
    const keys = new Map();
    for (const key of trust.keys) {
      if (!key || typeof key.keyId !== "string" || !/^[A-Za-z0-9._-]{1,64}$/.test(key.keyId) ||
          typeof key.algorithm !== "string" || !/^[A-Z0-9-]{1,32}$/.test(key.algorithm) ||
          typeof key.verify !== "function" || keys.has(key.keyId)) fail("trust-invalid");
      keys.set(key.keyId, Object.freeze({ algorithm: key.algorithm, verify: key.verify }));
    }
    return Object.freeze({
      channel: trust.channel, minimumSequence: trust.minimumSequence,
      maxValiditySeconds: trust.maxValiditySeconds, clockSkewSeconds: trust.clockSkewSeconds, keys,
    });
  }

  // SP-01 (Owner-approved policy; no production key or trust is configured):
  // RSA-PSS / SHA-256 / 3072-bit / e=65537 / salt 32, rsaEncryption-OID SPKI DER.
  // Positive cryptographic interoperability remains unqualified (SP-08).
  async function createProposedRsaPssSha256Verifier(spkiBytes, subtle) {
    if (!subtle) fail("crypto-unavailable");
    let key;
    try {
      key = await subtle.importKey("spki", spkiBytes, { name: "RSA-PSS", hash: "SHA-256" }, false, ["verify"]);
    } catch { fail("trust-invalid"); }
    const exponent = Array.from(key.algorithm.publicExponent || []).join(",");
    if (key.algorithm.modulusLength !== 3072 || (exponent !== "1,0,1" && exponent !== "0,1,0,1")) {
      fail("trust-invalid");
    }
    return Object.freeze({
      approval: "proposed-not-approved",
      algorithm: PROPOSED_ALGORITHM,
      verify: async (payload, signature) => signature.length === 384 &&
        subtle.verify({ name: "RSA-PSS", saltLength: 32 }, key, signature, payload),
    });
  }

  const ADAPTERS = Object.freeze({ [PROPOSED_ALGORITHM]: createProposedRsaPssSha256Verifier });

  // Builds verifier objects from a declarative configuration. Activation requires a
  // recorded policy approval reference and an adapter registered for the algorithm.
  // Each keyId must equal the lowercase hex SHA-256 of the exact DER SPKI bytes
  // (SP-01); the fingerprint is checked before the key is imported.
  const DECLARED_KEY_FIELDS = ["algorithm", "keyId", "spki"];
  async function buildTrust(declaration, subtle) {
    if (!declaration || declaration.status !== "configured") fail("trust-unconfigured");
    if (typeof declaration.policyApproval !== "string" || !declaration.policyApproval.trim() ||
        !Array.isArray(declaration.keys)) fail("trust-invalid");
    if (!subtle) fail("crypto-unavailable");
    const keys = [];
    for (const entry of declaration.keys) {
      if (!exactKeys(entry, DECLARED_KEY_FIELDS) || !digest(entry.keyId)) fail("trust-invalid");
      const adapter = Object.prototype.hasOwnProperty.call(ADAPTERS, entry.algorithm) && ADAPTERS[entry.algorithm];
      if (!adapter) fail("trust-invalid");
      const spkiBytes = decodeBase64Url(entry.spki, 4096, "trust-invalid");
      let fingerprint;
      try { fingerprint = await sha256Hex(subtle, spkiBytes); }
      catch { fail("crypto-unavailable"); }
      if (fingerprint !== entry.keyId) fail("trust-invalid");
      const verifier = await adapter(spkiBytes, subtle);
      keys.push({ keyId: entry.keyId, algorithm: entry.algorithm, verify: verifier.verify });
    }
    const trust = Object.freeze({ ...declaration, keys: Object.freeze(keys) });
    validateTrust(trust);
    return trust; // createReleaseClient validates and indexes the keys
  }

  // ---------- acquisition client ----------

  function secureUrl(url, allowTestLoopback) {
    return url.protocol === "https:" || (allowTestLoopback === true && url.protocol === "http:" && LOOPBACK.has(url.hostname));
  }

  async function readBounded(response, limit, code) {
    if (!response.body) fail("stream-unavailable");
    const reader = response.body.getReader();
    const chunks = [];
    let total = 0;
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        const chunk = toBytes(value);
        total += chunk.byteLength;
        if (total > limit) {
          await reader.cancel().catch(() => {});
          fail(code);
        }
        chunks.push(chunk);
      }
    } finally { reader.releaseLock(); }
    const bytes = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
    return bytes;
  }

  function createReleaseClient(options) {
    const base = new URL(options.envelopeUrl);
    const fetchFn = options.fetch;
    const store = options.store;
    const now = options.now;
    const subtle = options.subtle;
    const trustSource = Promise.resolve(options.trust);
    trustSource.catch(() => {});
    const verified = new WeakMap();

    async function ready() {
      if (!secureUrl(base, options.allowTestLoopback)) fail("insecure-transport");
      if (!subtle || typeof fetchFn !== "function" || !store || typeof now !== "function") fail("crypto-unavailable");
      let trust;
      try { trust = await trustSource; }
      catch (error) { throw error instanceof ReleaseVerificationError ? error : new ReleaseVerificationError("trust-invalid"); }
      return validateTrust(trust);
    }

    async function request(url, cache) {
      const response = await fetchFn(url, { method: "GET", cache, credentials: "omit", redirect: "error", mode: "same-origin" });
      if (response.redirected || response.type === "opaqueredirect") {
        await response.body?.cancel();
        fail("redirected");
      }
      if (!response.ok) {
        await response.body?.cancel();
        fail("http-error");
      }
      return response;
    }

    function packageUrl(file, checksum) {
      const url = new URL(file, base);
      if (url.origin !== base.origin) fail("payload-schema");
      if (checksum) url.searchParams.set("sha256", checksum);
      return url;
    }

    async function refresh() {
      const trust = await ready();
      const response = await request(base, "no-store");
      const envelope = parseEnvelope(await readBounded(response, LIMITS.envelopeBytes, "envelope-too-large"));
      await authenticate(envelope, trust);
      const metadata = validatePayload(envelope.payloadBytes, trust);
      checkFreshness(metadata, now(), trust);
      const payloadSha256 = await sha256Hex(subtle, envelope.payloadBytes);
      await (options.withSequenceLock ? options.withSequenceLock(trust.channel, () => enforceSequence(metadata, payloadSha256, trust, store, now)) : enforceSequence(metadata, payloadSha256, trust, store, now));
      checkFreshness(metadata, now(), trust);
      verified.set(metadata, Object.freeze({ trust, payloadSha256 }));
      return metadata;
    }

    async function workbook(metadata) {
      const context = typeof metadata === "object" && metadata !== null ? verified.get(metadata) : undefined;
      if (!context) fail("metadata-unverified");
      checkFreshness(metadata, now(), context.trust);
      const response = await request(packageUrl(metadata.file, metadata.sha256), "no-cache");
      const encoding = response.headers.get("Content-Encoding");
      const length = response.headers.get("Content-Length");
      if ((!encoding || encoding === "identity") && length !== null && length !== String(metadata.size)) {
        await response.body?.cancel();
        fail("size-mismatch");
      }
      const bytes = await readBounded(response, metadata.size, "size-mismatch");
      if (bytes.byteLength !== metadata.size) fail("size-mismatch");
      if (await sha256Hex(subtle, bytes) !== metadata.sha256) fail("digest-mismatch");
      // Recheck freshness and high-water immediately before handoff.
      checkFreshness(metadata, now(), context.trust);
      const current = await readHighWater(store, context.trust.channel);
      if (!current || current.sequence !== metadata.sequence || current.payloadSha256 !== context.payloadSha256) {
        fail("sequence-changed");
      }
      checkFreshness(metadata, now(), context.trust);
      return new File([bytes], metadata.file, { type: WORKBOOK_TYPE });
    }

    return Object.freeze({
      refresh,
      workbook,
      packageUrl,
      async latestWorkbook() { return workbook(await refresh()); },
    });
  }

  root.CommunityReleaseVerifier = Object.freeze({
    LIMITS,
    PROPOSED_ALGORITHM,
    PRODUCTION_TRUST,
    ReleaseVerificationError,
    createReleaseClient,
    buildTrust,
    localStorageStore,
    createProposedRsaPssSha256Verifier,
    // Exposed for synthetic regression tests.
    internals: Object.freeze({ canonicalJson, decodeBase64Url, encodeBase64Url, parseEnvelope, validatePayload, checkFreshness }),
  });
})(globalThis);
