import test from "node:test";
import assert from "node:assert/strict";
import { extractCode, authorizeUrl, credentialsReady } from "./schwab.js";

test("extractCode reads full redirect and bare code", () => {
  assert.equal(
    extractCode("https://127.0.0.1/?code=abc%2F123&session=x"),
    "abc/123"
  );
  assert.equal(extractCode("?code=plaincode"), "plaincode");
  assert.equal(extractCode("code=only"), "only");
  assert.equal(extractCode("rawtoken"), "rawtoken");
});

test("extractCode rejects empty and error redirects", () => {
  assert.throws(() => extractCode(""), /Paste the full redirect/);
  assert.throws(
    () => extractCode("https://127.0.0.1/?error=access_denied&error_description=Nope"),
    /access_denied|Nope/
  );
});

test("authorizeUrl needs SCHWAB_APP_KEY", () => {
  const prior = process.env.SCHWAB_APP_KEY;
  delete process.env.SCHWAB_APP_KEY;
  assert.equal(credentialsReady(), false);
  assert.throws(() => authorizeUrl("unit"), /SCHWAB_APP_KEY/);
  process.env.SCHWAB_APP_KEY = "unit-test-key";
  const url = authorizeUrl("state1");
  assert.match(url, /^https:\/\/api\.schwabapi\.com\/v1\/oauth\/authorize\?/);
  assert.match(url, /client_id=unit-test-key/);
  assert.match(url, /redirect_uri=https%3A%2F%2F127\.0\.0\.1/);
  if (prior == null) delete process.env.SCHWAB_APP_KEY;
  else process.env.SCHWAB_APP_KEY = prior;
});
