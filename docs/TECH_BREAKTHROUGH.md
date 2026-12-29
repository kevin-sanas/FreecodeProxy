# FreeCode Proxy 逆向与反代技术复盘

> 记录这次从零到可用反代的完整路径、死胡同和关键结论，供后续做类似 Electron 客户端 / AI 额度反代时参考。

## 0. 一句话结论

**服务端对客户端做进程/运行时层面的校验（非桌面客户端 403 `desktop_client_required`）时，协议复刻（curl/node 重放同样的头、同样的 token）不一定够；把反代做进目标 Electron 主进程、复用它的 fetch 和凭据，是最稳的路线。**

## 1. 侦察：先定位软件与入口

1. `%LOCALAPPDATA%\Programs\freecode`：`freecode.exe`（Electron 44）、`resources/app.asar`、`resources/engine/opencode.exe`（opencode 2.5.1）。
2. 用户数据：
   - `%APPDATA%\freecode-desktop\Local State`（Chromium `os_crypt.encrypted_key`）
   - `%USERPROFILE%\.freecode\native\desktop\session.json`（`protection: electron-safe-storage`，`protectedSessionToken`）
   - `%USERPROFILE%\.freecode\native\desktop\config\opencode\opencode.json`（**藏着关键线索**：`relayOrigin: http://127.0.0.1:64215`、`relayKey`、`providers.freecode.settings.baseURL`、`model: freecode/free`、`fundedModelTransport: true`）
   - `%USERPROFILE%\.freecode\native\data\opencode\log\opencode.log`（引擎日志、启动参数）

**经验**：先读应用自己的配置/日志，往往直接暴露本地 relay 端口、model id、上游形态。

## 2. 解包 asar

- asar 头：`[u32=4][u32 headerSize][u32 headerSize-4][u32 jsonStrLen]` + JSON（files 树：`size`、`offset`、`unpacked`）+ payload；`base = 8 + headerSize`（偏移相对 `base`）。
- 大文件 `runtime.mjs`（~1.8MB）里是桌面端运行时代码（主进程 client / relay / auth），搜索字符串就能定位：`api.freecode.sh`、`auth.freecode.sh`、`client_id = "freecode-cli"`、`/api/workspace/inference/v1/messages`、`/api/workspace/funded-models`、`/api/workspace/account-slots/turn`、`/api/workspace/usage`、`/api/auth/oauth2/token` 等。
- **重打包坑（踩了很多）**：
  - `fs.Dirent` 没有 `size` → 要 `fs.statSync().size`，否则 payload 全 NaN、Electron 崩。
  - 原 asar 里 175 个文件带 `unpacked: true`（koffi 等 native 模块、tui-v2 server.mjs）：重打包必须**保留这些条目和 unpacked 标记**，且不写它们的字节（从 `app.asar.unpacked` 磁盘读）。丢了标记 → 启动看似正常，但 engine spawn 失败、UI 发送报 unexpected error。
  - `package.json` 有 `"type": "module"` → 新增的 hook 必须叫 `.cjs`（`.js` 会被当 ESM，`require is not defined`，异常被外层 catch 静默吞掉，极难发现）。
  - Electron fuses（exe 尾部 `dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX` 之后）：`EnableEmbeddedAsarIntegrityValidation`、`OnlyLoadAppFromAsar` 需改成 `0`（ASCII 49→48），否则改 asar 不启动 / 忽略 app 目录。
  - `resources/app` 目录若存在会干扰加载（曾因旧副本导致改 asar 不生效）→ 安装器把 `app` 改名为 `app.disabled-by-proxy`。
  - `%TEMP%\freecode\compile-cache`（Node compile cache）会缓存旧 boot.cjs → 调试期清掉。
  - `--remote-debugging-port` 在关闭 integrity fuse 之后才可用；启动 GUI 进程在非交互会话里会闪退，用计划任务在交互桌面启动可绕过。

## 3. 凭据与 DPoP

- `session.json.protectedSessionToken` = base64(`v10` + AES-256-GCM nonce(12) + ciphertext + tag(16))：
  - AES key：`Local State` 的 `os_crypt.encrypted_key` 去掉前 5 字节 `DPAPI` 前缀后 DPAPI 解密（`ProtectedData.Unprotect`，CurrentUser）。
  - 明文 = `fcv3:` + JSON：`{ refreshToken, dpopPrivateJwk }`（P-256 JWK）。
