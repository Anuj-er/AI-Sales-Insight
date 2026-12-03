/* eslint-disable @typescript-eslint/no-require-imports */
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { createBackendPoll, readUploadResponse } = require("../.next/test-build/backend-status");
const upload = require("../.next/test-build/api/upload/route").POST;
const wake = require("../.next/test-build/api/wake/route").POST;

function useEnv(t, name, value) {
  const previous = process.env[name];
  t.after(() => { if (previous === undefined) delete process.env[name]; else process.env[name] = previous; });
  process.env[name] = value;
}

test("retry a stopping or failed wake, then poll health without starting again", async t => {
  let now = 0;
  t.mock.method(Date, "now", () => now);
  const states = ["stopping", "error", "starting"];
  let healthy = false;
  let wakes = 0;
  t.mock.method(globalThis, "fetch", async url => {
    if (url === "/api/wake") {
      const state = states[wakes++];
      return Response.json({ status: state }, { status: state === "error" ? 502 : 200 });
    }
    return Response.json({ status: healthy ? "healthy" : "offline" });
  });
  const poll = createBackendPoll("https://example.test", new AbortController().signal);
  assert.equal((await poll()).status, "waiting");
  now = 30000;
  assert.equal((await poll()).status, "waiting");
  now = 60000;
  assert.deepEqual(await poll(), { status: "waking", delay: 5000 });
  now = 95000;
  await poll();
  healthy = true;
  assert.deepEqual(await poll(), { status: "ready", delay: 0 });
  assert.equal(wakes, 3);
});

test("unconfigured wake only polls health, and cancellation prevents waking", async t => {
  const controller = new AbortController();
  let wakes = 0;
  let now = 0;
  t.mock.method(Date, "now", () => now);
  t.mock.method(globalThis, "fetch", async url => {
    if (url === "/api/wake") wakes++;
    return Response.json({ status: "not_configured" }, { status: 503 });
  });
  const poll = createBackendPoll("", controller.signal);
  assert.equal((await poll()).delay, 30000);
  now = 35000;
  await poll();
  controller.abort();
  await assert.rejects(poll(), { name: "AbortError" });
  assert.equal(wakes, 1);
});

test("a healthy backend needs no wake and a non-JSON platform 413 stays actionable", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ status: "healthy" }));
  assert.equal((await createBackendPoll("", new AbortController().signal)()).status, "ready");
  assert.equal(fetch.mock.callCount(), 1);
  await assert.rejects(readUploadResponse(new Response("too large", { status: 413 })), /upload limit/);
});

test("wake proxy returns only the state", async t => {
  useEnv(t, "WAKE_SECRET", "test-wake");
  useEnv(t, "WAKE_URL", "https://example.test");
  t.mock.method(globalThis, "fetch", async (_url, options) => {
    assert.equal(options.headers["x-wake-secret"], "test-wake");
    return Response.json({ status: "pending", instance_id: "test-instance" });
  });
  assert.deepEqual(await (await wake()).json(), { status: "pending" });
});

test("upload proxy uses the platform visitor address and preserves partial success", async t => {
  useEnv(t, "API_KEY", "test-key");
  useEnv(t, "VERCEL", "1");
  const form = new FormData();
  form.append("file", new Blob(["Amount\n5"]), "sales.csv");
  form.append("email", "buyer@example.com");
  const req = new Request("https://example.test", { method: "POST", body: form,
    headers: { "x-sales-client-ip": "192.0.2.7", "x-vercel-forwarded-for": "192.0.2.4" } });
  t.mock.method(globalThis, "fetch", async (_url, options) => {
    assert.equal(options.headers["X-Sales-Client-IP"], "192.0.2.4");
    assert.equal(options.headers["X-API-Key"], "test-key");
    assert.equal((await options.body.get("file").text()).trim(), "Amount\n5");
    return Response.json({ email_sent: false, message: "Test sender restricted" });
  });
  const res = await upload(req);
  assert.equal(res.status, 200);
  assert.equal((await res.json()).message, "Test sender restricted");
});

test("upload proxy rejects a streamed request above its byte limit", async t => {
  useEnv(t, "API_KEY", "test");
  const boundary = "fixture";
  const req = new Request("https://example.test", { method: "POST", duplex: "half",
    headers: { "content-type": "multipart/form-data; boundary=" + boundary },
    body: new ReadableStream({ start(controller) {
      controller.enqueue(new Uint8Array(10 * 1024 * 1024 + 65537));
      controller.close();
    } }) });
  assert.equal((await upload(req)).status, 413);
});

test("a successful HTTP response must confirm the report outcome", async () => {
  await assert.rejects(readUploadResponse(Response.json({ message: "ok" })), /incomplete report/);
  const result = { email_sent: false, email_error: "Test sender restricted", analytics: {} };
  assert.deepEqual(await readUploadResponse(Response.json(result)), result);
});
