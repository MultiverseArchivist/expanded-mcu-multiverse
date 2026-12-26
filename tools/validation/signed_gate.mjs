// Offline publication gate: real WebCrypto + embedded production trust only.
// No arbitrary URL, network access, test trust, key generation or fallback.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
const root = resolve(process.argv[2]);
await import(pathToFileURL(resolve(root,"docs/assets/release-verifier.js")).href);
const V = globalThis.CommunityReleaseVerifier;
const url = "https://publication.invalid/releases/latest.signed.json";
let history = null;
const client = V.createReleaseClient({
  envelopeUrl:url, trust:V.buildTrust(V.PRODUCTION_TRUST,globalThis.crypto?.subtle),
  subtle:globalThis.crypto?.subtle, now:Date.now,
  store:{read:()=>history,write:(_channel,record)=>{history=record;}},
  withSequenceLock:(_channel,action)=>action(), // single offline process, profile pins exact sequence
  fetch:async (requested, init)=>{
    if(String(requested)!==url || init.method!=="GET") throw Error("Unexpected gate request");
    return new Response(readFileSync(resolve(root,"docs/releases/latest.signed.json")));
  }
});
try { console.log(V.internals.canonicalJson(await client.refresh())); }
catch(e) { console.error("Signed gate rejected:",e.code||e.message); process.exitCode=1; }
