#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第三方客户端集成：WorkBuddy / DeepSeek Harness (DSH)

- WorkBuddy: 向 ~/.workbuddy/models.json 追加/移除 freecode-free 自定义模型项
- DSH: 向 ~/.dsh/profiles/desktop/cordis.patch.yml 的 llm-pi-ai provider 字典追加 freecode-proxy
       并向 ~/.dsh/.credentials.yaml 的 refs 追加 FREECODE_PROXY_API_KEY
- Trae CN: 自定义模型走 Trae 云端接口，无法安全脚本化，见 README 手动步骤
"""
import datetime
import json
import os
import re
import shutil
from pathlib import Path

import sys as _sys
HOME = Path.home()
if getattr(_sys, "frozen", False):
    ROOT = Path(_sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
INT_BACKUP = ROOT / "backup" / "integrations"

from proxy_config import get_api_key, load_config


def _base_url() -> str:
    cfg = load_config()
    return "http://127.0.0.1:%s/v1" % (int(cfg.get("port") or 5218))

WB_MODELS = HOME / ".workbuddy" / "models.json"
DSH_PATCH = HOME / ".dsh" / "profiles" / "desktop" / "cordis.patch.yml"
DSH_CRED = HOME / ".dsh" / ".credentials.yaml"


def _stamp() -> str:
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def _backup_once(path: Path, name: str):
    INT_BACKUP.mkdir(parents=True, exist_ok=True)
    dst = INT_BACKUP / name
    if not dst.exists() and path.exists():
        shutil.copy2(path, dst)


# --------------------------------------------------------------------------
# WorkBuddy
# --------------------------------------------------------------------------
def workbuddy_add() -> str:
    if not WB_MODELS.exists():
        return "WorkBuddy 配置不存在，跳过"
    try:
        arr = json.loads(WB_MODELS.read_text(encoding="utf-8"))
    except Exception as e:
        return f"WorkBuddy models.json 解析失败: {e}"
    if not isinstance(arr, list):
        return "WorkBuddy models.json 不是数组，跳过"
    _backup_once(WB_MODELS, "workbuddy-models.json.orig")
    entry = {
        "id": "freecode-free",
        "name": "FreeCode DeepSeek 4.1 Flash (free)",
        "vendor": "Custom",
        "url": _base_url(),
        "apiKey": get_api_key(),
        "supportsToolCall": True,
        "supportsImages": True,
        "supportsReasoning": True,
        "useCustomProtocol": False,
    }
    for i, x in enumerate(arr):
        if isinstance(x, dict) and x.get("id") == "freecode-free":
            arr[i] = entry
            WB_MODELS.write_text(json.dumps(arr, ensure_ascii=False, indent=2), encoding="utf-8")
            return "WorkBuddy 已存在 freecode-free，已更新字段"
    arr.append(entry)
    WB_MODELS.write_text(json.dumps(arr, ensure_ascii=False, indent=2), encoding="utf-8")
    return "WorkBuddy 已添加 freecode-free 模型项"


def workbuddy_remove() -> str:
    if not WB_MODELS.exists():
        return "WorkBuddy 配置不存在，跳过"
    try:
        arr = json.loads(WB_MODELS.read_text(encoding="utf-8"))
    except Exception as e:
        return f"WorkBuddy models.json 解析失败: {e}"
    if not isinstance(arr, list):
        return "WorkBuddy models.json 不是数组，跳过"
    new_arr = [x for x in arr if not (isinstance(x, dict) and x.get("id") == "freecode-free")]
    if len(new_arr) != len(arr):
        WB_MODELS.write_text(json.dumps(new_arr, ensure_ascii=False, indent=2), encoding="utf-8")
        return "WorkBuddy 已移除 freecode-free 模型项"
    return "WorkBuddy 无 freecode-free 模型项，跳过"


# --------------------------------------------------------------------------
# DeepSeek Harness (DSH)
# --------------------------------------------------------------------------
DSH_PROVIDER_BLOCK = """      freecode-proxy:
        displayName: FreeCode Proxy
        apiKeyEnv: FREECODE_PROXY_API_KEY
        api: openai-completions
        baseURL: http://127.0.0.1:5218/v1
        defaultContextWindow: 200000
        defaultMaxTokens: 32768
        defaultInput: [text, image]
        models:
          - id: freecode-free
            name: FreeCode DeepSeek 4.1 Flash (free)
            contextWindow: 200000
            maxTokens: 32768
            input: [text, image]
            reasoningEfforts: false
