// Tests of the web app's calls to the backend and to Cognito. Run: node --test tests/*.mjs
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

const stored = new Map();
globalThis.window = { APP_CONFIG: { apiUrl: "https://api.test", region: "us-east-1", clientId: "client" } };
globalThis.sessionStorage = {
  getItem: (key) => stored.get(key) ?? null,
  setItem: (key, value) => stored.set(key, value),
  removeItem: (key) => stored.delete(key),
};
let requests;
globalThis.fetch = async (url, { method, headers, body }) => {
  requests.push({ url, method, action: headers["X-Amz-Target"]?.split(".")[1], body: JSON.parse(body) });
  return new Response("{}");
};

const api = await import("../web/api.js");
const auth = await import("../web/auth.js");

const order = { order_id: "o1", customer_name: "Dana", product_description: "2 chairs", price: 120.5 };
const { order_id, ...fields } = order;

beforeEach(() => {
  requests = [];
  const claims = btoa(JSON.stringify({ exp: Date.now() / 1000 + 3600 }));
  sessionStorage.setItem("session", JSON.stringify({ IdToken: `a.${claims}.c`, AccessToken: "access", RefreshToken: "refresh" }));
});

test("an edit sends only the changed fields, so it cannot undo a newer change", async () => {
  await api.updateOrder(order, { ...fields, customer_name: "Dana Levi" });
  assert.equal(requests[0].url, "https://api.test/orders/o1");
  assert.deepEqual(requests[0].body, { customer_name: "Dana Levi" });
});

test("an edit without changes sends nothing", async () => {
  assert.deepEqual(await api.updateOrder(order, fields), order);
  assert.equal(requests.length, 0);
});

test("logging out ends only this device's session", async () => {
  await auth.logout();
  assert.equal(sessionStorage.getItem("session"), null);
  assert.equal(requests[0].action, "RevokeToken");
  assert.deepEqual(requests[0].body, { ClientId: "client", Token: "refresh" });
});

test("a forgotten password is replaced with a code from the email", async () => {
  await auth.forgotPassword("a@b.c");
  await auth.resetPassword("a@b.c", "123", "Secret123");
  assert.deepEqual(requests.map(({ action, body }) => [action, body]), [
    ["ForgotPassword", { ClientId: "client", Username: "a@b.c" }],
    ["ConfirmForgotPassword", { ClientId: "client", Username: "a@b.c", ConfirmationCode: "123", Password: "Secret123" }],
  ]);
});
