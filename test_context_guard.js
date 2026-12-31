#!/usr/bin/env node
// 离线单元测试：上下文估算、200k 软警报、2 倍自动裁剪、工具调用成对保留、413 保护
// 运行：node test_context_guard.js
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");

const hookPath = path.join(__dirname, "freecode_proxy.js");
const src = fs.readFileSync(hookPath, "utf8");
const realRequire = require;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "fcproxy-context-test-"));
const proxyDir = path.join(tmp, "__PROXY_DIR__");
fs.mkdirSync(path.join(proxyDir, "logs"), { recursive: true });
let fetchCalls = 0;
const electronStub = { safeStorage: {}, app: { whenReady: () => new Promise(() => {}) } };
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

// 1. 估算函数：ASCII 约 4 字符/token，中文约 1 字符/token，并带保守余量
assert.ok(api.estimateTokensFromString("a".repeat(400)) >= 110 && api.estimateTokensFromString("a".repeat(400)) <= 111);
assert.ok(api.estimateTokensFromString("汉".repeat(100)) >= 110 && api.estimateTokensFromString("汉".repeat(100)) <= 111);
assert.strictEqual(api.estimateTokensFromString(""), 0);

// 2. 低于 compaction 阈值、但高于 soft 阈值：只警告、不裁剪、不发起任何请求
Object.assign(api.CONTEXT, { softTokens: 50, compactTokens: 300, targetTokens: 120, warnIntervalMs: 0 });
Object.assign(api.contextGuardState, { lastWarnAt: 0, softWarnings: 0, compactCount: 0, lastDroppedUnits: 0 });
const softBody = { model: "freecode-free", messages: [{ role: "user", content: "A".repeat(260) }] };
const softEst = api.estimateChatTokens(softBody);
assert.ok(softEst >= 50 && softEst < 300, "测试请求应落在软警告区间: " + softEst);
const softOut = api.compactContextIfNeeded(softBody);
assert.strictEqual(softOut, softBody, "未达到压缩阈值时不得改动请求");
assert.strictEqual(api.contextGuardState.softWarnings, 1);
assert.strictEqual(fetchCalls, 0);

// 3. 达到 compaction 阈值：本地裁剪旧对话至目标区间，保留系统提示、最新消息、工具调用对
Object.assign(api.CONTEXT, { softTokens: 100, compactTokens: 300, targetTokens: 260, warnIntervalMs: 0 });
const originalMessages = [
  { role: "system", content: "KEEP_SYSTEM_RULE" },
  { role: "user", content: "OLD_USER ".repeat(90) },
  { role: "assistant", content: "OLD_ASSISTANT ".repeat(90) },
  { role: "user", content: "KEEP_RECENT_QUESTION" },
  { role: "assistant", content: "", tool_calls: [{ id: "call_1", type: "function", function: { name: "read_file", arguments: "{\"path\":\"a.py\"}" } }] },
  { role: "tool", tool_call_id: "call_1", content: "KEEP_TOOL_RESULT ".repeat(8) },
  { role: "user", content: "KEEP_LATEST_TASK" }
];
const largeBody = { model: "freecode-free", stream: false, messages: originalMessages, tools: [{ type: "function", function: { name: "read_file", parameters: { type: "object", properties: {} } } }] };
const beforeEst = api.estimateChatTokens(largeBody);
assert.ok(beforeEst >= 300, "测试请求应达到压缩阈值: " + beforeEst);
const compacted = api.compactContextIfNeeded(largeBody);
const afterEst = api.estimateChatTokens(compacted);
assert.ok(afterEst < 300, "压缩后应低于触发阈值: " + afterEst);
assert.ok(afterEst <= 280, "压缩后应接近目标预算: " + afterEst);
assert.notStrictEqual(compacted, largeBody);
assert.strictEqual(originalMessages.length, 7, "不得原地修改调用方传入的 messages");
assert.ok(compacted.messages.length < originalMessages.length, "应删除旧组并加入说明");
const serialized = JSON.stringify(compacted.messages);
assert.ok(serialized.includes("KEEP_SYSTEM_RULE"), "必须保留系统提示");
assert.ok(serialized.includes("KEEP_LATEST_TASK"), "必须保留最新任务");
assert.ok(!serialized.includes("OLD_USER"), "最旧用户消息应被裁掉");
assert.ok(!serialized.includes("OLD_ASSISTANT"), "最旧助手消息应被裁掉");
assert.ok(serialized.includes("FreeCode Proxy context guard"), "裁剪后应插入说明");
const toolIdx = compacted.messages.findIndex((m) => m.role === "assistant" && Array.isArray(m.tool_calls) && m.tool_calls.length);
assert.ok(toolIdx >= 0, "应保留工具调用");
assert.strictEqual(compacted.messages[toolIdx + 1].role, "tool", "工具结果必须紧跟其 assistant tool_calls");
assert.strictEqual(compacted.messages[toolIdx + 1].tool_call_id, "call_1");
assert.strictEqual(api.contextGuardState.compactCount, 1);
assert.ok(api.contextGuardState.lastDroppedUnits >= 1);
assert.strictEqual(fetchCalls, 0, "自动压缩不得调用模型或网络，不能产生额外上游请求");
const logText = fs.readFileSync(path.join(proxyDir, "logs", "proxy.log"), "utf8");
assert.ok(logText.includes("context guard compacted: estBefore~"), "应记录压缩日志");
assert.ok(!logText.includes("OLD_USER"), "日志不得包含用户对话内容");

// 4. 单条最新消息本身过大、无法安全裁剪：返回 413 context_too_large，不发往上游
Object.assign(api.CONTEXT, { softTokens: 30, compactTokens: 60, targetTokens: 20, warnIntervalMs: 0 });
assert.throws(
  () => api.compactContextIfNeeded({ model: "freecode-free", messages: [{ role: "system", content: "S" }, { role: "user", content: "X".repeat(800) }] }),
  (e) => e && e.code === "context_too_large" && e.statusCode === 413
);
assert.strictEqual(fetchCalls, 0);

process.chdir(__dirname);
fs.rmSync(tmp, { recursive: true, force: true });
console.log("PASS: 上下文估算、200k 软警报、自动裁剪、系统/最新消息保留、tool_call/tool_result 成对保留、超大当前消息 413、无额外网络请求 全部通过");
