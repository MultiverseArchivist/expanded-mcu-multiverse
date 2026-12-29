// Checks release signing with throwaway keys made in memory for each run. No key is read, written or printed.
// The website check (docs/assets/signature.js) and the offline check (migrate_progress.py) must agree on every case.
import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const read = (name) => fs.readFileSync(path.join(root, name));
const source = read("docs/assets/signature.js").toString();
const release = JSON.parse(read("docs/releases/latest.json"));
const listing = read(`docs/releases/v${release.version}_SHA256SUMS.txt`);
const envelope = read(`docs/releases/v${release.version}_SHA256SUMS.sig.json`).toString();
const sha256 = (data) => crypto.createHash("sha256").update(data).digest("hex");

function load(text) {
  const context = vm.createContext({ crypto: globalThis.crypto, atob, TextDecoder, Uint8Array, Map, JSON, Error });
  vm.runInContext(text, context);
  return context.CommunitySignature;
}
function newKey(bits = 3072) {
  const { privateKey, publicKey } = crypto.generateKeyPairSync("rsa", { modulusLength: bits });
  const spki = publicKey.export({ type: "spki", format: "der" });
  return { privateKey, id: sha256(spki), spki: spki.toString("base64") };
}
const withKey = (key) => load(source.replace(/id: "[0-9a-f]{64}"/, `id: "${key.id}"`).replace(/spki: "[^"]+"/, `spki: "${key.spki}"`));
const sign = (key, data, { hash = "sha256", salt = 32, padding = crypto.constants.RSA_PKCS1_PSS_PADDING } = {}) =>
  crypto.sign(hash, data, { key: key.privateKey, padding, ...(padding === crypto.constants.RSA_PKCS1_PSS_PADDING ? { saltLength: salt } : {}) });
const wrap = (key, signature, more = {}) => JSON.stringify({ algorithm: "RSA-PSS-SHA256", keyId: key.id, signature: signature.toString("base64"), ...more });

// The offline updater's own functions, run on a release folder with the same throwaway key.
const PYTHON = `
import base64, json, pathlib, sys, tempfile
sys.path.insert(0, sys.argv[1]); sys.dont_write_bytecode = True
import migrate_progress as m
given = json.load(sys.stdin); m.RELEASE_KEY_ID, m.RELEASE_KEY_SPKI = given['id'], given['spki']; out = []
for case in given['cases']:
    with tempfile.TemporaryDirectory() as d:
        (pathlib.Path(d)/'SHA256SUMS.txt').write_bytes(base64.b64decode(case['list'])); (pathlib.Path(d)/'SHA256SUMS.sig.json').write_text(case['signature'])
        try: m.check_signature(pathlib.Path(d)); out.append(True)
        except ValueError: out.append(False)
print(json.dumps(out))`;
function offline(key, cases) {
  const run = spawnSync("python3", ["-B", "-c", PYTHON, path.join(root, "docs/offline")], {
    input: JSON.stringify({ id: key.id, spki: key.spki, cases: cases.map(([, list, signature]) => ({ list: list.toString("base64"), signature })) }), encoding: "utf8" });
  assert.equal(run.status, 0, run.stderr);
  return JSON.parse(run.stdout);
}
async function website(checker, list, signature) {
  try { return (await checker.verifyList(new Uint8Array(list), signature)).get(release.file) === release.sha256; } catch { return false; }
}

test("this release's list, signature and built-in key belong together", async () => {
  const checker = load(source);
  const files = await checker.verifyList(new Uint8Array(listing), envelope);
  assert.equal(files.get(release.file), release.sha256);
  assert.equal(sha256(read(`docs/releases/${release.file}`)), release.sha256);
  assert.deepEqual(offline(checker.KEY, [["", listing, envelope]]), [true]);
});

test("both updaters accept only a correct signature from the release key", async () => {
  const key = newKey(), other = newKey(), checker = withKey(key), good = sign(key, listing);
  const flipped = (data, at) => { const copy = Buffer.from(data); copy[at] ^= 1; return copy; };
  const elsewhere = Buffer.from(`${"0".repeat(64)}  Another_Release.xlsx\n`);
  const swapped = Buffer.from(listing.toString().replace(release.sha256, "0".repeat(64)));
  const cases = [
    ["correct", listing, wrap(key, good), true],
    ["first byte of the list changed", flipped(listing, 0), wrap(key, good)],
    ["last byte of the list changed", flipped(listing, listing.length - 1), wrap(key, good)],
    ["line added to the list", Buffer.concat([listing, Buffer.from(`${"1".repeat(64)}  extra.txt\n`)]), wrap(key, good)],
    ["empty list", Buffer.alloc(0), wrap(key, good)],
    ["first byte of the signature changed", listing, wrap(key, flipped(good, 0))],
    ["last byte of the signature changed", listing, wrap(key, flipped(good, 383))],
    ["zero signature", listing, wrap(key, Buffer.alloc(384))],
    ["largest signature", listing, wrap(key, Buffer.alloc(384, 255))],
    ["short signature", listing, wrap(key, good.subarray(1))],
    ["another key", listing, wrap(key, sign(other, listing))],
    ["another key, honestly named", listing, wrap(other, sign(other, listing))],
    ["another method named", listing, wrap(key, good, { algorithm: "none" })],
    ["PKCS #1 v1.5 padding", listing, wrap(key, sign(key, listing, { padding: crypto.constants.RSA_PKCS1_PADDING }))],
    ["no salt", listing, wrap(key, sign(key, listing, { salt: 0 }))],
    ["another salt length", listing, wrap(key, sign(key, listing, { salt: 20 }))],
    ["SHA-512", listing, wrap(key, sign(key, listing, { hash: "sha512" }))],
    ["not JSON", listing, "x"], ["empty JSON", listing, "{}"], ["JSON null", listing, "null"], ["JSON list", listing, "[]"],
    ["correctly signed list of another release", elsewhere, wrap(key, sign(key, elsewhere))],
    ["correctly signed list with another workbook fingerprint", swapped, wrap(key, sign(key, swapped))],
  ];
  const python = offline(key, cases);
  for (const [i, [name, list, signature, expected = false]] of cases.entries()) {
    assert.equal(await website(checker, list, signature), expected, `website: ${name}`);
    assert.equal(python[i], expected, `offline: ${name}`);
  }
});

test("a damaged or shorter built-in key is refused", async () => {
  const key = newKey(), short = newKey(2048);
  for (const bad of [{ ...key, id: "0".repeat(64) }, short]) {
    const signer = bad === short ? short : key, signature = wrap(bad, sign(signer, listing));
    assert.equal(await website(withKey(bad), listing, signature), false);
    assert.deepEqual(offline(bad, [["", listing, signature]]), [false]);
  }
});

test("the website refuses a malformed list even when it is correctly signed", async () => {
  const key = newKey(), checker = withKey(key), text = listing.toString();
  for (const bad of [text + text, text.replace("  ", " "), text.toUpperCase(), text.replaceAll("\n", "\r\n"), text + `${"1".repeat(64)}  ..\\up.txt\n`]) {
    const list = Buffer.from(bad);
    assert.equal(await website(checker, list, wrap(key, sign(key, list))), false);
  }
});

test("no signature code has an off switch or a private key", () => {
  for (const name of ["docs/assets/signature.js", "docs/assets/update.js", "docs/offline/migrate_progress.py"]) {
    const text = read(name).toString();
    assert.doesNotMatch(text, /PRIVATE KEY|allowTest|insecure|skipSignature/i, name);
  }
  assert.equal(read("docs/offline/migrate_progress.py").toString().split("check_signature(Path(__file__).resolve().parent)").length, 2);
  assert.equal(read("docs/assets/update.js").toString().split("await checkSignature()").length, 2);
});