- 刷新：`POST https://auth.freecode.sh/api/auth/oauth2/token`，form `grant_type=refresh_token&refresh_token=...&client_id=freecode-cli`，头 `dpop`（ES256，`htu` 用 origin+pathname，无 `ath`）。
- 推理请求的 DPoP proof 要带 `ath = base64url(sha256(access_token))`。
- 刷新会轮换 refresh_token，必须写回 session.json（hook 用 `electron.safeStorage.encryptString` 构造 v3 结构写回）。
- 手工刷新与 app 的刷新可能分叉出不同的 refresh_token 链；hook 与 app 共用 session.json 时注意刷新前后重读。

## 4. 上游协议要点

- 模型目录：`GET /api/workspace/funded-models` → `{models:[{id:"free",label:"DeepSeek 4.1 Flash 12-14"}], defaultModel:"free"}`；上游请求 `model: "freecode/free"`。
- 推理：Anthropic Messages 格式；请求体 > 2048 字节时官方会 gzip（`content-encoding: gzip`），非必须但可跟随。
- 请求头（完整集合，少一个都可能 403/异常）：
  - `authorization: DPoP <token>`、`dpop: <proof>`
  - `x-freecode-surface: desktop`、`x-freecode-version`、`x-freecode-platform: win32`、`x-freecode-device-label: Freecode desktop`
  - `x-freecode-installation`、`x-freecode-machine-identity`（**运行时从 app 自己的出站请求自动捕获，不要硬编码**）
  - `x-freecode-conversation: ses_freecode_chat_<hex>`、`x-freecode-conversation-created-at`
  - `x-freecode-desktop-funded-catalog: 1`
  - `x-freecode-account-turn: <uuid>`（**slot**；结束后 `POST /api/workspace/account-slots/turn {turn, action:"release"}`，否则并发槽不释放，后续 `model_account_concurrency_limited`）
  - `x-freecode-inference-progress: 1`、`x-freecode-resumable: 1`、`x-freecode-resume-id`、`x-freecode-resume-protocol: 2`、`x-freecode-resume-created-at`
  - `user-agent: opencode/latest/<engine ver>/cli`、`accept-encoding: identity`
- **响应包装**：带 `x-freecode-inference-progress: 1` 时上游返回 NDJSON 进度：`{"queued":false}`、`{"status":200,"headers":[...]}`，之后才是真正的 Anthropic 响应（SSE 或 JSON）。必须剥掉这些进度行。
- SSE 映射（Anthropic → OpenAI）：`message_start`（取 input_tokens）/`content_block_start`（text/tool_use/thinking）/`content_block_delta`（text_delta、thinking_delta→reasoning_content、input_json_delta→tool_calls[].function.arguments）/`message_delta`（stop_reason→finish_reason、usage）/`message_stop`→`data: [DONE]`。
- 工具调用：OpenAI `tools`→Anthropic `tools`（`input_schema`）；assistant `tool_calls`→`tool_use` 块；`role:"tool"`→user `tool_result`；`stop_reason: tool_use`→`finish_reason: tool_calls`。

## 5. 关键卡点：desktop_client_required 与最终解法

现象：用 node/curl 按抓到的完整头 + 新 token 直接请求 `/api/workspace/inference/v1/messages` → `403 desktop_client_required`，而正常桌面 UI 能成功。

试过但没用的：
- 补 `x-freecode-machine-identity` / `installation` / `analytics-subject` / 对话 id 格式 / resumable 头 / gzip…全打齐仍 403
- curl（Schannel TLS 指纹）也 403
- 用浏览器式的 UA 等

**最终有效路线**：
1. 把 hook 注入 `desktop/boot.cjs`（asar 内），在主进程内起本地 HTTP 服务，用主进程的 `fetch`（undici）发上游请求 → 成功（真实 UI 请求也走这里）。
2. **如何拿到真实的成功请求头**：不要 wrap `globalThis.fetch`（会把 fetch 身份换掉；运行时 `usesUndici(a = w => w === globalThis.fetch || w === s)` 之类判断会走不同分支，engine 起不来、UI 报 unexpected error）。改用 **`require('node:diagnostics_channel').channel('undici:request:create').subscribe(msg => ...)`** 纯监听，读 `msg.request.origin/path/method/headers`——零侵入。
3. 同法做自动化：运行时监听 app 出站请求，提取 `x-freecode-machine-identity`、`x-freecode-installation`，自动写入 `headers-template.json`。

**次要发现**：`account-turn` 随机 UUID 每次请求后必须调 `/account-slots/turn` 的 release，不然 slot 被占满报 `model_account_concurrency_limited`（需等待/释放）。

## 6. 反代功能清单（hook-v4 / freecode_proxy.js）

