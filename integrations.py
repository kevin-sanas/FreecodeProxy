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


if __name__ == "__main__":
    print("workbuddy_add:", workbuddy_add())
    print("dsh_add:", dsh_add())
