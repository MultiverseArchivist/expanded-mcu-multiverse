// Checks the maintainer's signature on a release's checksum list, then looks files up in that list.
// The public key below is also published at thearchivistsatlas.com, so a copy of it can be compared there.
(function (root) {
  "use strict";
  // SPKI (DER, base64) of the RSA-3072 release key. KEY_ID is the SHA-256 of those bytes.
  const KEY = Object.freeze({
    id: "b7e8198fb7ffe275cbca8ef94a2806d8cee658738e9735a32af94d2432d32271",
    spki: "MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA3aTR8wRVDLJsvidySY4ruDbRzNSGVDNlxfIWncWka637cCQp8OGgfjj2fEZmZPYloNQPFhW0i8qyfH9BNsrpLifgTvx9iK/y5WRQhc6diBJl/lsPPKOScT82BsF/wOeJqA+FO2vByVVdeioE1tN61iAEKDCWRW09U71otf1jqtqCBuGRFEJOX9VA2U7CIVEoaxYL8EQP9IHoC9v0fxerU7qFAURESwGmIwhAoBy37EQbdt7l90hGnzGWhfkbw2WFWiobEt5XBbd49X4I0JDsXvEvaBIMZZOzfk/4Mk+IB0Sd4hOsAX7v69MJO0oBLvkF8E30SU6Z0m9XqQrjmr7qBQcZZXF6HiMVV+h3h/cGukY91j48cioF6yMnTTgzzOohK8bqzTvs3UzA17mVU/GdGYRlGBaklfwYTwYwGIzqIjrubqRonW6KOjJ+zrAubPbDD4THPAkAyG1r7elZW0FkAw7+CHFQz5lDL4QpQxnMjWsStK58HaMVJwAAnrvwqD7JAgMBAAE=",
  });
  const ALGORITHM = "RSA-PSS-SHA256";
  const hex = (buffer) => Array.from(new Uint8Array(buffer), (byte) => byte.toString(16).padStart(2, "0")).join("");
  const sha256 = async (bytes) => hex(await crypto.subtle.digest("SHA-256", bytes));

  function fromBase64(text, length) {
    if (typeof text !== "string" || !/^[A-Za-z0-9+/]+={0,2}$/.test(text)) throw new Error("Malformed signature data.");
    const bytes = Uint8Array.from(atob(text), (char) => char.charCodeAt(0));
    if (length && bytes.length !== length) throw new Error("Malformed signature data.");
    return bytes;
  }

  // Returns a Map of file name to SHA-256. Throws unless the list carries a valid signature from KEY.
  async function verifyList(listBytes, signatureText) {
    if (listBytes.byteLength > 65536 || signatureText.length > 4096) throw new Error("Release list is too large.");
    const signed = JSON.parse(signatureText);
    if (signed?.algorithm !== ALGORITHM || signed.keyId !== KEY.id) throw new Error("The release list was not signed with the release key.");
    const spki = fromBase64(KEY.spki);
    if (await sha256(spki) !== KEY.id) throw new Error("The release key is damaged.");
    const key = await crypto.subtle.importKey("spki", spki, { name: "RSA-PSS", hash: "SHA-256" }, false, ["verify"]);
    if (key.algorithm.modulusLength !== 3072) throw new Error("The release key is damaged.");
    if (!await crypto.subtle.verify({ name: "RSA-PSS", saltLength: 32 }, key, fromBase64(signed.signature, 384), listBytes)) {
      throw new Error("The release list signature is not valid.");
    }
    const files = new Map();
    for (const line of new TextDecoder("utf-8", { fatal: true }).decode(listBytes).split("\n").filter(Boolean)) {
      const match = /^([0-9a-f]{64})  ([A-Za-z0-9._\/-]+)$/.exec(line);
      if (!match || files.has(match[2])) throw new Error("Malformed release list.");
      files.set(match[2], match[1]);
    }
    return files;
  }

  root.CommunitySignature = Object.freeze({ KEY, sha256, verifyList });
})(globalThis);
