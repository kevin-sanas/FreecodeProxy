# FreeCode Proxy

> 把 **freecode 桌面版**每天免费的 DeepSeek 4.1 Flash 额度，变成你电脑上的 **OpenAI 兼容 API**，供 WorkBuddy、Trae CN、DeepSeek Harness、Codex、Grok Build 等客户端使用。

![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6)
![python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![license](https://img.shields.io/badge/license-MIT-16a34a)

## ⚠️ 严肃使用声明（务必先读）

**FreeCode Proxy 是非官方第三方工具，与 freecode 官方没有关联、授权或背书。使用本工具可能违反 freecode 的服务条款，并可能导致限流、并发槽受限、设备被撤销登录、账号被限制甚至永久封禁。是否使用、由此产生的一切后果由使用者自行承担。**

- **已知真实事故**：2026-12-31，本项目旧版（1.2.0 及更早）hook 会自行调用刷新接口并回写 `session.json`，与 freecode App 争用一次性 refresh token；日志出现 `invalid refresh token / invalid_grant`，原 GitHub 账号随后在网页端也无法完成登录。截至本声明写入时，该账号仍未恢复，需要 freecode 官方处理。
- **1.3.0 的防护不是安全保证**：只读借用 App token、串行并发、限速、429 全局冷却和关闭自动重试，只能降低再次触发刷新重放/突发限流的概率，**不能保证任何账号不被限流、不被撤销设备或不被封禁**。
- **不要用来规避官方风控**：不要通过换账号、轮换代理、伪造设备标识等方式规避限制或继续滥用；更换 Google 账号登录也不代表旧账号的处罚会被清除，更不代表新账号不会再次被风控。
- **出现异常立即停用**：一旦看到官方警告、`device_revoked`、`invalid_grant`、反复 429、登录异常或账号受限，应立即退出并停止注入 hook，通过 freecode 官方支持渠道处理，不要反复重试登录或自动重放请求。
- **仅供个人学习研究，不用于商业服务、对外出租/共享额度或高频自动化**。请遵守 freecode 服务条款；官方规则与风控策略优先于本项目的任何设计。
- 账号被撤销、封禁或官方 API/认证协议变化造成的损失与不可用，本项目不提供恢复保证；应用备份只用于还原官方程序文件，不能恢复被服务端撤销的账号或登录状态。

---

## ✨ 它能做什么

- **本地 OpenAI 接口**：`/v1/models`、`/v1/chat/completions`、`/v1/responses`（OpenAI Responses API，Codex 用）、`/v1/quota`
- **Chat Completions**：流式 SSE、非流式、图片、`reasoning_content`
- **Responses API**（1.2.0 新增）：非流式 + SSE 流式（`response.created` / `output_text.delta` / `function_call_arguments.delta` / `response.completed` 等事件）、`instructions`、function 工具与 Codex 的 custom（自由文本）工具调用及回程
- **风控防护**（1.3.0 新增）：反代不再独立刷新 freecode 的 refresh token，只借用 App 自己的 access token；推理请求串行排队、限速、全局 429 冷却，默认关闭自动重试
- **上下文保护**（1.4.0 新增）：估算达到 200k tokens 仅软警告；达到约 400k（2 倍）自动本地裁剪最旧对话至约 180k，不调用模型、不增加上游请求
- **支持工具调用**：`tools` / `tool_choice` / `tool_calls` / `tool_result` 全链路映射，可直接在客户端里改代码
- **控制面板**：查看免费额度（百分比、重置时间、tokens、并发槽）、启动 freecode、一键复制接入参数、安装/修复/卸载补丁
- **自动接入**：WorkBuddy、DeepSeek Harness 自动配置；Codex、Grok Build 提供一键配置/还原脚本；Trae CN 手动添加一次
- **每人独立配置**：自动检测你的 freecode 目录/版本，随机生成 API Key 和端口，仓库里不含任何个人数据
- **干净可还原**：补丁只改 freecode 的 asar 和 fuses，卸载时从备份恢复原版

## 📥 下载（普通用户看这里）

| 文件 | 说明 |
|---|---|
| **[FreeCodeProxy-Setup.exe](https://github.com/kevin-sanas/FreecodeProxy/releases/latest/download/FreeCodeProxy-Setup.exe)** | **推荐**：单文件安装包，约 23 MB，不需要 Python，不需要解压 |
| [FreeCodeProxy-win-x64.zip](https://github.com/kevin-sanas/FreecodeProxy/releases/latest/download/FreeCodeProxy-win-x64.zip) | 免安装便携版，解压即用 |
| 源码 | 本仓库，`Code → Download ZIP` 或 `git clone` |

## 🚀 快速开始（3 步）

1. **双击 `FreeCodeProxy-Setup.exe` 安装**（默认装到 `%LOCALAPPDATA%\Programs\FreeCodeProxy`），自动创建桌面/开始菜单快捷方式并打开控制面板
2. **先完全退出 freecode**（含托盘）→ 控制面板点 **「安装 / 修复补丁」** → 点 **「启动 freecode」** 并登录
3. 控制面板点 **「刷新额度」**，能看到百分比和账号就说明成功了

> 之后保持 freecode 运行即可。在控制面板点「复制接入参数」就能拿到当前 Base URL / API Key / 模型名。

## 🔄 软件内更新

- 控制面板点 **「检查更新」**；每次启动 3 秒后也会自动检查一次 GitHub 上的最新版本
- **反代补丁更新**（`freecode_proxy.js`）：提示确认后自动下载、把旧补丁备份到 `backup/hook-backups/`、关闭 freecode、用新补丁重新注入 asar、再自动启动 freecode —— 以后遇到协议/限流修复，点一次就行，不需要重新下载安装包
- **主程序更新**：若有新版本会提示打开 GitHub Releases 下载新的 `FreeCodeProxy-Setup.exe`，退出本软件后运行安装包覆盖安装即可（配置保留）
- 更新源：仓库 `main` 分支的 `version.json` + `freecode_proxy.js`（优先用 GitHub API contents 实时读取，失败自动回退 raw.githubusercontent.com）
- 只从本仓库拉取更新，不需要也不会上传任何本机信息

## 🔌 接入客户端

| 客户端 | 需要做什么 | 怎么选模型 |
|---|---|---|
| **WorkBuddy** | 安装时已自动配置 | 模型列表 → `FreeCode DeepSeek 4.1 Flash (free)` |
| **DeepSeek Harness** | 安装时已自动配置；重启一次 DSH 或等热重载 | 模型选择 → `FreeCode Proxy → freecode-free` |
| **Trae CN** | 在 Trae 设置里手动添加一次（见下） | 选刚添加的自定义模型 |
| **Codex** | 运行 `python integrations.py codex`（写入 `~/.codex/config.toml`，使用 `/v1/responses`） | 默认模型变为 `freecode-free` |
| **Grok Build** | 运行 `python integrations.py grokbuild`（写入 BYOK），再在应用设置里启用并勾选模型 | 勾选本次启用的 BYOK 模型 |

**通用接入参数**（任何支持 OpenAI 兼容 / 自定义 Base URL 的客户端都行）：

| 项 | 值 |
|---|---|
| Base URL | `http://127.0.0.1:5218/v1`（默认端口 5218；以面板显示或 `config.json` 的 `port` 为准） |
| API Key | 每台机器随机生成，用控制面板「复制接入参数」复制（或看 `config.json` 的 `api_key`） |
| Model | `freecode-free`（别名 `free`） |

### Trae CN 手动添加步骤

1. Trae CN → 设置（右上角齿轮）→ **模型** → **添加模型**
2. 模型提供商选 **自定义(OpenAI Compatible) / Custom(OpenAI Compatible)**
3. 填写：
   - **Base URL**：`http://127.0.0.1:5218/v1`（如果界面要求完整 URL，就填 `http://127.0.0.1:5218/v1/chat/completions`）
   - **API Key**：从控制面板「复制接入参数」或「API Key」复制
   - **模型名（Model）**：`freecode-free`
   - **显示名称**：随意（如 `FreeCode DeepSeek 4.1 Flash`）
   - 上下文 200000 / 输出 32768（可选）；图片输入选支持
4. 保存后在 Trae 的模型下拉里选它

> DSH 若原本已有其它 provider（`providers` 不是空字典），安装脚本会跳过并提示，按 `integrations.py` 里的 `DSH_PROVIDER_BLOCK` 手动合并即可。

### Codex 接入（Responses API）

Codex 的 `wire_api` 使用 `responses`，对应本代理新增的 `POST /v1/responses`。一条命令写入（会先备份到 `backup/integrations/`，并记录原有默认模型/提供商）：

```powershell
python integrations.py codex
```

等价的手动配置（`~/.codex/config.toml`，顶层键必须放在第一个 `[table]` 之前；Key 换成面板里的本机 Key）：

```toml
model = "freecode-free"
model_provider = "freecode-proxy"

[model_providers.freecode-proxy]
name = "FreeCode Proxy"
base_url = "http://127.0.0.1:5218/v1"
wire_api = "responses"
http_headers = { "Authorization" = "Bearer <你的本机 api_key>" }
```

配置后重启 Codex。模型名在代理层被忽略并统一转发到 `freecode/free`，所以填 `freecode-free` 即可。还原：

```powershell
python integrations.py codex-remove
```

### Grok Build 接入（BYOK，Chat Completions）

本机的 Grok Build 是 Cursor 分支，BYOK 配置位于 `~/.grok/build-desktop/byok.json`，开启后请求 `${openAIBaseUrl}/chat/completions`，与现有 Chat Completions 链路完全兼容。一条命令写入：

```powershell
python integrations.py grokbuild
```

它会备份原值，并写入 `openAIKey`（本机 Key）、`openAIBaseUrl`（`http://127.0.0.1:5218/v1`）、`useOpenAIKey: true`，其余字段不变。之后还需在 Grok Build 的模型/设置界面里启用 BYOK（OpenAI Key）并勾选要使用的模型，然后重启应用——这一步由客户端界面控制，脚本不改动。还原：

```powershell
python integrations.py grokbuild-remove
```

### Antigravity 说明

本机安装的 Antigravity 2.37.0（Google 的 Electron IDE + `language_server.exe`）没有面向用户的“自定义 OpenAI 兼容 Base URL / BYOK Provider”设置，模型请求与它的账号和后端绑定。因此仅靠修改本反向代理无法让 Antigravity 直接接入；本版本不提供 Antigravity 的配置脚本，也不修改其安装文件。若后续版本开放自定义 Provider，按通用 Base URL / Key / 模型名填写即可。

## 🛡️ 风控防护（v1.3.0）

> 重要：freecode 的 refresh token 是一次性轮换的。此前 hook 自己会刷新并回写 `session.json`，若同时与 freecode App 的刷新撞在一起，同一个 refresh token 可能被提交两次，触发服务端重放检测并撤销设备。**1.3.0 已移除这条路径。已失效的账号/设备登录仍需 freecode 官方恢复；本更新只防止后续再次发生，不绕过官方风控。**

### 1. 凭证只读借用（不再抢刷新）

- hook 不再调用 `auth.freecode.sh/api/auth/oauth2/token`，也不再写 `session.json`；`refreshToken` 不会被反代使用或保存到反代内存状态。
- 只从 freecode App 自己的出站请求头中捕获 `Authorization: DPoP <access_token>`，仅保存在内存；不写日志、不落盘。
- 同一个 access token 被重复观察到不会延长有效期；上游返回 401 时立即丢弃并加入失效记录，旧 token 即使被重发也不会被重新捕获。
- access token 过期后反代最多等 6 秒让 App 自己产生新 token；若没有，接口返回 `503` 和 `token_unavailable`。此时打开/操作一下 freecode App（或重启 App 让它自行刷新）后再重试即可，反代不会主动刷新。

### 2. 请求调度保护

所有 `/v1/chat/completions` 和 `/v1/responses` 推理共用同一个本地闸门：

| `config.json` 字段 | 默认 | 可调范围 | 作用 |
|---|---|---|---|
| `max_concurrent_requests` | `1` | 1–8 | 同时发往上游的推理请求数，默认完全串行 |
| `min_request_interval_ms` | `1200` | 0–60000 | 两次上游推理的最小启动间隔 |
| `max_requests_per_minute` | `30` | 0–600 | 本地滚动 1 分钟窗口上限；`0` 关闭 |
| `max_queue_length` | `8` | 1–100 | 等待队列上限，满了立即返回 `429` / `proxy_queue_full`，不无限堆积 |
| `retry_after_buffer_ms` | `2000` | 0–120000 | 上游给出 `Retry-After` 后额外多等的缓冲时间 |
| `max_429_retries` | `0` | 0–3 | 遇到 429 时自动重试次数；默认关闭，交给客户端稍后重试 |
| `rate_window_ms` | `60000` | 1000–3600000 | 每分钟窗口的滑动长度（一般不用改） |
| `token_wait_ms` | `6000` | 0–10000 | 等待 App 产生 access token 的最长毫秒数 |

这些字段都是可选的，不写就用默认值；修改后需要重启 freecode（或重新注入补丁并启动）生效。

### 3. 429 全局冷却

- 任何流式或非流式请求收到上游 429 / 限流错误，都会记录一个所有后续请求共享的 `cooldownUntil = now + Retry-After + retry_after_buffer_ms`。
- 冷却期间队列不派发新的推理请求；即使客户端或代理内部产生重试，也不会绕过冷却直接重发。
- 默认 `max_429_retries=0`：把上游错误如实返回给客户端，不再自动等待重试最多 2 次，避免多个客户端叠加放大成重试风暴。确有需要可显式设为 1–3。

### 4. 边界

- 反代只做本地保护闸，不能保证 freecode 官方不会限流或风控；遇到官方警告、账号异常或 `device_revoked` 应立即停用反代并通过官方渠道处理。
- 1.3.0 没有在已拉黑/撤销的账号上做真实恢复验证（本机账号当前仍处于官方登录失败状态）；离线单元测试验证了“无刷新调用、同 token 不续期、401 丢弃旧 token、并发/间隔/RPM/冷却/队列上限”。

## 🧹 上下文保护（v1.4.0）

> 这层保护不会扩展模型窗口。200k 仍是保守的客户端配置；`context_compact_tokens` 是“本地先裁剪再发给上游”的触发线，不是让模型真正接受 400k。WorkBuddy 如果按 200k 配置，通常仍会先由 WorkBuddy 自己压缩；代理侧自动裁剪是防止某些客户端忽略窗口限制或异常堆积上下文时把超大请求发给上游的兜底。

### 规则

- **200k tokens 软警告**：估算达到 `context_soft_tokens`（默认 `200000`）但未达到压缩阈值时，只写本地日志，不修改、不截断对话。
- **400k tokens 自动裁剪**：估算达到 `context_compact_tokens`（默认 `400000`，约 200k 的 2 倍）时，保留系统/开发者指令、最新完整对话组，从最旧的对话组开始整组丢弃，直到估算降到 `context_target_tokens`（默认 `180000`）附近。
- **工具调用完整性**：`assistant.tool_calls` 与紧随其后的 `tool` 结果作为同一个组，要么一起保留，要么一起裁掉；不会留下孤立 `tool_result` 或悬空 `tool_call_id`。
- **不叫模型做摘要**：裁剪完全在本地完成，不发送额外 summarization 请求，不额外消耗额度，也不增加上游请求次数，避免把“压缩上下文”变成新的风控触发源。
- **裁剪说明**：发生裁剪时会插入一条 system 说明，告知模型较早历史已在本地省略；如果重要细节缺失应请用户重述。
- **无法安全裁剪时拒绝**：如果最新当前消息或工具结果本身就超过压缩阈值，无法在不丢当前任务的前提下裁剪，返回 `413 context_too_large`，不把超大请求发给上游；此时请新建对话或缩短当前消息。
- **仅作用于本次上游请求**：裁剪不会改写 WorkBuddy 本地保存的历史；之后每次超阈值请求都会按同一规则重新裁剪。

### 配置（`config.json`，可选）

| 字段 | 默认 | 可调范围 | 说明 |
|---|---|---|---|
| `context_soft_tokens` | `200000` | 1000–10000000 | 只记录软警告的阈值，不裁剪 |
| `context_compact_tokens` | `400000` | 2000–10000000 | 达到后触发自动裁剪；若小于等于目标值会被自动抬高 |
| `context_target_tokens` | `180000` | 1000–10000000 | 裁剪后希望降到的大致预算 |
| `context_warn_interval_ms` | `60000` | 0–3600000 | 软警告日志的最小间隔，避免每个请求都刷日志 |

**注意**：token 数是本地启发式估算（ASCII 约 4 字符/token、中文约 1 字符/token，再加 10% 保守余量，并计入系统提示、工具定义和工具结果），不是 freecode 官方 tokenizer 的精确计数；实际边界以官方服务端为准。这是安全兜底，不是提高模型上下文能力的开关。

## 🖥️ 控制面板

双击桌面 **FreeCode Proxy** 打开：

- **环境状态**：freecode 版本、目录、是否运行、补丁是否已注入
- **今日额度**：已用百分比 + 进度条（绿/橙/红）、重置时间（北京时间）、tokens/消息数、并发槽、账号
- **接入参数**：Base URL / API Key（默认打码，可显示）/ Model，每个都能单独复制
- **操作按钮**：启动 freecode、刷新额度、复制接入参数、安装/修复补丁、卸载补丁、打开日志
- 每 30 秒自动刷新；额度查询只读，不消耗额度

命令行也能看额度：`python quota.py`（源码方式运行时）。

## 🛠️ 从源码运行（开发者）

要求：Windows 10/11 x64、官方 freecode 桌面版、Python 3.9+（只用标准库，无需 pip 安装依赖）。

```powershell
git clone https://github.com/kevin-sanas/FreecodeProxy.git
cd FreecodeProxy
python install.py
```

`install.py` 会：检测 freecode 目录和版本 → 生成 `config.json`（端口、随机 Key）→ 备份原版文件到 `backup/` → 注入 hook 并 patch fuses → 自动配置 WorkBuddy / DSH → 创建「FreeCode Proxy」桌面快捷方式。

自检（需 freecode 已启动，且已重新打入当前 `freecode_proxy.js`）：

```powershell
python test_client.py    # /v1/models + 非流式 + 流式
python test_tools.py     # 工具调用（非流式 / 流式 / tool_result 回传）
python test_responses_client.py  # /v1/responses 非流式、流式、工具调用
node test_responses_adapter.js   # 离线：Responses 请求/响应/流式事件转换单元测试
node test_guard_adapter.js       # 离线：只读 token 借用与并发/限速/冷却防护测试
node test_context_guard.js       # 离线：上下文估算、软警报、自动裁剪、工具对保留、413 拒绝测试
```

> **让改动生效**：反代代码运行在 freecode 主进程里（`freecode_proxy.js` 被注入 `app.asar`）。更新源码后，需要先完全退出 freecode，再在控制面板点「安装 / 修复补丁」或重新运行 `python install.py`，新 hook 才会被注入并随 freecode 启动；仅修改源码不会热更新正在运行的进程。

## ❓ 常见问题

**Q：一定要开着 freecode 吗？**
是。反代运行在 freecode 主进程里，所以必须保持 freecode 运行且已登录；退出 freecode 本地接口就不可用。

**Q：freecode 更新后还能用吗？**
小版本更新：退出 freecode → 控制面板点「安装 / 修复补丁」（或重新 `python install.py`）→ 启动 freecode。会自动适配新版本并刷新备份。若官方大改了登录/推理协议，需要更新 `freecode_proxy.js`（原理见 [原理与补丁说明](docs/TECH_BREAKTHROUGH.md)）。

**Q：提示端口被占用怎么办？**
默认 5218。被占用时 hook 会自动换下一个端口并写入 `logs/runtime.json`；为了让客户端连上，建议在 `config.json` 改一个空闲 `port`，再重跑一次安装（会同步更新 WorkBuddy/DSH 配置）。

**Q：面板显示读取失败 / 401？**
先确认 freecode 正在运行且补丁已安装，然后点「刷新额度」；仍有问题点「打开日志」看 `logs/proxy.log`。

**Q：额度查询会消耗额度吗？**
不会，`/v1/quota` 是只读查询。对话才会使用免费额度，并受官方并发/每日上限限制。

**Q：怎么卸载？**
控制面板点「卸载补丁」（或 `python uninstall.py`）即可恢复 freecode 原版，并移除 WorkBuddy / DSH 里添加的配置。Trae CN 的自定义模型在 Trae 设置里手动删掉。之后删除本软件目录和快捷方式即可。

## 📁 项目结构

| 路径 | 作用 |
|---|---|
| `freecode_proxy.js` | 核心：注入 freecode 主进程的反代（凭据/DPoP、本地 HTTP、协议转换、工具调用、slot 释放、自动捕获机器头） |
| `fcproxy_app.py` | 控制面板 / 额度窗（桌面快捷方式入口） |
| `install.py` / `uninstall.py` | 一键安装 / 干净卸载 |
| `integrations.py` | WorkBuddy / DeepSeek Harness 配置读写 |
| `proxy_config.py` | 共享配置（`config.json` / `logs/runtime.json`） |
| `quota.py` / `quota_gui.py` | 命令行额度 / 轻量悬浮窗 |
| `test_client.py` / `test_tools.py` | 冒烟测试 / 工具调用测试 |
| `test_responses_client.py` / `test_responses_adapter.js` | Responses API 在线冒烟测试 / 离线转换单元测试 |
| `test_guard_adapter.js` | 凭证只读借用、并发闸门、最小间隔、RPM、429 冷却、队列上限离线测试 |
| `test_context_guard.js` | 上下文 token 估算、软警报、2 倍自动裁剪、系统/最新消息/工具对保留、413 保护离线测试 |
| `packaging/installer_gui.py` | `FreeCodeProxy-Setup.exe` 安装程序源码 |
| `version.json` | 当前版本号与更新说明，控制面板「检查更新」读取它 |
| `docs/TECH_BREAKTHROUGH.md` | 简要说明：如何逆向 freecode、补丁怎么注入、上游协议要点与如何做新补丁 |

安装/运行后还会生成本机文件（均在 `.gitignore` 中，不会提交）：

```
config.json            端口、随机 API Key、freecode 路径与版本
headers-template.json  自动捕获的本机请求头
backup/                原版 freecode 文件与客户端配置备份
logs/                  运行日志、runtime.json
```

## 🔒 隐私与安全

- 本地服务只监听 `127.0.0.1`，并校验随机生成的 API Key
- 不额外保存账号凭据：直接使用 freecode 自己 `safeStorage` 加密的登录状态
- 开源仓库不含任何机器/账号信息，每个用户安装时各自生成

## ⚠️ 已知限制

- 仅支持 Windows x64 + 官方 Windows 版 freecode（当前适配 `0.1.0-rc.2044`）
- 支持 Chat Completions（`*/chat/completions`）、Responses（`*/responses`）与 `*/models`；不支持 `/embeddings`
- Responses 仅覆盖 Codex 需要的子集：`instructions`、`input`（message / function_call / custom_tool_call / function_call_output / custom_tool_call_output）、`tools`（function 与 custom）、`tool_choice`、`max_output_tokens`、`temperature`/`top_p`、流式与非流式。`reasoning` 条目不回传；内置宿主工具（`web_search`、`file_search`、`computer_use` 等）、`previous_response_id` / `store` 会话存储、`responses/{id}` 查询/取消未实现；`custom` 工具在内部被压成单字符串参数 `input` 的函数再还原
- 上游模型固定为 `freecode/free`（DeepSeek 4.1 Flash），不是真正的 Codex/Grok/Antigravity 模型；图片输入、工具调用受上游免费额度与并发槽限制
- 上游实际模型固定为 `freecode/free`；Anthropic 特有参数（`cache_control`、`top_k` 等）不做透传
- 1.3.0 的凭证借用依赖 freecode App 在启动/使用过程中自己发起带 DPoP token 的 API 请求；若 App 长时间空闲且 token 过期，反代会返回 `503 token_unavailable`，需打开/操作或重启 App，反代不会代替 App 刷新
- 这些防护只降低客户端侧触发限流/重放检测的风险，不改变 freecode 官方额度、并发和账号策略，也不保证账号不被官方风控
- 1.4.0 上下文裁剪是本地确定性旧历史裁剪，不是语义摘要；极长历史被裁剪后模型可能丢失早期细节，需要用户补充。估算值不是官方 tokenizer 的精确计数，默认只在约 400k 估算值才触发，不保证与上游实际拒绝点完全一致
- 免费额度受官方并发槽与每日上限限制；遇到 busy 稍等几秒重试

## 📄 License

MIT
