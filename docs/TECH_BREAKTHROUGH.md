# FreeCode Proxy 原理与补丁说明

本文简要说明这个工具是怎么逆向 freecode 桌面版、以及补丁是怎么做出来的，方便以后维护/更新。

## 一、逆向过程

### 1. 找到软件结构和入口

- freecode 是 Electron 应用：核心文件是 `resources/app.asar`（主进程入口 `desktop/boot.cjs`）和 `resources/engine/opencode.exe`（opencode 引擎）
- 解包 asar 后最有用的是 `local/runtime.mjs`（约 1.8MB）：登录、额度、推理请求构造、DPoP 等桌面端逻辑基本都在这里
- 在 `runtime.mjs` 里搜索关键字即可定位：`api.freecode.sh`、`auth.freecode.sh`、`/api/workspace/inference/v1/messages`、`/api/workspace/account-slots/turn`、`oauth2/token`、`dpop`、`client_id` 等

### 2. 搞清登录和鉴权

- 登录状态保存在 `%USERPROFILE%\.freecode\native\desktop\session.json`，由 Electron `safeStorage` 加密
- hook 在 Electron 主进程里用 `safeStorage.decryptString` 解出 `refreshToken` 和 DPoP 私钥（P-256 JWK）
- 刷新 token：`POST https://auth.freecode.sh/api/auth/oauth2/token`，form 里是 `grant_type=refresh_token&refresh_token=...&client_id=freecode-cli`，并带 ES256 的 `DPoP` proof；刷新会轮换 refresh_token，要写回 `session.json`
- 推理请求带 `Authorization: DPoP <access_token>` 和 DPoP proof（含 `ath`）

### 3. 找到真正可用的调用方式

- 推理接口：`POST https://api.freecode.sh/api/workspace/inference/v1/messages`，格式是 **Anthropic Messages**，需要一整套 `x-freecode-*` 请求头（如 `x-freecode-surface: desktop`、`x-freecode-account-turn`、`x-freecode-inference-progress` 等）
- 关键发现：**从外部进程（node/curl）发同样格式的请求会被 403 `desktop_client_required` 拒绝**——服务端校验客户端必须是桌面端
- 所以办法是：**把反代写进 freecode 的 Electron 主进程**，用它自己的 `fetch` 发上游请求；再由这个主进程在本地开一个 OpenAI 兼容 HTTP 服务给其他客户端用

### 4. 怎么把代码注入 freecode

- 把 `freecode_proxy.js` 注入 `app.asar`，命名为 `desktop/hook-v4-proxy.cjs`
- 修改 `desktop/boot.cjs`，在最前面加一行 `require("./hook-v4-proxy.cjs")`
- 重新打包 `app.asar` 写回 `resources/app.asar`；必须保留 `app.asar.unpacked` 中原生模块的 `unpacked` 标记
- 还要修改 `freecode.exe` 的两个 Electron fuse：关闭 `EnableEmbeddedAsarIntegrityValidation` 和 `OnlyLoadAppFromAsar`（否则改了 asar 不启动/不生效）
- 以上由 `install.py` 自动完成：**备份原版 → 解包 → 替换注入 → 重新打包 → patch fuses → 写回**；`uninstall.py` 用备份恢复原版

## 二、补丁（hook）做了什么

hook 在 freecode 主进程里做这些事：

1. 读取并维护登录令牌（见上）
2. 监听 `127.0.0.1:5218`（默认端口，可在 `config.json` 改），提供：
   - `GET /v1/models`
   - `POST /v1/chat/completions`（OpenAI 格式；流式/非流式、图片、tools / tool_calls / tool_result）
   - `GET /v1/quota`（只读额度查询）
3. 把 OpenAI 请求转成 Anthropic Messages 格式，用主进程 `fetch` 发上游，再把 SSE / JSON 转回 OpenAI 格式
4. **自动获取机器头**：用 `diagnostics_channel` 监听 `undici:request:create`，从 freecode 自己的出站请求中拿到 `x-freecode-machine-identity` / `x-freecode-installation`，写入 `headers-template.json`（所以每个人在自己电脑上会自动适配，不用硬编码）
5. 每次请求结束后调用 `/api/workspace/account-slots/turn`（`action: "release"`）释放并发槽

## 三、上游协议里几个关键点（自己改时留意）

- **请求体需要 `freecode_attempt`**：顶层字段 `freecode_attempt: { id: <uuid>, protocol: 2, created_at_ms: <ms> }`
- **gzip + resume 头**：body 用 gzip 压缩（`content-encoding: gzip`）时还要带 `x-freecode-resume-id`（= attempt id）、`x-freecode-resume-protocol: 2`、`x-freecode-resume-created-at`；实测小请求也要走压缩路径，否则报 `Invalid resumable attempt payload.`
- **响应是 NDJSON 包装**：先 `{"queued":false}`，再 `{"status":200,"headers":[[...]]}`，之后才是真正的 Anthropic SSE/JSON，需要剥掉包装
- **429 限流**：返回 `retry-after: N` 秒（流包装里也有）；hook 会自动等 `N+1.5s` 后重试（最多 2 次，流式/非流式都支持）。官方免费额度有频率限制，agent 客户端一步一请求很容易触发
- **模型固定**：上游模型名是 `freecode/free`（DeepSeek 4.1 Flash）；客户端传的 `model` 只用于回显
- **协议会变**：freecode 更新后请求头/请求体可能收紧。最可靠的办法是重新解包新版 `app.asar`，看 `local/runtime.mjs` 里推理请求的构造（搜 `x-freecode-`、`freecode_attempt`、`inference/v1/messages`）

## 四、如何做一个新补丁 / 修复

1. 解包当前版本的 `app.asar`，查看 `local/runtime.mjs` 里推理请求的构造和响应处理
2. 修改 `freecode_proxy.js`（OpenAI↔Anthropic 转换、请求头/请求体、重试等）
3. 更新 `version.json` 的 `hook_version` 和 `notes`（**写清楚修复了什么**，软件更新时会弹窗显示给用户）
4. 提交到 GitHub `main` 分支
5. 用户端：打开控制面板点「检查更新」或等启动时的自动检查 → 弹窗看到本次修复内容 → 确认 → 自动下载新 hook、备份旧版、关闭 freecode、重新注入并重启（逻辑在 `fcproxy_app.py`）
6. 如果改的是主程序 exe：用 PyInstaller 重新打包 `FreeCodeProxy.exe` 和 Setup，把新的 `FreeCodeProxy-Setup.exe` / `FreeCodeProxy-win-x64.zip` 上传到 GitHub Releases

## 五、限制

- 仅 Windows x64；仅适配桌面版 freecode（目前验证版本 `0.1.0-rc.2044`）
- 必须保持 freecode 运行并已登录；免费额度受官方并发槽和限速限制
- 仅支持 Chat Completions 与 `/models`，不支持 `/responses`、`/embeddings`
- 仅用于个人学习研究，请遵守 freecode 服务条款