"""


def dsh_add() -> str:
    if not DSH_PATCH.exists():
        return "未找到 DSH desktop profile，跳过"
    msgs = []
    pat = DSH_PATCH.read_text(encoding="utf-8")
    if "freecode-proxy:" in pat:
        msgs.append("DSH 已存在 freecode-proxy provider")
    else:
        _backup_once(DSH_PATCH, "dsh-cordis.patch.yml.orig")
        m = re.search(r"(?m)^(\s*)providers:\s*\{\}\s*$", pat)
        if not m:
            return "DSH 的 llm-pi-ai providers 不是空字典，无法自动修改；请按 README 的 DSH 章节手动合并"
        indent = m.group(1)
        block = "\n".join((indent + "  " + ln[6:]) if ln.startswith("      ") else ln for ln in DSH_PROVIDER_BLOCK.splitlines())
        pat2 = pat[:m.start()] + indent + "providers:\n" + block + pat[m.end():]
        DSH_PATCH.write_text(pat2, encoding="utf-8", errors="strict")
        msgs.append("DSH 已添加 freecode-proxy provider")

    # credentials: ensure value matches current config (may rotate on reinstall)
    if DSH_CRED.exists():
        cs = DSH_CRED.read_text(encoding="utf-8")
        key = get_api_key()
        if "FREECODE_PROXY_API_KEY" in cs:
            cs2 = re.sub(r"(?m)^(\s*FREECODE_PROXY_API_KEY:\s*).*$", lambda mm: mm.group(1) + key, cs)
            if cs2 != cs:
                _backup_once(DSH_CRED, "dsh-credentials.yaml.orig")
                DSH_CRED.write_text(cs2, encoding="utf-8")
                msgs.append("DSH 已更新 FREECODE_PROXY_API_KEY")
        else:
            _backup_once(DSH_CRED, "dsh-credentials.yaml.orig")
            if re.search(r"(?m)^refs:\s*\{\}\s*$", cs):
                cs = re.sub(r"(?m)^refs:\s*\{\}\s*$", "refs:\n  FREECODE_PROXY_API_KEY: " + key, cs, count=1)
            elif re.search(r"(?m)^refs:\s*$", cs):
                cs = re.sub(r"(?m)^refs:\s*$", "refs:\n  FREECODE_PROXY_API_KEY: " + key, cs, count=1)
            else:
                cs = cs.rstrip("\n") + "\nrefs:\n  FREECODE_PROXY_API_KEY: " + key + "\n"
            DSH_CRED.write_text(cs, encoding="utf-8")
            msgs.append("DSH 已添加凭据引用")
    msgs.append("重启 DSH 或等待热重载后生效")
    return "；".join(msgs)


def dsh_remove() -> str:
    msgs = []
    if DSH_PATCH.exists():
        pat = DSH_PATCH.read_text(encoding="utf-8")
        if "freecode-proxy:" in pat:
            # 精确切除我们写入的 provider 块（直到下一个同级 key 或文件结尾）
            lines = pat.splitlines()
            out = []
            i = 0
            while i < len(lines):
                ln = lines[i]
                if ln.strip() == "freecode-proxy:":
                    # 跳过此块（缩进 > 其缩进的后续行），保留后续同级/更外层内容
                    base_indent = len(ln) - len(ln.lstrip())
                    i += 1
                    while i < len(lines):
                        nxt = lines[i]
                        if nxt.strip() == "":
                            i += 1
                            continue
                        ind = len(nxt) - len(nxt.lstrip())
                        if ind <= base_indent:
                            break
                        i += 1
                    continue
                out.append(ln)
                i += 1
            pat2 = "\n".join(out) + ("\n" if pat.endswith("\n") else "")
            # 若 providers 变为空，则还原成 {}
            pat2 = re.sub(r"(?m)^(\s*)providers:\s*$\n(?=\s*(- id:|$))", lambda m: m.group(1) + "providers: {}\n", pat2)
            DSH_PATCH.write_text(pat2, encoding="utf-8")
            msgs.append("DSH 已移除 freecode-proxy provider")
        else:
            msgs.append("DSH 无 freecode-proxy provider，跳过")
    if DSH_CRED.exists():
        cs = DSH_CRED.read_text(encoding="utf-8")
        new = re.sub(r"(?m)^\s*FREECODE_PROXY_API_KEY:.*\n?", "", cs)
        if new != cs:
            if re.search(r"(?m)^refs:\s*$\n(?=\S)", new) or re.search(r"(?m)^refs:\s*$\Z", new):
                new = re.sub(r"(?m)^refs:\s*$", "refs: {}", new, count=1)
            DSH_CRED.write_text(new, encoding="utf-8")
            msgs.append("DSH 已移除 FREECODE_PROXY_API_KEY")
    return "；".join(msgs) if msgs else "DSH 无需清理"


# --------------------------------------------------------------------------
# Codex（OpenAI Responses 协议，经本代理 /v1/responses）
# --------------------------------------------------------------------------
CODEX_CONFIG = HOME / ".codex" / "config.toml"
CODEX_STATE = INT_BACKUP / "codex-proxy-state.json"
CODEX_BEGIN = "# >>> FreeCodeProxy: codex >>>"
CODEX_END = "# <<< FreeCodeProxy: codex <<<"


def _toml_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _strip_marked_block(lines, begin: str, end: str):
    out, skipping = [], False
    for ln in lines:
        if ln.strip() == begin:
            skipping = True
            continue
        if skipping:
            if ln.strip() == end:
                skipping = False
            continue
        out.append(ln)
    return out


def _top_level_end(lines) -> int:
    for i, ln in enumerate(lines):
        if re.match(r"^\s*\[", ln):
            return i
    return len(lines)


def codex_add() -> str:
    if not CODEX_CONFIG.exists():
        return "未找到 ~/.codex/config.toml，跳过"
    original = CODEX_CONFIG.read_text(encoding="utf-8")
    _backup_once(CODEX_CONFIG, "codex-config.toml.orig")
    INT_BACKUP.mkdir(parents=True, exist_ok=True)
    state = {}
    if CODEX_STATE.exists():
        try:
            state = json.loads(CODEX_STATE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    lines = _strip_marked_block(original.splitlines(), CODEX_BEGIN, CODEX_END)
    wanted = {"model_provider": "freecode-proxy", "model": "freecode-free"}
    for key, val in wanted.items():
        top_end = _top_level_end(lines)
        idx = None
        for i in range(top_end):
            if re.match(r"^\s*" + re.escape(key) + r"\s*=", lines[i]):
                idx = i
                break
        if key not in state:
            state[key] = lines[idx] if idx is not None else None
        new_line = "%s = %s" % (key, _toml_quote(val))
        if idx is not None:
            lines[idx] = new_line
        else:
            # 顶层键必须位于第一个 [table] 之前
            lines.insert(0, new_line)
    key = get_api_key()
    block = [
        "",
        CODEX_BEGIN,
        "[model_providers.freecode-proxy]",
        'name = "FreeCode Proxy"',
        "base_url = %s" % _toml_quote(_base_url()),
        'wire_api = "responses"',
        'http_headers = { "Authorization" = %s }' % _toml_quote("Bearer " + key),
        CODEX_END,
        "",
    ]
    CODEX_CONFIG.write_text("\n".join(lines + block), encoding="utf-8")
    CODEX_STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    return "Codex 已配置 provider freecode-proxy（wire_api=responses，模型 freecode-free）；原默认模型/提供商已记录，重启 Codex 生效"


def codex_remove() -> str:
    if not CODEX_CONFIG.exists():
        return "未找到 ~/.codex/config.toml，跳过"
    original = CODEX_CONFIG.read_text(encoding="utf-8")
    if CODEX_BEGIN not in original:
        return "Codex 无 freecode-proxy 配置，跳过"
    state = {}
    if CODEX_STATE.exists():
        try:
            state = json.loads(CODEX_STATE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    lines = _strip_marked_block(original.splitlines(), CODEX_BEGIN, CODEX_END)
    ours = {"model_provider": "freecode-proxy", "model": "freecode-free"}
    for key, val in ours.items():
        top_end = _top_level_end(lines)
        idx = None
        for i in range(top_end):
            if re.match(r"^\s*" + re.escape(key) + r"\s*=", lines[i]):
                idx = i
                break
        if idx is None:
            continue
        prev = state.get(key)
        if prev:
            lines[idx] = prev
        elif re.match(r"^\s*" + re.escape(key) + r"\s*=\s*[\"']" + re.escape(val) + r"[\"']\s*$", lines[idx]):
            lines.pop(idx)
    CODEX_CONFIG.write_text("\n".join(lines).rstrip("\n") + "\n", encoding="utf-8")
    if CODEX_STATE.exists():
        CODEX_STATE.unlink()
    return "Codex 已移除 freecode-proxy provider，并恢复原默认模型/提供商"


# --------------------------------------------------------------------------
# Grok Build（Cursor 分支，BYOK → openAIBaseUrl + /chat/completions）
# --------------------------------------------------------------------------
GROK_BYOK = HOME / ".grok" / "build-desktop" / "byok.json"
GROK_STATE = INT_BACKUP / "grokbuild-byok-state.json"


def grokbuild_add() -> str:
    if not GROK_BYOK.exists():
        return "未找到 ~/.grok/build-desktop/byok.json，跳过"
    try:
        obj = json.loads(GROK_BYOK.read_text(encoding="utf-8"))
    except Exception as e:
        return "Grok Build byok.json 解析失败: %s" % e
    if not isinstance(obj, dict):
        return "Grok Build byok.json 不是对象，跳过"
    _backup_once(GROK_BYOK, "grokbuild-byok.json.orig")
    INT_BACKUP.mkdir(parents=True, exist_ok=True)
    if not GROK_STATE.exists():
        prev = {k: obj.get(k) for k in ("openAIKey", "openAIBaseUrl", "useOpenAIKey")}
        GROK_STATE.write_text(json.dumps(prev, ensure_ascii=False, indent=2), encoding="utf-8")
    obj["openAIKey"] = get_api_key()
    obj["openAIBaseUrl"] = _base_url()
    obj["useOpenAIKey"] = True
    GROK_BYOK.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return "Grok Build 已写入 OpenAI BYOK 配置（%s）；还需在 Grok Build 设置中启用 BYOK/OpenAI Key 并勾选模型，随后重启应用" % _base_url()


def grokbuild_remove() -> str:
    if not GROK_BYOK.exists():
        return "未找到 ~/.grok/build-desktop/byok.json，跳过"
    if not GROK_STATE.exists():
        return "未找到 Grok Build 配置备份状态，跳过"
    try:
        obj = json.loads(GROK_BYOK.read_text(encoding="utf-8"))
        prev = json.loads(GROK_STATE.read_text(encoding="utf-8"))
    except Exception as e:
        return "Grok Build 配置读取失败: %s" % e
    for k in ("openAIKey", "openAIBaseUrl", "useOpenAIKey"):
        if k in prev:
            obj[k] = prev[k]
    GROK_BYOK.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    GROK_STATE.unlink()
    return "Grok Build 已恢复原有 BYOK 配置"


if __name__ == "__main__":
    import sys as _cli_sys
    _args = _cli_sys.argv[1:]
    if _args:
        _action = _args[0]
        _table = {
            "codex": codex_add, "codex-remove": codex_remove,
            "grokbuild": grokbuild_add, "grokbuild-remove": grokbuild_remove,
        }
        if _action in _table:
            print(_table[_action]())
        else:
            print("用法: python integrations.py [codex|codex-remove|grokbuild|grokbuild-remove]")
        _cli_sys.exit(0)
    print("workbuddy_add:", workbuddy_add())
    print("dsh_add:", dsh_add())
