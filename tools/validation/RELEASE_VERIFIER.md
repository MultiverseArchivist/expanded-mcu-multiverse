# Release verifier (EXT-CLAUDE-005; corrected by EXT-CLAUDE-007)

Status: **dormant. Signing is deferred past v3.2.0 by the Owner’s decision of 24 December 2026.** The code is implemented with production trust UNCONFIGURED, so it makes no request and `update.js` does not use it. The updaters check a built-in workbook fingerprint instead. Not approved for publication.

## What it does

`docs/assets/release-verifier.js` defines `globalThis.CommunityReleaseVerifier`. `docs/assets/site.js` uses it to build `CommunityRelease.latest` and `CommunityRelease.latestWorkbook()`. Both interfaces and the `File` result are unchanged.

Acquisition order (each step fails closed):

1. Transport: the envelope URL must be HTTPS, or HTTP with explicit test-only opt-in on a loopback host (`localhost`, `127.0.0.1`, `[::1]`) for test harnesses only. The opt-in must be the boolean `true`; `site.js` never sets it, so production pages require HTTPS. WebCrypto must be present.
2. Trust: the configured trust must be valid. Production trust is `{status: "unconfigured"}`, so no request is made.
3. Fetch `releases/latest.signed.json`: `GET`, `credentials: "omit"`, `redirect: "error"`, `mode: "same-origin"`, `cache: "no-store"`. Redirected responses are rejected. The stream is bounded to 128 KiB.
4. Envelope: strict UTF-8 (no BOM). Exactly the keys `algorithm`, `keyId`, `payload`, `signature` and `version` (version 1) are allowed. The bytes must equal the canonical serialization, which rejects duplicate keys, whitespace, reordering and trailing data. `payload` and `signature` are canonical unpadded base64url. The payload may be up to 64 KiB and the signature up to 1 KiB.
5. Authentication: `keyId` must map to a pinned key, and `algorithm` must equal that key's pinned algorithm, which blocks algorithm substitution. The verifier receives the exact decoded payload bytes. Only a strict `true` result is accepted. **No payload byte is parsed before this step.**
6. Metadata: strict UTF-8 JSON in canonical form. Exact keys are required, unknown fields are rejected, and integers and timestamps are bounded. The schema keeps the existing `latest.json` checks and adds `schema`, `channel`, `sequence`, `issuedAt`, `expiresAt`, `size` and `distribution.size`. Digests must be lowercase hex. File names must be plain names in the same directory.
7. Freshness (SP-04): the validity interval must be positive and no longer than the configured maximum, which cannot exceed 90 days. The verifier rejects metadata issued more than the configured tolerance in the future (at most 300 seconds). Expiration is strict: metadata is rejected once `now ≥ expiresAt`. The tolerance never extends expiry, and there is no post-expiry grace period.
8. Sequence: the sequence must be at least the bundled `minimumSequence`. A sequence below the stored high-water is rejected. An equal sequence is accepted only when the payload SHA-256 is identical. A higher sequence is written and then read back. Any storage read or write failure, or a corrupt stored record, fails closed. In the browser, `site.js` performs this step inside the Web Lock `mcu.release.highWater.v1:<channel>`. If Web Locks are unavailable, acquisition fails closed with `locking-unavailable`; there is no unserialized fallback.
9. Package: freshness is checked again before the network request; only metadata objects returned by this client's `refresh()` can start a download (WeakMap gate). If `Content-Length` is present and not encoded, it must equal the signed `size`. The streamed byte count must equal `size` exactly. SHA-256 must equal the signed `sha256`.
10. Handoff: freshness and the high-water record are checked again; freshness is rechecked after the awaited read immediately before the `File` is created. Freshness is also checked after waiting on the sequence lock and before history mutation. The initial metadata GET may precede the lock; no history mutation or package request proceeds on lock failure.

