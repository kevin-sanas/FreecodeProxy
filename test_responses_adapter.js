#!/usr/bin/env node
// 离线单元测试：加载 freecode_proxy.js 中的 Responses 适配层（不启动代理、不访问网络）
// 运行：node test_responses_adapter.js
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");

const hookPath = path.join(__dirname, "freecode_proxy.js");
const src = fs.readFileSync(hookPath, "utf8");
const realRequire = require;
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "fcproxy-responses-test-"));
const electronStub = { safeStorage: {}, app: { whenReady: () => new Promise(() => {}) } };
const fakeRequire = (id) => {
  if (id === "electron") return electronStub;
  return realRequire(id);
};
const context = {
  console, Buffer, process, URL, TextDecoder, TextEncoder, setTimeout, clearTimeout, setImmediate,
  require: fakeRequire, __FREECODE_PROXY_TEST__: true
};
vm.createContext(context);
process.chdir(tmp); // 让 "__PROXY_DIR__" 占位符的日志目录落在临时目录
vm.runInContext(src, context, { filename: hookPath });
const api = context.__freecodeProxyInternals;
assert.ok(api, "测试钩子未导出");
process.chdir(__dirname);

// 1. 请求转换
const reqBody = {
  model: "freecode-free",
  instructions: "你是代码助手",
  max_output_tokens: 2048,
  temperature: 0.2,
  stream: true,
  tool_choice: "auto",
  input: [
    { type: "message", role: "user", content: [{ type: "input_text", text: "修复 bug" }] },
    { type: "message", role: "assistant", content: [{ type: "output_text", text: "先看文件" }] },
    { type: "function_call", call_id: "call_1", name: "read_file", arguments: "{\"path\":\"a.py\"}" },
    { type: "function_call_output", call_id: "call_1", output: "print(1)" },
    { type: "custom_tool_call", call_id: "call_2", name: "apply_patch", input: "*** Begin Patch\n*** End Patch" },
    { type: "custom_tool_call_output", call_id: "call_2", output: "ok" }
  ],
  tools: [
    { type: "function", name: "read_file", description: "读文件", parameters: { type: "object", properties: { path: { type: "string" } } } },
    { type: "custom", name: "apply_patch", description: "打补丁", format: { type: "grammar" } }
  ]
};
const prepared = api.responsesToChat(reqBody);
assert.strictEqual(prepared.chat.model, "freecode-free");
assert.strictEqual(prepared.chat.max_tokens, 2048);
assert.strictEqual(prepared.chat.temperature, 0.2);
assert.strictEqual(prepared.chat.stream, true);
assert.deepStrictEqual(Array.from(prepared.chat.messages.map((m) => m.role)), ["system", "user", "assistant", "tool", "assistant", "tool"]);
assert.strictEqual(prepared.chat.messages[2].tool_calls[0].function.name, "read_file");
assert.strictEqual(prepared.chat.messages[2].tool_calls[0].function.arguments, "{\"path\":\"a.py\"}");
assert.strictEqual(prepared.chat.messages[3].tool_call_id, "call_1");
assert.strictEqual(prepared.chat.messages[3].content, "print(1)");
assert.strictEqual(prepared.chat.messages[4].tool_calls[0].function.name, "apply_patch");
assert.deepStrictEqual(JSON.parse(prepared.chat.messages[4].tool_calls[0].function.arguments), { input: "*** Begin Patch\n*** End Patch" });
assert.strictEqual(prepared.chat.messages[5].tool_call_id, "call_2");
assert.strictEqual(prepared.chat.tools.length, 2);
assert.strictEqual(prepared.chat.tools[0].type, "function");
assert.strictEqual(prepared.chat.tools[0].function.name, "read_file");
assert.strictEqual(prepared.chat.tools[1].function.name, "apply_patch");
assert.ok(prepared.customTools.has("apply_patch"));
assert.strictEqual(prepared.chat.tool_choice, "auto");

