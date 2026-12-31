#!/usr/bin/env node
// 离线单元测试：凭证只读防护 + 推理限流/并发/冷却闸门（不启动代理、不访问网络）
// 运行：node test_guard_adapter.js
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");

const hookPath = path.join(__dirname, "freecode_proxy.js");
const src = fs.readFileSync(hookPath, "utf8");
const realRequire = require;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "fcproxy-guard-test-"));
const proxyDir = path.join(tmp, "__PROXY_DIR__");
fs.mkdirSync(path.join(proxyDir, "logs"), { recursive: true });
fs.writeFileSync(path.join(proxyDir, "config.json"), JSON.stringify({ port: 5218, api_key: "fc-test-only-key", token_wait_ms: 120 }), "utf8");
const credDir = path.join(tmp, ".freecode", "native", "desktop");
fs.mkdirSync(credDir, { recursive: true });
fs.writeFileSync(path.join(credDir, "session.json"), JSON.stringify({ protection: "electron-safe-storage", protectedSessionToken: Buffer.from("encrypted-placeholder").toString("base64") }), "utf8");
const fakeJwk = { kty: "EC", crv: "P-256", x: "dummy-x", y: "dummy-y", d: "dummy-d" };
let fetchCalls = 0;
const electronStub = {
  safeStorage: {
    decryptString: () => "fcv3:" + JSON.stringify({ refreshToken: "must-never-be-used-by-proxy", dpopPrivateJwk: fakeJwk }),
    encryptString: () => { throw new Error("proxy must not write credentials"); }
  },
  app: { whenReady: () => new Promise(() => {}) }
};
const fakeRequire = (id) => {
  if (id === "electron") return electronStub;
  if (id === "os") return { homedir: () => tmp };
  return realRequire(id);
};
const context = {
  console, Buffer, process, URL, TextDecoder, TextEncoder, setTimeout, clearTimeout, setImmediate,
  fetch: () => { fetchCalls++; return Promise.reject(new Error("network forbidden in unit test")); },
  require: fakeRequire, __FREECODE_PROXY_TEST__: true
};
vm.createContext(context);
process.chdir(tmp);
vm.runInContext(src, context, { filename: hookPath });
const api = context.__freecodeProxyInternals;
assert.ok(api, "测试钩子未导出");
process.chdir(__dirname);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  // 1. 只读借用 App 的 access token；同 token 不续期；失效后等待并给出明确错误，不调用任何刷新接口
  const fakeToken = "opaque-access-token-for-test-" + "x".repeat(20);
  api.captureHeaders({ Authorization: "DPoP " + fakeToken });
  assert.strictEqual(api.tokenState.appAccessToken, fakeToken);
  assert.strictEqual(api.tokenState.refreshToken, null);
  const firstCaptureAt = api.tokenState.capturedAtMs;
  assert.strictEqual(await api.getAccessToken(), fakeToken);
  assert.strictEqual(api.tokenState.cred.refreshToken, undefined, "tokenState 不应保留 refresh token");
  assert.strictEqual(JSON.stringify(api.tokenState.cred.dpopPrivateJwk), JSON.stringify(fakeJwk));
  assert.strictEqual(fetchCalls, 0, "取 token 不得发起网络请求");
  await sleep(5);
  api.captureHeaders({ Authorization: "DPoP " + fakeToken });
  assert.strictEqual(api.tokenState.capturedAtMs, firstCaptureAt, "重复观察到同一 token 不应重置有效期");
  assert.strictEqual(api.tokenState.tokenCaptures, 1);
  api.invalidateAccessToken();
  assert.strictEqual(api.tokenState.accessToken, null);
  api.captureHeaders({ Authorization: "DPoP " + fakeToken });
  assert.strictEqual(api.tokenState.appAccessToken, null, "被 401 拒绝的旧 token 不得被自己的重发再次捕获");
  const t0 = Date.now();
  await assert.rejects(() => api.getAccessToken(), (e) => e.code === "token_unavailable" && e.statusCode === 503);
  assert.ok(Date.now() - t0 >= 80, "无 token 时应短暂等待 App，而不是抢先刷新");
  assert.strictEqual(fetchCalls, 0);
  // JWT 带 exp 时按其 exp-60s 过期
  const exp = Math.floor(Date.now() / 1000) + 200;
  const jwt = "e30." + Buffer.from(JSON.stringify({ exp })).toString("base64url") + ".sig";
  assert.ok(api.acceptAppAccessToken(jwt));
  assert.ok(Math.abs(api.tokenState.expiresAtMs - (exp * 1000 - 60000)) < 2);
  api.invalidateAccessToken();

  // 2. 并发闸门 + 最小间隔：任务严格串行，且相邻启动间隔不小于配置值
  Object.assign(api.GUARD, { maxConcurrent: 1, minIntervalMs: 20, maxRpm: 100, rateWindowMs: 60000, maxQueue: 10, retryAfterBufferMs: 10 });
  Object.assign(api.guardState, { active: 0, queue: [], starts: [], nextDispatchAt: 0, cooldownUntil: 0 });
  let activeNow = 0, maxActive = 0;
  const starts = [];
  const results = await Promise.all([0, 1, 2, 3].map((i) => api.runGuardedInference(async () => {
    activeNow++; maxActive = Math.max(maxActive, activeNow);
    starts.push(Date.now());
    await sleep(5);
    activeNow--;
    return i;
  })));
  assert.deepStrictEqual(results, [0, 1, 2, 3]);
  assert.strictEqual(maxActive, 1, "maxConcurrent=1 时必须串行");
  for (let i = 1; i < starts.length; i++) assert.ok(starts[i] - starts[i - 1] >= 18, "相邻请求间距不足: " + (starts[i] - starts[i - 1]));
  assert.strictEqual(api.guardState.active, 0);

  // 3. 本地每分钟窗口：超过 maxRpm 后，新请求等到窗口释放
  Object.assign(api.GUARD, { maxConcurrent: 2, minIntervalMs: 0, maxRpm: 2, rateWindowMs: 150, maxQueue: 10 });
  Object.assign(api.guardState, { active: 0, queue: [], starts: [], nextDispatchAt: 0, cooldownUntil: 0 });
  const rpmStarts = [];
  await Promise.all([0, 1, 2].map((i) => api.runGuardedInference(async () => { rpmStarts.push(Date.now()); await sleep(5); return i; })));
  rpmStarts.sort((a, b) => a - b);
  assert.ok(rpmStarts[2] - rpmStarts[0] >= 130, "第三个请求应等待本地窗口释放");
  assert.ok(api.guardState.throttled >= 1);

  // 4. 全局冷却：遇到上游 429 后，后续请求一律推迟到冷却结束
  Object.assign(api.GUARD, { maxConcurrent: 1, minIntervalMs: 0, maxRpm: 0, rateWindowMs: 60000, maxQueue: 10, retryAfterBufferMs: 25 });
  Object.assign(api.guardState, { active: 0, queue: [], starts: [], nextDispatchAt: 0, cooldownUntil: Date.now() + 90 });
  const coolStart = Date.now();
  await api.runGuardedInference(async () => true);
  assert.ok(Date.now() - coolStart >= 80, "冷却期间不得派发推理请求");
  const beforeCooldown = api.guardState.cooldownUntil;
  api.noteRateLimitCooldown(1, "unit_test");
  assert.ok(api.guardState.cooldownUntil >= Date.now() + 1000 + 20);
  assert.ok(api.guardState.cooldownUntil > beforeCooldown);

  // 5. 队列已满：快速拒绝（429），不无限堆积
  Object.assign(api.GUARD, { maxConcurrent: 1, minIntervalMs: 0, maxRpm: 0, maxQueue: 1, retryAfterBufferMs: 0 });
  Object.assign(api.guardState, { active: 0, queue: [], starts: [], nextDispatchAt: 0, cooldownUntil: 0 });
  let release;
  const gate = new Promise((r) => { release = r; });
  const running = api.runGuardedInference(async () => { await gate; return "running"; });
  await sleep(10);
  const queued = api.runGuardedInference(async () => "queued");
  await assert.rejects(() => api.runGuardedInference(async () => "overflow"), (e) => e.code === "proxy_queue_full" && e.statusCode === 429);
  release();
  assert.strictEqual(await running, "running");
  assert.strictEqual(await queued, "queued");
  assert.strictEqual(api.guardState.active, 0);

  fs.rmSync(tmp, { recursive: true, force: true });
  console.log("PASS: 只读 token 借用/不自动刷新、并发串行、最小间隔、RPM 窗口、429 全局冷却、队列上限 全部通过");
})().catch((e) => { console.error(e); process.exit(1); });