- 本地 HTTP：`GET /v1/models`、`POST */chat/completions`（兼容 base 带不带 `/v1`、带不带完整路径）、`GET /v1/quota`、`GET /health`；`Authorization: Bearer <本机随机 key>`。
- OpenAI↔Anthropic 转换（含图片 base64、tools/tool_choice/tool_calls/tool_result、thinking）。
- SSE 转换（含 usage、reasoning_content、tool_calls 分片）。
- 端口：config.json 的 port（默认 5218）；被占用自动 +1 并写 `logs/runtime.json`。
- 启动后写入 `logs/runtime.json`（port/pid/version），所有工具脚本读取它。
- 头模板自动捕获 + 请求前等待（最多 8s）确保首次请求头齐全。
- 日志：`logs/proxy.log`、`logs/boot-err.log`。

## 7. 环境泛化（开源必须）

- `config.json`（安装时生成，gitignore）：`port`、随机 `api_key`（`fc-` + 32 hex）、`freecode_dir`、`freecode_version`、`engine_version`。
- 安装器自动找 freecode：`%LOCALAPPDATA%\Programs\freecode`、`Program Files`、注册表卸载项；版本从 asar 内 `package.json` 和 `resources/engine/version.json` 读取。
- 头模板文件自动捕获，不入库；如缺失 hook 会在运行时等待捕获。
- `headers-template.json`、`backup/`、`logs/`、`config.json` 全在 `.gitignore`。

## 8. 第三方客户端接入

- **WorkBuddy**：`~/.workbuddy/models.json` 数组追加 `{id:"freecode-free", vendor:"Custom", url:"http://127.0.0.1:<port>/v1", apiKey:"<config key>", supportsToolCall:true, supportsImages:true, supportsReasoning:true, useCustomProtocol:false}`。
- **DeepSeek Harness**：在 `~/.dsh/profiles/desktop/cordis.patch.yml` 的 `@deepseek-ai/dsh-llm-pi-ai` 行 `providers` 下追加 route（`api: openai-completions`、`baseURL`、`models:[{id:"freecode-free",...}]`）；凭据放 `~/.dsh/.credentials.yaml` 的 `refs.FREECODE_PROXY_API_KEY`。`providers` 需为 `{}` 才能被脚本自动展开；否则手动合并。改完重启 DSH / 热重载。
- **Trae CN**：自定义模型走 Trae 云端接口（`AddCustomModel` → `/api/ide/v1/add_custom_model`），不宜脚本化；在 UI：设置→模型→添加→`自定义(OpenAI Compatible)`，填 base URL、key、model=`freecode-free`。协议字段支持 custom base_url / isFullUrl / openai-compatible。
- 任何 OpenAI 兼容客户端通用三项：Base URL、API Key、Model。

## 9. 调试排坑备忘录

- GUI 进程在当前工具会话里直接启动可能闪退：用计划任务/`schtasks /run` 在交互桌面启动；完成后记得删除临时计划任务（本次曾留下 `freecode-*`、`fc-*` 任务，已清）。
- 不要用 `subprocess.run(["tasklist", ...])` 在 pythonw 里每 30 秒检测进程——会**每 30 秒闪一个黑窗**；用 ctypes `CreateToolhelp32Snapshot` 枚举进程（无窗口），或 `CREATE_NO_WINDOW`。
- 用 Python 的 `tkinter` 做隐藏窗口自动测试：`root.withdraw()` + `after(ms, dump)` 打印各 Label 文本即可验证逻辑。
- UIAutomation SendKeys 需交互桌面且焦点；CDP `Runtime.evaluate` 对 Electron 渲染进程很好用（粘贴事件 DataTransfer + ClipboardEvent，然后点发送按钮）。
- Electron `--remote-debugging-port` 在未关 integrity fuse 时会被 launcher 报 `bad option`（node.cc），关了之后可用。
- 关注 `safeStorage`：hook 必须在主进程运行且 app ready 之后调用；先 `app.whenReady()` 再起 HTTP 服务。

## 10. 下次做类似反代的 checklist

1. 找安装目录/配置/日志，确认 Electron / 内嵌引擎 / 本地 relay 结构；
2. 解包 asar，找 API 域名、auth 流程、模型 id、协议；
3. 解凭据（DPAPI/safeStorage），复现 token 刷新（DPoP等）；
4. 抓真实成功请求（优先 diagnostics_channel / CDP，慎用 fetch wrap）；
5. 判断服务端是否做客户端校验：若外部重放 403 而 UI 成功，考虑在主进程内注入本地反代；
6. 协议转换：先非流式跑通，再流式、工具调用、usage、错误映射；
7. 处理限额 slot / 并发（请求后释放）；
8. 泛化：config + runtime 文件、自动环境检测、随机 key、自动捕获机器头；
9. 给客户端提供接入配置（WorkBuddy / DSH 自动，Trae 手动说明）；
10. 做干净卸载：恢复备份、删自己加的配置项、清理临时计划任务/快捷方式；
11. 复盘存档：`docs/TECH_BREAKTHROUGH.md` + 分析脚本归档，敏感凭据不要公开；
12. 收尾卫生：分析脚本/抓包/凭据/中间产物先归档到工作区之外的私有目录（或加密存储）后，再从日常逆向工作目录全部删除，只保留原有逆向工具目录。工作区被污染会让下一次排查误把旧产物当环境，也可能把凭据误提交进仓库。