// 2. 非流式响应转换（文本 + custom_tool_call）
const chatResult = {
  id: "chatcmpl-1", object: "chat.completion", model: "freecode-free",
  choices: [{
    index: 0, finish_reason: "tool_calls",
    message: {
      role: "assistant", content: "开始修改",
      tool_calls: [{ id: "call_x", type: "function", function: { name: "apply_patch", arguments: JSON.stringify({ input: "PATCH_TEXT" }) } }]
    }
  }],
  usage: { prompt_tokens: 12, completion_tokens: 8, total_tokens: 20 }
};
const resp = api.chatCompletionToResponse(chatResult, "freecode-free", prepared.customTools);
assert.strictEqual(resp.object, "response");
assert.strictEqual(resp.status, "completed");
assert.strictEqual(resp.model, "freecode-free");
assert.strictEqual(resp.output.length, 2);
assert.strictEqual(resp.output[0].type, "message");
assert.strictEqual(resp.output[0].content[0].text, "开始修改");
assert.strictEqual(resp.output[1].type, "custom_tool_call");
assert.strictEqual(resp.output[1].name, "apply_patch");
assert.strictEqual(resp.output[1].input, "PATCH_TEXT");
assert.strictEqual(resp.output[1].call_id, "call_x");
assert.strictEqual(resp.usage.input_tokens, 12);
assert.strictEqual(resp.usage.output_tokens, 8);
assert.strictEqual(resp.usage.total_tokens, 20);

// 3. 流式：Chat Completions SSE → Responses SSE
function makeFakeRes() {
  const r = {
    chunks: [], headers: null, writableEnded: false, destroyed: false,
    writeHead(status, headers) { r.statusCode = status; r.headers = headers; r.headersSent = true; },
    write(s) { r.chunks.push(String(s)); return true; },
    end(s) { if (s) r.chunks.push(String(s)); r.writableEnded = true; }
  };
  return r;
}
function parseEvents(raw) {
  const events = [];
  for (const block of raw.split("\n\n")) {
    const m = /^event: (.+)\ndata: (.+)$/s.exec(block.trim());
    if (m) events.push({ name: m[1], data: JSON.parse(m[2]) });
  }
  return events;
}
const streamRes = makeFakeRes();
const tr = api.createResponsesStream(streamRes, "freecode-free", new Set());
tr.start();
const feedChat = (obj) => tr.feed("data: " + JSON.stringify(obj) + "\n\n");
feedChat({ id: "c1", object: "chat.completion.chunk", model: "freecode-free", choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] });
feedChat({ id: "c1", object: "chat.completion.chunk", model: "freecode-free", choices: [{ index: 0, delta: { content: "你好" }, finish_reason: null }] });
feedChat({ id: "c1", object: "chat.completion.chunk", model: "freecode-free", choices: [{ index: 0, delta: { content: "！" }, finish_reason: null }] });
feedChat({ id: "c1", object: "chat.completion.chunk", model: "freecode-free", choices: [{ index: 0, delta: { tool_calls: [{ index: 0, id: "call_s", type: "function", function: { name: "read_file", arguments: "" } }] }, finish_reason: null }] });
feedChat({ id: "c1", object: "chat.completion.chunk", model: "freecode-free", choices: [{ index: 0, delta: { tool_calls: [{ index: 0, function: { arguments: "{\"path\":" } }] }, finish_reason: null }] });
feedChat({ id: "c1", object: "chat.completion.chunk", model: "freecode-free", choices: [{ index: 0, delta: { tool_calls: [{ index: 0, function: { arguments: "\"a.py\"}" } }] }, finish_reason: null }] });
feedChat({ id: "c1", object: "chat.completion.chunk", model: "freecode-free", choices: [{ index: 0, delta: {}, finish_reason: "tool_calls" }], usage: { prompt_tokens: 20, completion_tokens: 5, total_tokens: 25 } });
tr.feed("data: [DONE]\n\n");
assert.strictEqual(streamRes.statusCode, 200);
assert.strictEqual(streamRes.writableEnded, true);
const events = parseEvents(streamRes.chunks.join(""));
const names = events.map((e) => e.name);
assert.strictEqual(names[0], "response.created");
assert.strictEqual(names[1], "response.in_progress");
assert.ok(names.includes("response.output_text.delta"));
assert.ok(names.includes("response.content_part.done"));
assert.ok(names.includes("response.output_item.done"));
assert.ok(names.includes("response.function_call_arguments.delta"));
assert.ok(names.includes("response.function_call_arguments.done"));
assert.strictEqual(names[names.length - 1], "response.completed");
const textDeltas = events.filter((e) => e.name === "response.output_text.delta").map((e) => e.data.delta);
assert.deepStrictEqual(textDeltas, ["你好", "！"]);
const argDeltas = events.filter((e) => e.name === "response.function_call_arguments.delta").map((e) => e.data.delta);
assert.deepStrictEqual(argDeltas, ["{\"path\":", "\"a.py\"}"]);
const completed = events[events.length - 1].data.response;
assert.strictEqual(completed.status, "completed");
assert.strictEqual(completed.output.length, 2);
assert.strictEqual(completed.output[0].type, "message");
assert.strictEqual(completed.output[0].content[0].text, "你好！");
assert.strictEqual(completed.output[1].type, "function_call");
assert.strictEqual(completed.output[1].call_id, "call_s");
assert.strictEqual(completed.output[1].name, "read_file");
assert.strictEqual(completed.output[1].arguments, "{\"path\":\"a.py\"}");
assert.strictEqual(completed.usage.input_tokens, 20);
assert.strictEqual(completed.usage.output_tokens, 5);
const seqs = events.map((e) => e.data.sequence_number);
assert.deepStrictEqual(seqs, seqs.map((_, i) => i));

