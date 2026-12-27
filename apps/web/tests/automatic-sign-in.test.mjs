import assert from "node:assert/strict";
import test from "node:test";
import { automaticProvider } from "../src/lib/automaticSignIn.ts";

const iap = { id: "iap", label: "Google", start_url: "/v1/auth/iap" };
const google = { id: "google", label: "Google", start_url: "/v1/auth/oidc/google/start" };
const fresh = { error: null, signedOut: false, lastAttempt: 0, now: 1_000_000 };

test("continues by itself only behind IAP", () => {
  assert.equal(automaticProvider([google, iap], fresh), iap);
  assert.equal(automaticProvider([google], fresh), null);
  assert.equal(automaticProvider([], fresh), null);
});

test("waits for the person after an error, a sign-out or a recent attempt", () => {
  assert.equal(automaticProvider([iap], { ...fresh, error: "not_invited" }), null);
  assert.equal(automaticProvider([iap], { ...fresh, signedOut: true }), null);
  assert.equal(automaticProvider([iap], { ...fresh, lastAttempt: 999_000 }), null);
});