While signing is deferred, `update.js` downloads one fixed workbook and accepts it only if its size and SHA-256 equal the values built into the script. A workbook selected by the user gets the same check. `latest.json` is never consulted. Reconnecting `update.js` to this verifier is part of any later signing activation.

## Canonical payload form

The payload is the UTF-8 encoding of:

```python
json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
```

It has no BOM and no trailing newline. The envelope uses the same form. The test suite cross-checks JavaScript and Python output.

## Trust interfaces

```js
trust = {
  status: "configured", channel: "community",
  minimumSequence: <int ≥1>, maxValiditySeconds: <60..7776000>, clockSkewSeconds: <0..300>,
  keys: [{ keyId, algorithm, verify: async (payloadBytes, signatureBytes) => true|false }]
}
```

`buildTrust(declaration, subtle)` builds `keys` from entries with exactly the fields `{keyId, algorithm, spki}`. It requires a non-empty `policyApproval` reference and a registered adapter. Each `keyId` must equal the lowercase hexadecimal SHA-256 of the exact DER SPKI bytes; a mismatch, any other key ID form or any extra field is rejected before the key is imported. The only registered adapter is `createProposedRsaPssSha256Verifier`: RSA-PSS, SHA-256, 3072-bit modulus, e = 65537, salt length exactly 32 bytes, `rsaEncryption`-OID SPKI DER, 384-byte signature. These parameters match Owner-approved SP-01, but **the adapter has had no positive cryptographic test** (SP-08 pending) and no production key or trust is configured.

## Threat-model distinctions

| Scenario | Effect once trust is configured |
|---|---|
| Release asset compromise (files under `docs/releases/` altered or replayed) | Detected by signature, sequence, freshness, size and digest checks. |
| Complete website compromise (attacker controls the JavaScript) | **Not protected.** The verifier and its trust anchor come from the same origin, so the attacker can replace both. |
| Browser storage reset or tampering | **Not tamper-proof.** Clearing site data resets the floor to the bundled `minimumSequence`. Any older signed metadata above that floor and still unexpired is then accepted. Tampering that leaves a malformed record fails closed. Tampering that leaves a well-formed record can lower the floor. |
| Untrusted or inaccurate clock | Freshness depends on the device clock. A clock set back can extend acceptance of expired metadata, and a clock set forward can reject valid metadata. Expiry bounds the replay window only on a correct clock. |
| Authorized rollback and recovery | Publish **new** signed metadata with a **higher** sequence that points to the earlier workbook. Lowering the sequence is always rejected. Clients that see a corrupt record use the independently verified manual route; storage reset requires approved recovery guidance. Browser sequence updates use Web Locks; actual cross-tab behavior requires qualification. |

## Integration (integration-team work, not done here)

1. Add `<script defer src="assets/release-verifier.js?v=…"></script>` **before** `assets/site.js` on every page that loads `site.js`, then run `tools/fingerprint_assets.py`.
2. While signing is deferred, `tools/validation/release_browser.py` mode `3.1.0 latest` exercises the built-in fingerprint route and requires that `latest.signed.json` is never requested.
3. Activation (separate authority) requires an approved algorithm and key, a `PRODUCTION_TRUST` declaration with `policyApproval`, a published `releases/latest.signed.json` produced by an offline signer, decisions on validity, skew and minimum sequence, and changing `update.js` to use this verifier.
4. Update `docs/offline/UPGRADE.md` and the `update.html` privacy text to describe signed verification and the manual route.

## Tests

```sh
node --test tools/validation/test_release_verifier.mjs
```

EXT-CLAUDE-007 tests labelled `MOCK LOCK` use an in-process FIFO lock that models the Web Locks exclusive contract. They do not demonstrate real cross-tab enforcement, which requires Chromium and Firefox qualification.

The tests use Node.js 20 or later, with no dependencies and no network. Signature acceptance in tests uses **mock** verifiers (`MOCK-SHA256-NOT-CRYPTO`) and is not cryptographic evidence.