// 4. 流式：custom_tool_call 回程还原 + 错误事件
const customRes = makeFakeRes();
const tr2 = api.createResponsesStream(customRes, "freecode-free", new Set(["apply_patch"]));
tr2.start();
tr2.feed("data: " + JSON.stringify({ choices: [{ index: 0, delta: { tool_calls: [{ index: 0, id: "call_c", type: "function", function: { name: "apply_patch", arguments: JSON.stringify({ input: "RAW_INPUT" }) } }] }, finish_reason: "tool_calls" }] }) + "\n\n");
tr2.feed("data: [DONE]\n\n");
const cEvents = parseEvents(customRes.chunks.join(""));
const cAdded = cEvents.find((e) => e.name === "response.output_item.added").data.item;
assert.strictEqual(cAdded.type, "custom_tool_call");
assert.ok(cEvents.some((e) => e.name === "response.custom_tool_call_input.delta" && e.data.delta === "RAW_INPUT"));
const cCompleted = cEvents[cEvents.length - 1].data.response;
assert.strictEqual(cCompleted.output[0].type, "custom_tool_call");
assert.strictEqual(cCompleted.output[0].input, "RAW_INPUT");

const errRes = makeFakeRes();
const tr3 = api.createResponsesStream(errRes, "freecode-free", new Set());
tr3.start();
tr3.feed("data: " + JSON.stringify({ error: { message: "upstream busy", type: "rate_limit_error", code: 429 } }) + "\n\n");
const eEvents = parseEvents(errRes.chunks.join(""));
assert.strictEqual(eEvents[eEvents.length - 1].name, "response.failed");
assert.strictEqual(eEvents[eEvents.length - 1].data.response.error.message, "upstream busy");

fs.rmSync(tmp, { recursive: true, force: true });
console.log("PASS: Responses 请求转换、非流式转换、流式文本/工具调用/custom 工具、错误事件 全部通过");
