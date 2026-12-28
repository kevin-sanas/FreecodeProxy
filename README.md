# FreeCode Proxy

把 **freecode 桌面版**里每天免费的 DeepSeek 4.1 Flash（`freecode/free`）额度，变成本地 **OpenAI 兼容 API**，接入 WorkBuddy、Trae CN、DeepSeek Harness 以及任何支持自定义 OpenAI endpoint 的客户端。

配有一个小软件（控制面板 + 额度悬浮窗），安装时自动检测本机环境、生成随机本地 Key，不包含任何机器/账号特定的硬编码数据。

> 仅用于个人学习研究，请遵守相关服务条款。

## 直接下载的发行版（无需 Python、无需解压）

**GitHub Releases 直接放单文件安装包 `FreeCodeProxy-Setup.exe`**（约 23 MB，见 [Releases](https://github.com/kevin-sanas/FreecodeProxy/releases)）：双击运行 → 选择安装位置（默认 `%LOCALAPPDATA%\Programs\FreeCodeProxy`）→「立即安装」，会自动安装并创建桌面/开始菜单快捷方式、随后启动控制面板。首次使用：退出 freecode → 控制面板点「安装 / 修复补丁」→「启动 freecode」→ 登录 →「刷新额度」即可。安装程序源码在 `packaging/installer_gui.py`。

也提供免安装的 `FreeCodeProxy-win-x64.zip`（解压即用）。

## 特性

- **OpenAI 兼容接口**：`http://127.0.0.1:<端口>/v1`（默认 5218）
  - `GET /v1/models`
  - `POST /v1/chat/completions`（流式 SSE / 非流式 / 图片 base64 / `reasoning_content`）
  - **工具调用**：`tools`、`tool_choice`、`tool_calls`、`tool_result` 双向映射
  - `GET /v1/quota`：只读额度查询（今日已用比例、重置时间、tokens、并发槽）
- **控制面板小软件**（`fcproxy_app.py`，桌面快捷方式「FreeCode Proxy」）：
  - 显示环境检测结果（freecode 目录/版本、是否运行、补丁是否安装）
  - 实时额度（今日已用 %、进度条、重置时间、tokens、并发槽、账号）
  - 按钮：启动 freecode、刷新、复制接入参数、安装/修复补丁、卸载补丁
  - 每 30 秒自动刷新
- **一键安装 / 干净卸载**：修改的是 freecode 的 `app.asar` 与 Electron fuses，卸载可从 `backup/` 完整还原
- **零第三方 Python 依赖**（只用标准库）

## 工作原理

freecode 桌面版（Electron + 内嵌 opencode 引擎）的免费额度有以下限制：

| 项 | 说明 |
|---|---|
| 鉴权 | OAuth 2.0 Device Code + **DPoP**（ES256）。`access_token` 与刷新用的 DPoP 私钥（`dpopPrivateJwk`）保存在 `%USERPROFILE%\.freecode\native\desktop\session.json`，由 Electron `safeStorage`（DPAPI）加密 |
| 刷新 | `POST https://auth.freecode.sh/api/auth/oauth2/token`（`grant_type=refresh_token`、`client_id=freecode-cli`），轮换后的 refresh_token 需写回 session.json |
| 推理 | `POST https://api.freecode.sh/api/workspace/inference/v1/messages`，Anthropic Messages 格式，需要一整套 `x-freecode-*` 请求头（`x-freecode-surface: desktop`、`x-freecode-machine-identity`、`x-freecode-installation`、`x-freecode-resumable`、`x-freecode-account-turn` 等） |
| 客户端校验 | 服务端对非桌面客户端返回 `403 desktop_client_required`：从外部进程直接发请求，即使头部一致也会被拒。**因此反代必须运行在 Electron 主进程内**，用主进程的 `fetch`（undici）发上游请求 |
| 额度槽 | 每次请求带 `x-freecode-account-turn`（UUID），结束后必须调 `POST /api/workspace/account-slots/turn {turn, action:"release"}` 释放并发槽 |
| 上游响应 | 带 `x-freecode-inference-progress: 1` 时响应是 NDJSON 进度包装（`{"queued":false}` / `{"status":200,"headers":[...]}` 之后才是真正的 Anthropic 响应） |

本项目的做法：

1. `install.py` 解包 freecode 的 `resources/app.asar`，把 `freecode_proxy.js` 作为 `desktop/hook-v4-proxy.cjs` 注入，并在 `desktop/boot.cjs` 顶部 `require` 它，再重新打包；同时关闭 `freecode.exe` 的两个 Electron fuse（`EnableEmbeddedAsarIntegrityValidation`、`OnlyLoadAppFromAsar`）。
2. freecode 启动时，hook 在主进程内运行：
   - 用 `electron.safeStorage.decryptString` 解密 `session.json` 拿到 refresh_token + DPoP 私钥，自动维护 access_token 并写回轮换后的 refresh_token
   - 监听本地端口（默认 5218，被占用时自动尝试下一个端口并写入 `logs/runtime.json`）
   - 通过 `diagnostics_channel` 监听 freecode 自身的出站请求，**自动捕获** `x-freecode-machine-identity` / `x-freecode-installation` 写入 `headers-template.json`（不需要手动抓包，也不需要仓库里带任何机器数据）
   - OpenAI ↔ Anthropic 协议转换、SSE 流式转换、工具调用映射、slot 释放
3. 客户端把本地端口当作普通 OpenAI 接口使用。

## 本机环境自动检测（每个用户各自生成）

安装时 `install.py` 会：

| 项 | 做法 |
|---|---|
| freecode 安装目录 | 自动查找 `%LOCALAPPDATA%\Programs\freecode`、`C:\Program Files\freecode`、注册表卸载项；找不到时可手动传入 `python install.py <目录>` |
| freecode / engine 版本 | 从 `resources/app.asar` 的 `package.json` 与 `resources/engine/version.json` 读取，写入 `config.json`；hook 请求头里的版本号随之变化 |
| 本地 API Key | 每次安装生成 **随机 Key**（`fc-<32位hex>`）写入 `config.json`，hook 校验的就是它；WorkBuddy/DSH 配置自动使用同一个 Key |
| 监听端口 | 默认 5218，存 `config.json` 的 `port`；被占用时 hook 自动顺延并写 `logs/runtime.json`，所有查询脚本自动读取实际端口 |
| 机器指纹/安装 ID | 运行时从 freecode 自己的出站请求自动捕获，存 `headers-template.json`（已 gitignore） |
| 账号凭据 | 不落盘任何额外凭据；hook 运行时用 `safeStorage` 解密 freecode 自己的 `session.json` |

也就是说：**仓库里没有任何本机专属值**，其他人 clone 后直接跑 `python install.py` 即可按他自己的环境/账户工作。

## 要求

- Windows 10/11 x64（当前仅适配 Windows 版 freecode 桌面客户端）
- Python 3.9+（只用标准库；tkinter 用于控制面板，官方 Python 自带）
- freecode 桌面版（本机验证版本 `0.1.0-rc.2044`，通过 OAuth 登录）

## 快速开始

```powershell
cd <本仓库目录>
python install.py
```

安装器会：
- 检测本机 freecode 并写入 `config.json`（随机 Key、端口、版本）
- 备份原始 `app.asar`、`freecode.exe` 到 `backup/`
- 注入 hook 并 patch fuses
- 自动配置 **WorkBuddy** 和 **DeepSeek Harness**（使用生成的随机 Key）
- 创建桌面快捷方式 **FreeCode Proxy**（控制面板 / 额度窗）

完成后**启动 freecode 桌面版并保持登录、保持运行**。之后双击桌面 **FreeCode Proxy** 就能打开控制面板看状态与额度、启动 freecode、一键复制接入参数。

验证（可选）：

```powershell
python test_client.py     # /v1/models + 非流式 + 流式
python test_tools.py      # 工具调用（非流式/流式/tool_result 回传）
python quota.py           # 查看额度
```

### 客户端配置参数（以 `config.json` 为准）

| 项 | 值 |
|---|---|
| Base URL | `http://127.0.0.1:<port>/v1`（默认 `5218`；以 `config.json` 的 `port` 为准） |
| API Key | `config.json` 里的 `api_key`（安装时随机生成；控制面板「复制接入参数」可一键复制） |
| Model | `freecode-free`（别名 `free`） |

## 接入各客户端

### WorkBuddy（自动）

`install.py` 会在 `%USERPROFILE%\.workbuddy\models.json` 追加/更新：

```json
{
  "id": "freecode-free",
  "name": "FreeCode DeepSeek 4.1 Flash (free)",
  "vendor": "Custom",
  "url": "http://127.0.0.1:5218/v1",
  "apiKey": "config.json 里的 api_key",
  "supportsToolCall": true,
  "supportsImages": true,
  "supportsReasoning": true,
  "useCustomProtocol": false
}
```

重启 WorkBuddy（或刷新模型列表）→ 选择 **FreeCode DeepSeek 4.1 Flash (free)** 即可，工具调用、改代码均可使用。

### DeepSeek Harness（DSH，自动）

`install.py` 会修改：

- `%USERPROFILE%\.dsh\profiles\desktop\cordis.patch.yml`：若 `@deepseek-ai/dsh-llm-pi-ai` 的 `providers` 为空字典 `{}`，则展开加入 `freecode-proxy`（`api: openai-completions`、`baseURL: http://127.0.0.1:5218/v1`、模型 `freecode-free`，context 200000、maxTokens 32768、支持图片）
- `%USERPROFILE%\.dsh\.credentials.yaml` 的 `refs` 写入/更新 `FREECODE_PROXY_API_KEY: config.json 里的 api_key`

若 DSH 正在运行，等热重载或重启 DSH 后在模型选择里找 **FreeCode Proxy → freecode-free**。

> 若你的 DSH 里 `llm-pi-ai` 的 `providers` 不是 `{}`（已有其它 provider），脚本会跳过并提示，此时把下面这段手动合并进 providers 字典即可（`baseURL` 的端口改成你 `config.json` 的端口）：
> ```yaml
> - id: llm-pi-ai
>   name: "@deepseek-ai/dsh-llm-pi-ai"
>   config:
>     providers:
>       freecode-proxy:
>         displayName: FreeCode Proxy
>         apiKeyEnv: FREECODE_PROXY_API_KEY
>         api: openai-completions
>         baseURL: http://127.0.0.1:5218/v1
>         defaultContextWindow: 200000
>         defaultMaxTokens: 32768
>         defaultInput: [text, image]
>         models:
>           - id: freecode-free
>             name: FreeCode DeepSeek 4.1 Flash (free)
>             contextWindow: 200000
>             maxTokens: 32768
>             input: [text, image]
>             reasoningEfforts: false
> ```

### Trae CN（手动添加一次）

Trae CN 支持 `Custom(OpenAI Compatible)` 自定义模型，但添加操作走 Trae 云端接口，本工具不做脚本化，请在 Trae 界面里添加：

1. 启动 freecode（保证本地端口在监听；在控制面板能看到 Base URL 和 Key）
2. 打开 Trae CN → 设置（右上角齿轮）→ **模型** → **添加模型**
3. 模型提供商选 **自定义(OpenAI Compatible) / Custom(OpenAI Compatible)**
4. 填写（**Key 用你 `config.json` 里的 `api_key`，不是固定值**）：
   - **Base URL / API 地址**：`http://127.0.0.1:5218/v1`（如果界面要求填完整 URL，就填 `http://127.0.0.1:5218/v1/chat/completions`，两种都能用）
   - **API Key**：`config.json` 里的 `api_key`（在桌面「FreeCode Proxy」里点「复制接入参数」复制）
   - **模型名称（Model）**：`freecode-free`
   - **显示名称**：FreeCode DeepSeek 4.1 Flash 等任意
   - 上下文/输入长度：200000；输出长度：32768（可选）
   - 图片输入：支持；推理参数保持默认或关闭均可
5. 保存后在 Trae 的模型下拉里选择该模型即可。

> 卸载时在 Trae 设置里删掉这个自定义模型即可。

### 其它客户端

任何支持“OpenAI 兼容 / 自定义 Base URL”的客户端，填上附表三项即可（Key 看 `config.json` 或控制面板）。若客户端要求完整路径，填 `http://127.0.0.1:<port>/v1/chat/completions`。

## 控制面板 / 额度查看

- **桌面快捷方式「FreeCode Proxy」** → `fcproxy_app.py`：一个窗口搞定状态、额度、启动、复制接入参数、安装/修复、卸载
- **命令行**：`python quota.py` / `python quota_gui.py`
- **HTTP**：`GET http://127.0.0.1:<port>/v1/quota`（带 `Authorization: Bearer <api_key>`）
  返回 `usage.usage.today.usedRatio`、`resetsAt`（UTC）、`usage.usage.totals`、`accountSlotStatus`、`fundedModels` 等；只读转发，不消耗额度。

## 目录结构

| 文件 | 说明 |
|---|---|
| `freecode_proxy.js` | 核心。注入 freecode 主进程的反代实现（解密凭据、DPoP、本地 HTTP 服务、协议/SSE/工具调用转换、slot 释放、头模板自动捕获、端口/Key/版本读取 config.json） |
| `install.py` | 安装器（自动检测环境、生成 config.json、备份、注入 asar、patch fuses、创建快捷方式、调用 integrations） |
| `uninstall.py` | 卸载器（恢复 freecode 原始文件，清理 WorkBuddy/DSH 里的条目） |
| `integrations.py` | WorkBuddy / DSH 配置读写 |
| `fcproxy_app.py` | 控制面板小软件（状态 + 额度 + 操作按钮） |
| `quota_gui.py` / `quota.py` | 轻量额度悬浮窗 / 命令行查询 |
| `proxy_config.py` | 共享配置（config.json / runtime.json 读取） |
| `docs/TECH_BREAKTHROUGH.md` | 本次逆向与反代的技术复盘（踩坑记录 + 类似项目 checklist） |
| `test_client.py` / `test_tools.py` | 冒烟测试 / 工具调用测试 |
| `start_freecode.cmd` | 启动 freecode 的小脚本 |
| `config.json` | 安装时生成：port、api_key、freecode_dir、版本（**已 gitignore**） |
| `headers-template.json` | 运行时自动捕获的本机请求头模板（**已 gitignore**） |
| `backup/` | 原始 `app.asar`、`freecode.exe` 及客户端配置备份（**已 gitignore**） |
| `logs/` | 运行日志与 `runtime.json`（**已 gitignore**） |

## 重新安装 / freecode 更新后

freecode 小版本更新后：完全退出 freecode → 再跑一次 `python install.py`（或控制面板点「安装 / 修复补丁」）→ 启动 freecode。

安装器会自动识别“当前 app.asar 是未注入的官方新版”并用它刷新 `backup/`，重新读取新版本号写入 `config.json`，重新注入 hook 和 patch fuses；若新版改了登录/推理协议、必需请求头或 `desktop/boot.cjs` 入口结构，hook 会失效（日志里会有报错或上游返回 `desktop_client_required`），需要重新分析更新 `freecode_proxy.js`。

> 端口被其它程序占用时，hook 会改用下一个端口并在 `logs/runtime.json` 记录；此时请在 `config.json` 改一个空闲 `port` 后重跑 `install.py`（会同步更新 WorkBuddy/DSH 的地址）。

## 卸载

```powershell
# 先完全退出 freecode（含托盘）
python uninstall.py
```

或打开控制面板点「卸载补丁」。会：
- 用 `backup/app.asar`、`backup/freecode.exe` 恢复 freecode 原始文件
- 从 WorkBuddy `models.json` 移除 `freecode-free` 项
- 从 DSH `cordis.patch.yml` 移除 `freecode-proxy` provider，并从 `.credentials.yaml` 移除 `FREECODE_PROXY_API_KEY`
- 恢复被改名的 `resources/app`（如有）
- 提示在 Trae CN 界面里手动删除自定义模型（如添加过）

之后 `backup/`、`logs/`、`config.json`、`headers-template.json` 都可以直接删除；整个项目目录可删。桌面快捷方式「FreeCode Proxy」可手动删。

## 安全与隐私

- 本地服务只监听 `127.0.0.1`，并校验随机生成的 `api_key`（不在仓库里写死）。
- 不额外保存你的账号密码/令牌：hook 读取的是 freecode 自己由 `safeStorage` 加密的 `session.json`；刷新后的 refresh_token 会写回该文件。
- `config.json`（含本地 Key）、`headers-template.json`（本机指纹）、`backup/`、`logs/` 已在 `.gitignore` 中排除，不要提交到公开仓库。
- 项目仅用于个人学习研究；请遵守相关服务条款。

## 已知限制

- 必须保持 freecode 桌面版运行并处于登录状态；freecode 退出则本地端口消失。
- 免费额度受官方限制：并发槽（`accountSlotStatus.limit`）、每日用量上限、账号并发 busy 等；`model_account_concurrency_limited` 时等几秒重试（hook 每次请求结束会主动 release slot）。
- 上游是 Anthropic Messages 协议，已映射常用字段（文本、图片 base64、tools/tool_calls/tool_result、thinking/reasoning_content）；Anthropic 独有的 `cache_control`、`thinking.budget_tokens`、`top_k` 等未做透传。
- 仅支持 Chat Completions（`*/chat/completions`）与 `*/models`；不支持 `/responses`、`/embeddings` 等接口。
- 上游模型名固定映射为 `freecode/free`；请求里的 `model` 字段只作为回显，不影响路由。
- 仅适配 Windows 版 freecode（Electron fuses 位置、safeStorage、安装目录）；macOS/Linux 需要另行适配。

## License

MIT
