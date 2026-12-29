// ============================================================================
// freecode 反代 hook v4 —— 注入 freecode 桌面主进程
// 功能：
//   1. 读取 app 凭据（safeStorage 解密 session.json），维护 DPoP access token
//   2. 在 127.0.0.1:5218 提供 OpenAI 兼容 API（/v1/models, /v1/chat/completions）
//   3. 转发到 api.freecode.sh（Anthropic messages 格式），流式 SSE 双向转换
//   4. 使用主进程自身的 fetch（继承 Electron TLS 指纹，绕过 desktop_client_required）
// ============================================================================
try {
  (function () {
    const __fs = require("fs");
    const __path = require("path");
    const __http = require("http");
    const __crypto = require("crypto");
    const __homedir = require("os").homedir();

    // 安装器会把 __PROXY_DIR__ 替换成项目所在目录的绝对路径
    const PROXY_DIR = "__PROXY_DIR__";
    try { __fs.mkdirSync(__path.join(PROXY_DIR, "logs"), { recursive: true }); } catch (eMk) {}
    const LOG_FILE = __path.join(PROXY_DIR, "logs", "proxy.log");
    const TEMPLATE_FILE = __path.join(PROXY_DIR, "headers-template.json");
    const CRED_FILE = __path.join(__homedir, ".freecode", "native", "desktop", "session.json");
    const RUNTIME_FILE = __path.join(PROXY_DIR, "logs", "runtime.json");
    let USER_CONFIG = {};
    try { USER_CONFIG = JSON.parse(__fs.readFileSync(__path.join(PROXY_DIR, "config.json"), "utf8")) || {}; } catch (eCfg) {}
    const LOCAL_PORT = Number(USER_CONFIG.port) || 5218;
    const API_ORIGIN = "https://api.freecode.sh";
    const AUTH_ORIGIN = "https://auth.freecode.sh";
    const LOCAL_KEY = (typeof USER_CONFIG.api_key === "string" && USER_CONFIG.api_key.length >= 8) ? USER_CONFIG.api_key : "fcproxy-local-key-2026";
    const FC_VERSION = USER_CONFIG.freecode_version || "0.1.0-rc.2044";
    const ENGINE_VERSION = USER_CONFIG.engine_version || "2.5.1";

    const HOOK_VERSION = "1.1.0";
    function log(msg) {
      try { __fs.appendFileSync(LOG_FILE, new Date().toISOString() + " " + msg + "\n"); } catch (e) {}
    }
    log("proxy module loaded v" + HOOK_VERSION);

    // ---------------- Electron safeStorage 解密凭据 ----------------
    let electron;
    try { electron = require("electron"); } catch (e) { log("no electron module: " + e.message); return; }

    function readCredential() {
      try {
        const raw = JSON.parse(__fs.readFileSync(CRED_FILE, "utf8"));
        if (raw.protection !== "electron-safe-storage") throw new Error("unknown protection: " + raw.protection);
        const enc = Buffer.from(raw.protectedSessionToken, "base64");
        const plain = electron.safeStorage.decryptString(enc);
        // plain = "fcv3:{...json...}"
        if (!plain.startsWith("fcv3:")) throw new Error("bad plaintext prefix");
        const cred = JSON.parse(plain.slice(5));
        return cred; // { refreshToken, dpopPrivateJwk }
      } catch (e) {
        log("readCredential failed: " + (e.stack || e));
        return null;
      }
    }

    function writeCredential(cred) {
      try {
        const payload = "fcv3:" + JSON.stringify({ refreshToken: cred.refreshToken, dpopPrivateJwk: cred.dpopPrivateJwk });
        const enc = electron.safeStorage.encryptString(payload);
        const raw = JSON.parse(__fs.readFileSync(CRED_FILE, "utf8"));
        raw.protectedSessionToken = enc.toString("base64");
        __fs.writeFileSync(CRED_FILE, JSON.stringify(raw));
        return true;
      } catch (e) {
        log("writeCredential failed: " + (e.stack || e));
        return false;
      }
    }

    // ---------------- DPoP ----------------
    function b64url(buf) { return Buffer.from(buf).toString("base64url"); }

    function dpopProof(jwk, htm, htu, accessToken) {
      const pub = { kty: jwk.kty, crv: jwk.crv, x: jwk.x, y: jwk.y };
      const header = b64url(JSON.stringify({ typ: "dpop+jwt", alg: "ES256", jwk: pub }));
      const payload = b64url(JSON.stringify({
        htm: htm.toUpperCase(),
        htu: new URL(htu).origin + new URL(htu).pathname,
        iat: Math.floor(Date.now() / 1000),
        jti: __crypto.randomUUID(),
        ...(accessToken ? { ath: b64url(__crypto.createHash("sha256").update(accessToken).digest()) } : {})
      }));
      const si = header + "." + payload;
      const keyObj = __crypto.createPrivateKey({ key: { kty: "EC", crv: "P-256", x: jwk.x, y: jwk.y, d: jwk.d }, format: "jwk" });
      const sig = __crypto.sign("sha256", Buffer.from(si), { key: keyObj, dsaEncoding: "ieee-p1363" });
      return si + "." + b64url(sig);
    }

    // ---------------- Token 管理 ----------------
    const tokenState = { cred: null, accessToken: null, expiresAtMs: 0, refreshing: null };

    async function refreshToken(force) {
      if (tokenState.refreshing) return tokenState.refreshing;
      tokenState.refreshing = (async () => {
        try {
          // 每次刷新前重读文件（app 可能已轮换）
          const fresh = readCredential();
          if (!fresh) throw new Error("no credential");
          const jwk = fresh.dpopPrivateJwk;
          const url = AUTH_ORIGIN + "/api/auth/oauth2/token";
          const body = new URLSearchParams({
            grant_type: "refresh_token",
            refresh_token: fresh.refreshToken,
            client_id: "freecode-cli"
          }).toString();
          const res = await fetch(url, {
            method: "POST",
            headers: {
              "accept": "application/json",
              "content-type": "application/x-www-form-urlencoded",
              "dpop": dpopProof(jwk, "POST", url),
              "user-agent": `FreeCode/${FC_VERSION}`,
              "x-freecode-version": FC_VERSION,
              "x-freecode-platform": "win32",
              "x-freecode-device-label": "Freecode desktop"
            },
            body
          });
          const data = await res.json().catch(() => null);
          if (!res.ok || !data || !data.access_token) {
            log("refresh failed: " + res.status + " " + JSON.stringify(data).slice(0, 200));
            throw new Error("refresh failed " + res.status);
          }
          tokenState.cred = {
            refreshToken: data.refresh_token || fresh.refreshToken,
            dpopPrivateJwk: jwk
          };
          tokenState.accessToken = data.access_token;
          tokenState.expiresAtMs = Date.now() + (Number(data.expires_in) || 3600) * 1000 - 120000;
          if (data.refresh_token && data.refresh_token !== fresh.refreshToken) {
            writeCredential(tokenState.cred);
          }
          log("token refreshed, expires_in=" + data.expires_in);
          return tokenState.accessToken;
        } finally {
          tokenState.refreshing = null;
        }
      })();
      return tokenState.refreshing;
    }

    async function getAccessToken() {
      if (!tokenState.cred) {
        tokenState.cred = readCredential();
        if (!tokenState.cred) throw new Error("credential unavailable");
      }
      if (!tokenState.accessToken || Date.now() >= tokenState.expiresAtMs) {
        await refreshToken();
      }
      return tokenState.accessToken;
    }

    function __sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
    async function ensureHeaders() {
      for (let i = 0; i < 80; i++) {
        if (HEADERS_TEMPLATE && HEADERS_TEMPLATE["x-freecode-machine-identity"] && HEADERS_TEMPLATE["x-freecode-installation"]) return;
        await __sleep(100);
      }
    }

    // ---------------- 桌面请求头模板（文件 + 运行时自动捕获） ----------------
    let HEADERS_TEMPLATE = {};
    try {
      const tpl = JSON.parse(__fs.readFileSync(TEMPLATE_FILE, "utf8"));
      if (tpl && typeof tpl === "object") HEADERS_TEMPLATE = tpl;
    } catch (e) {}
    function saveHeadersTemplate() {
      try { __fs.writeFileSync(TEMPLATE_FILE, JSON.stringify(HEADERS_TEMPLATE, null, 2)); } catch (e) {}
    }
    function captureHeaders(headerPairs) {
      try {
        const flat = {};
        if (Array.isArray(headerPairs)) {
          for (let i = 0; i + 1 < headerPairs.length; i += 2) flat[String(headerPairs[i]).toLowerCase()] = headerPairs[i + 1];
        } else if (headerPairs && typeof headerPairs === "object") {
          for (const k of Object.keys(headerPairs)) flat[k.toLowerCase()] = headerPairs[k];
        }
        let changed = false;
        for (const k of ["x-freecode-machine-identity", "x-freecode-installation"]) {
          if (flat[k] && HEADERS_TEMPLATE[k] !== flat[k]) { HEADERS_TEMPLATE[k] = flat[k]; changed = true; }
        }
        if (changed) { saveHeadersTemplate(); log("captured machine headers from app traffic"); }
      } catch (e) {}
    }
    // 监听主进程 undici 出站请求，自动学习 x-freecode-machine-identity / x-freecode-installation
    try {
      if (!globalThis.__freecodeProxyDiagSub) {
        globalThis.__freecodeProxyDiagSub = true;
        const __dc = require("node:diagnostics_channel");
        const __ch = __dc.channel("undici:request:create");
        if (__ch) {
          __ch.subscribe(function (msg) {
            try {
              const req = msg && msg.request;
              const u = (req && (req.origin + req.path)) || "";
              if (u.indexOf("freecode.sh") >= 0) captureHeaders(req.headers);
            } catch (e) {}
          });
        }
      }
    } catch (e) {}

    // ---------------- OpenAI → Anthropic 转换 ----------------
    function contentToBlocks(content) {
      if (typeof content === "string") return content ? [{ type: "text", text: content }] : [];
      if (Array.isArray(content)) {
        const out = [];
        for (const c of content) {
          if (!c) continue;
          if (c.type === "text" || c.type === "input_text") {
            const t = typeof c.text === "string" ? c.text : (c.text == null ? "" : String(c.text));
            if (t.length) out.push({ type: "text", text: t });
          } else if (c.type === "image_url" && c.image_url) {
            const src = c.image_url.url || "";
            const mm = /^data:(image\/[a-z+]+);base64,(.+)$/.exec(src);
            if (mm) out.push({ type: "image", source: { type: "base64", media_type: mm[1], data: mm[2] } });
            else out.push({ type: "text", text: "[image url unsupported]" });
          } else if (c.type === "thinking" || c.type === "reasoning" || c.type === "redacted_thinking") {
            continue;
          } else out.push({ type: "text", text: JSON.stringify(c) });
        }
        return out;
      }
      return content == null ? [] : [{ type: "text", text: String(content) }];
    }

    function openaiToAnthropic(body, toolNameMap) {
      const systemTexts = [];
      const messages = [];
      const origToSafe = {};
      const usedNames = new Set();
      function sanitizeToolName(name) {
        let n = String(name || "").replace(/[^a-zA-Z0-9_-]/g, "_").slice(0, 60);
        if (!n) n = "tool";
        return n;
      }
      function uniqueSafe(orig) {
        if (origToSafe[orig]) return origToSafe[orig];
        const base = sanitizeToolName(orig);
        let safe = base, i = 2;
        while (usedNames.has(safe)) { safe = base.slice(0, 56) + "_" + (i++); }
        usedNames.add(safe);
        origToSafe[orig] = safe;
        if (toolNameMap) toolNameMap[safe] = orig;
        return safe;
      }
      function pushMsg(role, content) {
        if (!content || !content.length) return;
        const last = messages[messages.length - 1];
        if (last && last.role === role) last.content.push(...content);
        else messages.push({ role, content });
      }
      for (const m of body.messages || []) {
        if (m.role === "system" || m.role === "developer") {
          if (typeof m.content === "string") { if (m.content) systemTexts.push(m.content); }
          else if (Array.isArray(m.content)) for (const c of m.content) if (c && c.type === "text" && c.text) systemTexts.push(c.text);
          continue;
        }
        if (m.role === "tool") {
          const blocks = contentToBlocks(m.content);
          pushMsg("user", [{ type: "tool_result", tool_use_id: m.tool_call_id || m.id || "", content: blocks.length ? blocks : [{ type: "text", text: "(empty)" }] }]);
          continue;
        }
        if (m.role === "assistant") {
          const blocks = contentToBlocks(m.content);
          if (Array.isArray(m.tool_calls)) {
            for (const tc of m.tool_calls) {
              let input = {};
              try {
                const rawArgs = tc.function ? tc.function.arguments : "";
                input = rawArgs ? (typeof rawArgs === "string" ? JSON.parse(rawArgs) : rawArgs) : {};
              } catch (e) { input = { _raw: tc.function ? tc.function.arguments : "" }; }
              if (!input || typeof input !== "object" || Array.isArray(input)) input = { value: input };
              blocks.push({ type: "tool_use", id: tc.id || ("toolu_" + __crypto.randomUUID()), name: uniqueSafe(tc.function ? tc.function.name : ""), input });
            }
          }
          pushMsg("assistant", blocks);
          continue;
        }
        pushMsg("user", contentToBlocks(m.content));
      }
      let maxTok = Number(body.max_tokens) || Number(body.max_completion_tokens) || 32768;
      if (!isFinite(maxTok) || maxTok < 1) maxTok = 32768;
      if (maxTok > 32768) maxTok = 32768;
      const out = {
        model: "freecode/free",
        max_tokens: maxTok,
        stream: body.stream === true,
        messages
      };
      if (systemTexts.length) out.system = systemTexts.join("\n\n");
      // Anthropic: temperature 与 top_p 二选一，优先 temperature
      if (typeof body.temperature === "number") out.temperature = Math.max(0, Math.min(1, body.temperature));
      else if (typeof body.top_p === "number") out.top_p = body.top_p;
      if (body.stop) out.stop_sequences = Array.isArray(body.stop) ? body.stop : [body.stop];
      if (Array.isArray(body.tools) && body.tools.length) {
        const tools = [];
        for (const t of body.tools) {
          if (t && t.type === "function" && t.function && t.function.name) {
            const fn = t.function;
            let params = fn.parameters && typeof fn.parameters === "object" ? fn.parameters : { type: "object", properties: {} };
            try { if (params && params["$schema"]) { params = Object.assign({}, params); delete params["$schema"]; } } catch (e) {}
            tools.push({ name: uniqueSafe(fn.name), description: String(fn.description || "").slice(0, 20000), input_schema: params });
          }
        }
        if (tools.length) out.tools = tools;
      }
      if (body.tool_choice !== undefined && out.tools) {
        const tc = body.tool_choice;
        if (tc === "auto") out.tool_choice = { type: "auto" };
        else if (tc === "required") out.tool_choice = { type: "any" };
        else if (tc === "none") out.tool_choice = { type: "none" };
        else if (tc && tc.type === "function" && tc.function) out.tool_choice = { type: "tool", name: uniqueSafe(tc.function.name) };
      }
      return out;
    }

    function anthropicChunkToOpenaiChunk(event, data, model, id, state) {
      if (!state) state = { toolIndexByBlock: new Map(), nextToolIndex: 0 };
      // data 是解析后的 JSON
      if (event === "content_block_start" && data.content_block) {
        const cb = data.content_block;
        if (cb.type === "tool_use") {
          const oi = state.nextToolIndex++;
          state.toolIndexByBlock.set(data.index, oi);
          return { id, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: { tool_calls: [{ index: oi, id: cb.id || ("toolu_" + __crypto.randomUUID()), type: "function", function: { name: (state.nameMap && state.nameMap[cb.name]) || cb.name, arguments: "" } }] }, finish_reason: null }] };
        }
        return null;
      }
      if (event === "content_block_delta" && data.delta) {
        if (data.delta.type === "text_delta") {
          return { id, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: { content: data.delta.text }, finish_reason: null }] };
        }
        if (data.delta.type === "thinking_delta") {
          return { id, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: { reasoning_content: data.delta.thinking }, finish_reason: null }] };
        }
        if (data.delta.type === "input_json_delta") {
          const oi = state.toolIndexByBlock.has(data.index) ? state.toolIndexByBlock.get(data.index) : 0;
          return { id, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: { tool_calls: [{ index: oi, function: { arguments: data.delta.partial_json || "" } }] }, finish_reason: null }] };
        }
      }
      if (event === "message_delta" && data.delta) {
        const sr = data.delta.stop_reason;
        const fr = sr === "end_turn" ? "stop" : sr === "max_tokens" ? "length" : sr === "tool_use" ? "tool_calls" : sr;
        let usage;
        if (data.usage) {
          const inTok = state.inputTokens || 0;
          usage = { prompt_tokens: inTok, completion_tokens: data.usage.output_tokens || 0 };
          if (inTok) usage.total_tokens = inTok + (data.usage.output_tokens || 0);
        }
        return { id, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: {}, finish_reason: fr }], usage };
      }
      if (event === "error") {
        return { id, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: { content: "\n[error] " + JSON.stringify(data) }, finish_reason: "stop" }] };
      }
      return null;
    }

    // ---------------- 释放账号 slot ----------------
    async function releaseTurn(turn) {
      try {
        const at = await getAccessToken();
        await ensureHeaders();
        const jwk = tokenState.cred.dpopPrivateJwk;
        const url = API_ORIGIN + "/api/workspace/account-slots/turn";
        const body = JSON.stringify({ turn, action: "release" });
        const res = await fetch(url, {
          method: "POST",
          headers: {
            "accept": "application/json",
            "content-type": "application/json",
            "accept-encoding": "identity",
            "authorization": "DPoP " + at,
            "dpop": dpopProof(jwk, "POST", url, at),
            "user-agent": `FreeCode/${FC_VERSION}`,
            "x-freecode-version": FC_VERSION,
            "x-freecode-platform": "win32",
            "x-freecode-device-label": "Freecode desktop",
            "x-freecode-installation": HEADERS_TEMPLATE["x-freecode-installation"],
            "x-freecode-machine-identity": HEADERS_TEMPLATE["x-freecode-machine-identity"],
            "x-freecode-surface": "desktop"
          },
          body
        });
        await res.text().catch(() => {});
        log("release turn " + String(turn).slice(0, 8) + " -> " + res.status);
      } catch (e) {
        log("release turn error: " + (e.message || e));
      }
    }

    // ---------------- 推理转发 ----------------
    async function handleCompletions(req, res, bodyJson) {
      let accountTurn = null;
      try {
        const at = await getAccessToken();
        await ensureHeaders();
        const jwk = tokenState.cred.dpopPrivateJwk;
        const url = API_ORIGIN + "/api/workspace/inference/v1/messages";
        const conv = "ses_freecode_chat_" + __crypto.randomBytes(24).toString("hex");
        const toolNameMap = {};
        const anthropic = openaiToAnthropic(bodyJson, toolNameMap);
        const stream = anthropic.stream === true;
        // freecode 新版协议：桌面端推理请求需要 freecode_attempt（见官方 runtime.mjs 的 lo/uue 逻辑）
        let attemptId = __crypto.randomUUID();
        let attemptCreatedAt = Date.now();
        anthropic.freecode_attempt = { id: attemptId, protocol: 2, created_at_ms: attemptCreatedAt };
        const payload = JSON.stringify(anthropic);
        log("req model=" + bodyJson.model + " stream=" + stream + " msgs=" + ((bodyJson.messages || []).length) + " inTools=" + ((bodyJson.tools || []).length) + " outTools=" + ((anthropic.tools || []).length) + " max_tok=" + anthropic.max_tokens + " temp=" + anthropic.temperature + " top_p=" + anthropic.top_p + " choice=" + (anthropic.tool_choice ? JSON.stringify(anthropic.tool_choice) : "-") + " payloadBytes=" + Buffer.byteLength(payload));
        const saveLastRequest = (errText) => { try { __fs.writeFileSync(__path.join(PROXY_DIR, "logs", "last-request.json"), JSON.stringify({ ts: new Date().toISOString(), error: String(errText || "").slice(0, 4000), anthropic }, null, 1)); } catch (eS) {} };

        const nowMs = Date.now();
        accountTurn = __crypto.randomUUID();
        const headers = {
          "accept": "application/json",
          "content-type": "application/json",
          "accept-encoding": "identity",
          "authorization": "DPoP " + at,
          "dpop": dpopProof(jwk, "POST", url, at),
          "user-agent": `opencode/latest/${ENGINE_VERSION}/cli`,
          "x-freecode-version": FC_VERSION,
          "x-freecode-platform": "win32",
          "x-freecode-device-label": "Freecode desktop",
          "x-freecode-installation": HEADERS_TEMPLATE["x-freecode-installation"],
          "x-freecode-machine-identity": HEADERS_TEMPLATE["x-freecode-machine-identity"],
          "x-freecode-surface": "desktop",
          "x-freecode-conversation": conv,
          "x-freecode-conversation-created-at": String(nowMs),
          "x-freecode-desktop-funded-catalog": "1",
          "x-freecode-account-turn": accountTurn,
          "x-freecode-inference-progress": "1",
          "x-freecode-resumable": "1"
        };
        for (const k of Object.keys(headers)) { if (headers[k] === undefined || headers[k] === null) delete headers[k]; }
        let finalBody = Buffer.from(payload, "utf8");
        let sentGzip = false;
        try {
          // 新版服务端要求走 gzip + resume 头 + freecode_attempt 的续传协议（小请求也一样）
          const gz = require("zlib").gzipSync(finalBody, { level: 1 });
          if (gz && gz.length) {
            finalBody = gz;
            headers["content-encoding"] = "gzip";
            sentGzip = true;
          }
        } catch (eGz) { log("gzip fail, send plain: " + eGz.message); }
        // 官方行为：只有真正 gzip 压缩时才附带 resume-id / protocol / created-at 头
        if (sentGzip) {
          headers["x-freecode-resume-id"] = attemptId;
          headers["x-freecode-resume-protocol"] = "2";
          headers["x-freecode-resume-created-at"] = String(attemptCreatedAt);
        }

        // 重新生成一次完整的上游请求（新的 attempt id / gzip / DPoP proof），用于 429 重试
        const resendUpstream = async () => {
          attemptId = __crypto.randomUUID();
          attemptCreatedAt = Date.now();
          anthropic.freecode_attempt = { id: attemptId, protocol: 2, created_at_ms: attemptCreatedAt };
          const payload2 = JSON.stringify(anthropic);
          headers.dpop = dpopProof(jwk, "POST", url, at);
          let fb = Buffer.from(payload2, "utf8");
          try {
            const gz2 = require("zlib").gzipSync(fb, { level: 1 });
            if (gz2 && gz2.length) {
              fb = gz2;
              headers["content-encoding"] = "gzip";
              headers["x-freecode-resume-id"] = attemptId;
              headers["x-freecode-resume-protocol"] = "2";
              headers["x-freecode-resume-created-at"] = String(attemptCreatedAt);
            }
          } catch (e2) { log("resend gzip fail: " + e2.message); }
          return await fetch(url, { method: "POST", headers, body: fb });
        };

        let upstream = await fetch(url, { method: "POST", headers, body: finalBody });
        let httpRetries = 0;
        while (!upstream.ok && upstream.status === 429 && httpRetries < 2) {
          const ra = Number(upstream.headers.get("retry-after")) || 40;
          const t429 = await upstream.text().catch(() => "");
          log("upstream 429 (http): " + t429.slice(0, 300) + " -> wait " + ra + "s");
          await new Promise((r) => setTimeout(r, ra * 1000 + 1500));
          httpRetries++;
          upstream = await resendUpstream();
        }

        if (!upstream.ok) {
          const errText = await upstream.text().catch(() => "");
          log("upstream error: " + upstream.status + " " + errText.slice(0, 1200));
          saveLastRequest(errText);
          res.writeHead(upstream.status, { "content-type": "application/json" });
          res.end(JSON.stringify({ error: { message: "freecode upstream " + upstream.status + ": " + errText.slice(0, 400), type: "upstream_error", code: upstream.status } }));
          return;
        }

        const ct = upstream.headers.get("content-type") || "";
        if (stream) {
          res.writeHead(200, {
            "content-type": "text/event-stream",
            "cache-control": "no-cache",
            "connection": "keep-alive",
            "x-proxy-model": "freecode/free"
          });
          const model = (bodyJson.model || "freecode/free");
          const sleepMs = (ms) => new Promise((r) => setTimeout(r, ms));
          let streamRetries = 0;

          const pumpStream = async (upstreamIn) => {
            const chunkId = "chatcmpl-" + __crypto.randomUUID();
            const streamState = { roleSent: false, toolIndexByBlock: new Map(), nextToolIndex: 0, nameMap: toolNameMap };
            const reader = upstreamIn.body.getReader();
            const decoder = new TextDecoder();
            let buf = "";
            let currentEvent = "";
            let sseStarted = false;
            let wrapperError = 0;
            let wrapperErrText = "";
            let wrapperRetryAfter = 0;
            let wrote = false;
            const write = (str) => { wrote = true; res.write(str); };
            try {
              for (;;) {
                const { done, value } = await reader.read();
                if (done) break;
                buf += decoder.decode(value, { stream: true });
                let idx;
                while ((idx = buf.indexOf("\n")) >= 0) {
                  const line = buf.slice(0, idx).replace(/\r$/, "");
                  buf = buf.slice(idx + 1);
                  const trimmed = line.trim();
                  if (wrapperError) { wrapperErrText += line + "\n"; continue; }
                  // inference-progress 进度行（{queued:...} / {status,headers}）
                  if (!sseStarted && trimmed.startsWith("{")) {
                    let pj = null;
                    try { pj = JSON.parse(trimmed); } catch (eP) {}
                    if (pj && pj.queued !== undefined) continue;
                    if (pj && typeof pj.status === "number" && Array.isArray(pj.headers)) {
                      if (pj.status >= 400) {
                        wrapperError = pj.status;
                        for (const hp of pj.headers) {
                          if (Array.isArray(hp) && String(hp[0]).toLowerCase() === "retry-after") wrapperRetryAfter = Number(hp[1]) || 0;
                        }
                        log("stream upstream error status " + pj.status + " headers=" + JSON.stringify(pj.headers));
                        continue;
                      }
                      continue;
                    }
                    if (pj && pj.type === "message" && Array.isArray(pj.content)) {
                      // 非 SSE 的 message 直接返回（个别情况）：转成单个 chunk
                      const txt = (pj.content || []).filter(c => c.type === "text").map(c => c.text).join("");
                      const delta = { role: "assistant", content: txt };
                      const tus = (pj.content || []).filter(c => c.type === "tool_use");
                      if (tus.length) delta.tool_calls = tus.map((tu, i) => ({ index: i, id: tu.id || ("toolu_" + __crypto.randomUUID()), type: "function", function: { name: (toolNameMap[tu.name] || tu.name), arguments: JSON.stringify(tu.input ?? {}) } }));
                      write("data: " + JSON.stringify({ id: chunkId, object: "chat.completion.chunk", model, choices: [{ index: 0, delta, finish_reason: null }] }) + "\n\n");
                      let fr = pj.stop_reason === "end_turn" ? "stop" : pj.stop_reason === "max_tokens" ? "length" : pj.stop_reason === "tool_use" ? "tool_calls" : (pj.stop_reason || "stop");
                      write("data: " + JSON.stringify({ id: chunkId, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: {}, finish_reason: fr }] }) + "\n\n");
                      write("data: [DONE]\n\n");
                      res.end();
                      return;
                    }
                    continue;
                  }
                  if (line.startsWith("event:")) { currentEvent = line.slice(6).trim(); sseStarted = true; continue; }
                  if (line.startsWith("data:")) {
                    sseStarted = true;
                    const dataStr = line.slice(5).trim();
                    if (!dataStr) continue;
                    let data;
                    try { data = JSON.parse(dataStr); } catch (e) { continue; }
                    if (currentEvent === "message_start" && data.message && data.message.usage) {
                      streamState.inputTokens = data.message.usage.input_tokens || 0;
                      continue;
                    }
                    if (currentEvent === "content_block_start" && data.content_block) {
                      const cbT = data.content_block.type;
                      if (cbT === "text" || cbT === "tool_use" || cbT === "thinking") {
                        if (!streamState.roleSent) {
                          streamState.roleSent = true;
                          const start = { id: chunkId, object: "chat.completion.chunk", model, choices: [{ index: 0, delta: { role: "assistant", content: "" }, finish_reason: null }] };
                          write("data: " + JSON.stringify(start) + "\n\n");
                        }
                        if (cbT === "text" || cbT === "thinking") continue;
                      }
                    }
                    const chunk = anthropicChunkToOpenaiChunk(currentEvent, data, model, chunkId, streamState);
                    if (chunk) write("data: " + JSON.stringify(chunk) + "\n\n");
                    if (currentEvent === "message_stop") {
                      write("data: [DONE]\n\n");
                      res.end();
                      return;
                    }
                  }
                }
              }
              if (wrapperError && buf && buf.trim()) wrapperErrText += buf;
              if (wrapperError) {
                const msgText = wrapperErrText.trim();
                let errObj = {};
                try {
                  const lines2 = msgText.split(/\r?\n/).filter(Boolean);
                  const ej = JSON.parse(lines2[lines2.length - 1] || msgText);
                  errObj = ej.error || ej;
                } catch (eW) {}
                log("stream upstream error body: " + msgText.slice(0, 1500));
                saveLastRequest(msgText);
                // 429 且尚未向客户端写过任何数据 → 按 retry-after 等待后自动重试（最多 2 次）
                if (wrapperError === 429 && !wrote && streamRetries < 2) {
                  try { await reader.cancel(); } catch (eC) {}
                  const waitSec = wrapperRetryAfter || 40;
                  streamRetries++;
                  log("upstream 429 (stream): retry #" + streamRetries + " after " + waitSec + "s");
                  await sleepMs(waitSec * 1000 + 1500);
                  const up2 = await resendUpstream();
                  if (!up2.ok) {
                    const t2 = await up2.text().catch(() => "");
                    log("resend non-ok " + up2.status + " " + t2.slice(0, 600));
                    write("data: " + JSON.stringify({ error: { message: "freecode upstream " + up2.status + ": " + t2.slice(0, 800), type: "upstream_error", code: up2.status } }) + "\n\n");
                    write("data: [DONE]\n\n");
                    res.end();
                    return;
                  }
                  return await pumpStream(up2);
                }
                write("data: " + JSON.stringify({ error: { message: "freecode upstream " + wrapperError + ": " + String(errObj.message || msgText).slice(0, 1000), type: errObj.type || "upstream_error", code: errObj.code || wrapperError } }) + "\n\n");
                write("data: [DONE]\n\n");
                res.end();
                return;
              }
              write("data: [DONE]\n\n");
              res.end();
            } catch (e) {
              log("stream error: " + (e.stack || e));
              try { res.end(); } catch (e2) {}
            }
          };
          await pumpStream(upstream);
        } else {
          let nonStreamRetries = 0;
          let data = null;
          for (;;) {
            const text = await upstream.text();
            // inference-progress 包装：跳过 {"queued":...} 与 {"status":...,"headers":[...]} 行，剩余为真正的响应 JSON
            const lines = text.split(/\r?\n/);
            const bodyLines = [];
            for (const ln of lines) {
              const t = ln.trim();
              if (!t) continue;
              if (t.startsWith("{")) {
                let pj = null;
                try { pj = JSON.parse(t); } catch (eP) {}
                if (pj && pj.queued !== undefined) continue;
                if (pj && typeof pj.status === "number" && Array.isArray(pj.headers)) continue;
              }
              bodyLines.push(ln);
            }
            const finalText = bodyLines.join("\n").trim();
            data = null;
            try { data = JSON.parse(finalText); } catch (e) { data = null; }
            if (data && data.type === "error") {
              const errObj = data.error || {};
              const code = errObj.code || data.code || "upstream_error";
              const isRate = (code === "model_rate_limited" || code === "model_account_concurrency_limited" || errObj.type === "rate_limit_error" || /rate.?limit|too many|faster/i.test(String(code) + " " + String(errObj.message || "")));
              if (isRate && nonStreamRetries < 2) {
                log("non-stream rate limit (" + code + "), retry #" + (nonStreamRetries + 1) + " after 41.5s");
                saveLastRequest(finalText);
                nonStreamRetries++;
                await new Promise((r) => setTimeout(r, 41500));
                upstream = await resendUpstream();
                if (!upstream.ok) {
                  const t2 = await upstream.text().catch(() => "");
                  log("non-stream resend non-ok " + upstream.status + " " + t2.slice(0, 600));
                  res.writeHead(upstream.status, { "content-type": "application/json" });
                  res.end(JSON.stringify({ error: { message: "freecode upstream " + upstream.status + ": " + t2.slice(0, 800), type: "upstream_error", code: upstream.status } }));
                  return;
                }
                continue;
              }
              let status = 502;
              if (isRate || code === "model_account_concurrency_limited" || errObj.type === "rate_limit_error") status = 429;
              log("non-stream upstream error: " + code + " " + (errObj.message || "").slice(0, 120));
              res.writeHead(status, { "content-type": "application/json" });
              res.end(JSON.stringify({ error: { message: errObj.message || data.message || "upstream error", type: errObj.type || "upstream_error", code } }));
              return;
            }
            break;
          }
          if (data && Array.isArray(data.content)) {
            const blocks = data.content || [];
            const text = blocks.filter(c => c.type === "text").map(c => c.text).join("");
            const thinking = blocks.filter(c => c.type === "thinking").map(c => c.thinking || "").join("");
            const toolUses = blocks.filter(c => c.type === "tool_use");
            const msg = { role: "assistant", content: toolUses.length ? (text || null) : text };
            if (thinking) msg.reasoning_content = thinking;
            if (toolUses.length) {
              msg.tool_calls = toolUses.map(tu => ({
                id: tu.id || ("toolu_" + __crypto.randomUUID()),
                type: "function",
                function: { name: (toolNameMap[tu.name] || tu.name), arguments: JSON.stringify(tu.input ?? {}) }
              }));
            }
            let fr = data.stop_reason === "end_turn" ? "stop" : data.stop_reason === "max_tokens" ? "length" : data.stop_reason === "tool_use" ? "tool_calls" : data.stop_reason;
            if (toolUses.length) fr = "tool_calls";
            const out = {
              id: "chatcmpl-" + __crypto.randomUUID(),
              object: "chat.completion",
              model: bodyJson.model || "freecode/free",
              choices: [{ index: 0, message: msg, finish_reason: fr }],
              usage: data.usage ? { prompt_tokens: (data.usage.input_tokens || 0), completion_tokens: (data.usage.output_tokens || 0), total_tokens: (data.usage.input_tokens || 0) + (data.usage.output_tokens || 0) } : undefined
            };
            res.writeHead(200, { "content-type": "application/json" });
            res.end(JSON.stringify(out));
          } else {
            log("non-stream unparsed body: " + finalText.slice(0, 200));
            res.writeHead(502, { "content-type": "application/json" });
            res.end(JSON.stringify({ error: { message: "unparsed upstream response", raw: finalText.slice(0, 600), type: "proxy_error" } }));
          }
        }
      } catch (e) {
        log("handleCompletions error: " + (e.stack || e));
        if (!res.headersSent) {
          res.writeHead(500, { "content-type": "application/json" });
          res.end(JSON.stringify({ error: { message: String(e.message || e), type: "proxy_error" } }));
        } else {
          try { res.end(); } catch (e2) {}
        }
      } finally {
        if (accountTurn) {
          try { await releaseTurn(accountTurn); } catch (eR) { log("release fail: " + (eR.message || eR)); }
        }
      }
    }

    function handleModels(res) {
      const out = {
        object: "list",
        data: [
          { id: "freecode-free", object: "model", created: Math.floor(Date.now() / 1000), owned_by: "freecode", permission: [], root: "freecode-free", parent: null },
          { id: "free", object: "model", created: Math.floor(Date.now() / 1000), owned_by: "freecode", permission: [], root: "free", parent: null }
        ]
      };
      res.writeHead(200, { "content-type": "application/json" });
      res.end(JSON.stringify(out));
    }

    // ---------------- 额度查询（只读，转发官方 workspace 接口） ----------------
    async function authedGet(path) {
      const at = await getAccessToken();
      await ensureHeaders();
      const jwk = tokenState.cred.dpopPrivateJwk;
      const url = API_ORIGIN + path;
      const h = {
        "accept": "application/json",
        "accept-encoding": "identity",
        "authorization": "DPoP " + at,
        "dpop": dpopProof(jwk, "GET", url, at),
        "user-agent": `FreeCode/${FC_VERSION}`,
        "x-freecode-version": FC_VERSION,
        "x-freecode-platform": "win32",
        "x-freecode-device-label": "Freecode desktop",
        "x-freecode-installation": HEADERS_TEMPLATE["x-freecode-installation"],
        "x-freecode-machine-identity": HEADERS_TEMPLATE["x-freecode-machine-identity"],
        "x-freecode-surface": "desktop"
      };
      for (const k of Object.keys(h)) { if (h[k] === undefined || h[k] === null) delete h[k]; }
      const res = await fetch(url, { headers: h });
      const text = await res.text();
      return { status: res.status, text };
    }

    async function handleQuota(res) {
      try {
        const out = {};
        const endpoints = [
          ["usage", "/api/workspace/usage?view=today"],
          ["fundedModels", "/api/workspace/funded-models"],
          ["accountSlots", "/api/workspace/account-slots"],
          ["accountSlotStatus", "/api/workspace/account-slots/status"],
          ["profile", "/api/workspace/profile"]
        ];
        const results = await Promise.all(endpoints.map(async ([key, path]) => {
          try {
            const r = await authedGet(path);
            let parsed = null;
            try { parsed = JSON.parse(r.text); } catch (e) {}
            if (r.status >= 400) return [key, { status: r.status, error: parsed || r.text.slice(0, 300) }];
            return [key, parsed !== null ? parsed : r.text.slice(0, 1000)];
          } catch (e) {
            return [key, { error: e.message || String(e) }];
          }
        }));
        for (const [k, v] of results) out[k] = v;
        res.writeHead(200, { "content-type": "application/json" });
        res.end(JSON.stringify(out, null, 2));
      } catch (e) {
        log("quota error: " + (e.stack || e));
        if (!res.headersSent) { res.writeHead(500, { "content-type": "application/json" }); res.end(JSON.stringify({ error: String(e.message || e) })); }
      }
    }

    // ---------------- 本地服务 ----------------
    function startServer() {
      const server = __http.createServer((req, res) => {
        try {
          // 简单鉴权
          const auth = req.headers.authorization || "";
          if (auth !== "Bearer " + LOCAL_KEY) {
            res.writeHead(401, { "content-type": "application/json" });
            res.end(JSON.stringify({ error: { message: "invalid local key" } }));
            return;
          }
          const u = new URL(req.url, "http://127.0.0.1");
          if (req.method === "GET" && (u.pathname === "/v1/models" || u.pathname.endsWith("/models"))) { handleModels(res); return; }
          if (req.method === "GET" && (u.pathname === "/v1/quota" || u.pathname === "/quota")) { handleQuota(res); return; }
          if (req.method === "GET" && u.pathname === "/health") { res.writeHead(200); res.end('{"ok":true}'); return; }
          if (req.method === "POST" && u.pathname.endsWith("/chat/completions")) {
            const chunks = [];
            let size = 0;
            req.on("data", c => { size += c.length; if (size < 32 * 1024 * 1024) chunks.push(c); });
            req.on("end", () => {
              let bodyJson;
              try { bodyJson = JSON.parse(Buffer.concat(chunks).toString("utf8")); }
              catch (e) {
                res.writeHead(400, { "content-type": "application/json" });
                res.end(JSON.stringify({ error: { message: "invalid json" } }));
                return;
              }
              handleCompletions(req, res, bodyJson);
            });
            return;
          }
          res.writeHead(404, { "content-type": "application/json" });
          res.end(JSON.stringify({ error: { message: "not found" } }));
        } catch (e) {
          log("server error: " + (e.stack || e));
          try { res.writeHead(500); res.end(); } catch (e2) {}
        }
      });
      server.on("error", (e) => {
        if ((e.code === "EADDRINUSE" || e.code === "EACCES") && (startServer._attempt || 0) < 20) {
          const nextPort = (startServer._port || LOCAL_PORT) + 1;
          startServer._attempt = (startServer._attempt || 0) + 1;
          startServer._port = nextPort;
          log("port busy (" + e.code + "), trying " + nextPort);
          try { server.close(); } catch (e2) {}
          setTimeout(() => startServer(), 50);
          return;
        }
        log("server listen error: " + e.message);
      });
      const listenPort = startServer._port || LOCAL_PORT;
      server.listen(listenPort, "127.0.0.1", () => {
        log("proxy listening on 127.0.0.1:" + listenPort);
        try { __fs.writeFileSync(RUNTIME_FILE, JSON.stringify({ port: listenPort, pid: process.pid, started_at: new Date().toISOString(), freecode_version: FC_VERSION, engine_version: ENGINE_VERSION })); } catch (e3) {}
      });
    }

    // 延迟启动（等 app ready，safeStorage 可用）
    if (electron.app && electron.app.whenReady) {
      electron.app.whenReady().then(() => {
        log("app ready, starting proxy");
        startServer();
        // 预热 token
        getAccessToken().then(() => log("token prewarmed")).catch(e => log("prewarm fail: " + e.message));
      }).catch(e => log("whenReady fail: " + e.message));
    } else {
      startServer();
    }
  })();
} catch (e) {
  try { require("fs").appendFileSync(require("path").join("__PROXY_DIR__", "logs", "proxy.log"), new Date().toISOString() + " outer: " + String(e.stack || e) + "\n"); } catch (e2) {}
}