## 11. 本次交付物一览

- 源码/工具（本仓库）：`freecode_proxy.js` 注入反代、`install.py` / `uninstall.py`、`integrations.py`、`fcproxy_app.py` 面板、`quota*.py`、`proxy_config.py`、测试与打包脚本、`packaging/installer_gui.py`、`docs/`、README、LICENSE、`.gitignore`
- 可直接发行：`FreeCodeProxy-Setup.exe`（单文件安装包）、`FreeCodeProxy-win-x64.zip`（免安装便携版）——发布在 GitHub Releases
- 本地归档（含分析产物与凭据）仅保存在本机私有目录，不入库、不公开
- 运行要求：freecode 桌面版保持运行并登录；本地端口默认 5218（可配）；本地 Key 随机生成于 `config.json`（不入库）

## 12. 2026-12-29 协议收紧：resumable attempt payload

- 现象：WorkBuddy 里代理模型回复为空（WorkBuddy 日志显示 HTTP 200、finish_reason=stop、0 内容），freecode 原生正常；`logs/proxy.log` 只有 `stream upstream error status 400`（错误体是 NDJSON 最后一行，可能没有换行，必须把 reader 结束时残留的 `buf` 也处理掉才能看到）。
- 真实错误：`Invalid resumable attempt payload.`（api_error）。连最简单的 hello 也 400 → 不是 WorkBuddy 工具参数问题，而是上游协议变了。
- 查官方 `local/runtime.mjs`（在 `backup/app.asar` 里）的 `lo()/uue()` 还原规则：
  - 桌面推理请求（`POST /api/workspace/inference/v1/messages`）body 需要顶层字段 `freecode_attempt: { id: <uuid>, protocol: 2, created_at_ms: <Date.now()> }`
  - body 被 gzip 压缩（`content-encoding: gzip`）时同时带三个头：`x-freecode-resume-id`（= attempt id）、`x-freecode-resume-protocol: 2`、`x-freecode-resume-created-at`（= created_at_ms）
  - `x-freecode-resumable: 1` 始终带。实测当前服务端连小请求也要求走 gzip+resume 头路径；plain body 即使带 `freecode_attempt` 仍报 `Invalid resumable attempt payload.`
- 修复：hook 始终 gzip 请求体，并附带三个 resume 头 + `freecode_attempt`；实测恢复（大/小/工具/流式/非流式全通过）。
- 顺手做的健壮性修复：
  - 工具名清洗为 `[a-zA-Z0-9_-]{1,60}`（去重），响应里的 tool_calls.name 映射回原名
  - 去掉 tool input_schema 顶层 `$schema`
  - 过滤空 text 块、跳过空消息；空 tool_result 用 `(empty)`；temperature/top_p 只发一个；max_tokens 上限 32768
  - 流式 upstream 错误返回 OpenAI `{error:...}` SSE 事件；非流式错误带真实 message；失败时把转换后的请求和错误写入 `logs/last-request.json` 方便排查
- 经验：服务端协议会静默收紧，要保留详细请求/错误日志；直接对照官方 `runtime.mjs` 的请求构造函数是恢复兼容最快的方法。

## 13. 2026-12-29 官方限速 429 与自动重试

- 现象：WorkBuddy 报 `freecode upstream 429: You are sending requests faster than Free Code allows. Try again in 40 seconds.`；日志显示 04:30:01 / 04:30:14 / 04:30:19 三次请求中第三次 429（`retry-after: 40`）。
- 原因：上游按频率/用量限流（免费额度）；WorkBuddy 的 agent 每执行一步工具就发一次模型请求，且上下文很大（150 条消息、约 670 KB payload），容易触发。这是官方限速，不是协议错误。
- 处理：hook 对 HTTP 429（非流式）与流式 NDJSON 包装中的 429 自动重试：读取 `retry-after`（或 wrapper headers 里的同名头），等待 `retry-after + 1.5s`，重新生成 `freecode_attempt` / DPoP proof / gzip 后重发，最多 2 次；仅在尚未向客户端写出任何数据时重试。
- 验证：连续发 5 次小请求，第 3、5 次触发 429 后自动等待 56s / 53s 重试并成功返回，客户端不再弹错。
- 使用建议：这是官方免费额度限速；触发后代理会等几十秒再继续，属正常现象；不要高频共享/分发 token。
