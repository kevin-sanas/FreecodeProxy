#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""查看 freecode 免费额度（读取本地反代的 /v1/quota，需要 freecode 在运行）"""
import json
import urllib.request
from datetime import datetime, timezone, timedelta

import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent))
import proxy_config as pc
URL = pc.get_base_url() + "/quota"
KEY = pc.get_api_key()
TZ = timezone(timedelta(hours=8))


def main():
    req = urllib.request.Request(URL, headers={"Authorization": "Bearer " + KEY})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    usage = data.get("usage", {}).get("usage", {})
    today = usage.get("today", {})
    used = today.get("usedRatio")
    resets = today.get("resetsAt")
    totals = usage.get("totals", {})
    slots = data.get("accountSlotStatus", {})
    models = data.get("fundedModels", {}).get("models", [])
    profile = data.get("profile", {})

    print("账号:", profile.get("name"), profile.get("id", ""))
    print("今日已用比例:", f"{used * 100:.2f}%" if isinstance(used, (int, float)) else used)
    if resets:
        try:
            dt = datetime.fromisoformat(resets.replace("Z", "+00:00")).astimezone(TZ)
            print("额度重置时间(北京时间):", dt.strftime("%Y-%m-%d %H:%M:%S"))
        except Exception:
            print("额度重置时间:", resets)
    print("今日 tokens:", totals.get("tokens"), "消息数:", totals.get("messages"))
    print("并发槽: limit=%s active=%s" % (slots.get("limit"), slots.get("active")))
    print("可用免费模型:")
    for m in models:
        print("  -", m.get("id"), "/", m.get("label"))
    if today.get("usedRatio") is not None:
        print("今日剩余比例:", f"{(1 - used) * 100:.2f}%")


if __name__ == "__main__":
    main()
