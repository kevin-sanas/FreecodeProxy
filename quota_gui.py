#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FreeCode 免费额度悬浮窗（双击桌面「FreeCode额度」快捷方式即可）
   - 每 30 秒自动刷新
   - 只读 /v1/quota，不消耗额度
   - 需要 freecode 正在运行（反代 127.0.0.1:5218）
"""
import json
import queue
import threading
import tkinter as tk
from tkinter import ttk
from datetime import datetime, timezone, timedelta
import urllib.request

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
import proxy_config as pc
URL = pc.get_base_url() + "/quota"
KEY = pc.get_api_key()
TZ = timezone(timedelta(hours=8))
REFRESH_MS = 30000

FONT = "Microsoft YaHei UI"


def fetch_quota():
    req = urllib.request.Request(URL, headers={"Authorization": "Bearer " + KEY})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


class QuotaApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self._busy = False
        self.q = queue.Queue()
        root.title("FreeCode 免费额度")
        root.geometry("380x300")
        root.minsize(360, 280)
        root.configure(bg="#f4f6f9")
        root.attributes("-topmost", True)

        bg = "#f4f6f9"
        tk.Label(root, text="FreeCode · DeepSeek 4.1 Flash（免费）", font=(FONT, 11, "bold"),
                 bg=bg, fg="#1f2937").pack(pady=(14, 2))

        self.lbl_used = tk.Label(root, text="加载中…", font=(FONT, 22, "bold"), bg=bg, fg="#16a34a")
        self.lbl_used.pack(pady=(6, 2))

        self.bar = ttk.Progressbar(root, maximum=100, length=320, mode="determinate")
        self.bar.pack(pady=4)

        self.lbl_reset = tk.Label(root, text="", font=(FONT, 9), bg=bg, fg="#4b5563")
        self.lbl_reset.pack()

        self.lbl_tokens = tk.Label(root, text="", font=(FONT, 9), bg=bg, fg="#4b5563")
        self.lbl_tokens.pack(pady=(4, 0))

        self.lbl_slots = tk.Label(root, text="", font=(FONT, 9), bg=bg, fg="#4b5563")
        self.lbl_slots.pack(pady=(2, 0))

        self.lbl_model = tk.Label(root, text="", font=(FONT, 9), bg=bg, fg="#6b7280")
        self.lbl_model.pack(pady=(2, 0))

        bar_frame = tk.Frame(root, bg=bg)
        bar_frame.pack(pady=(10, 0))
        tk.Button(bar_frame, text="刷新", command=self.refresh, width=8).pack(side="left", padx=4)
        self.var_top = tk.BooleanVar(value=True)
        tk.Checkbutton(bar_frame, text="置顶", variable=self.var_top, bg=bg,
                       command=self._toggle_top).pack(side="left", padx=4)

        self.lbl_status = tk.Label(root, text="等待刷新…", font=(FONT, 8), bg=bg, fg="#9ca3af")
        self.lbl_status.pack(side="bottom", pady=6)

        self.refresh()
        self._schedule()

    def _toggle_top(self):
        self.root.attributes("-topmost", bool(self.var_top.get()))

    def _schedule(self):
        self.root.after(REFRESH_MS, self._tick)

    def _tick(self):
        self.refresh()
        self._schedule()

    def refresh(self):
        if self._busy:
            return
        self._busy = True
        self.lbl_status.config(text="正在刷新…")
        threading.Thread(target=self._fetch, daemon=True).start()
        self.root.after(100, self._poll)

    def _fetch(self):
        # 工作线程只往队列里放结果，Tk 控件全部在主线程更新
        try:
            self.q.put(("ok", fetch_quota()))
        except Exception as e:
            self.q.put(("err", e))

    def _poll(self):
        while True:
            try:
                kind, payload = self.q.get_nowait()
            except queue.Empty:
                break
            if kind == "ok":
                self._apply(payload)
            else:
                self._fail(payload)
        if self._busy:
            self.root.after(100, self._poll)

    def _apply(self, data):
        self._busy = False
        try:
            usage = data.get("usage", {}).get("usage", {})
            today = usage.get("today", {})
            totals = usage.get("totals", {})
            slots = data.get("accountSlotStatus", {})
            models = data.get("fundedModels", {}).get("models", [])
            used = today.get("usedRatio")
            if isinstance(used, (int, float)):
                pct = used * 100
                self.lbl_used.config(text="今日已用 %.2f%%" % pct)
                self.bar["value"] = max(0, min(100, pct))
                if pct >= 95:
                    self.lbl_used.config(fg="#dc2626")
                elif pct >= 80:
                    self.lbl_used.config(fg="#d97706")
                else:
                    self.lbl_used.config(fg="#16a34a")
            resets = today.get("resetsAt")
            if resets:
                try:
                    dt = datetime.fromisoformat(resets.replace("Z", "+00:00")).astimezone(TZ)
                    self.lbl_reset.config(text="额度重置：%s" % dt.strftime("%Y-%m-%d %H:%M:%S"))
                except Exception:
                    self.lbl_reset.config(text="额度重置：%s" % resets)
            self.lbl_tokens.config(text="今日 %s tokens / %s 条消息" % (totals.get("tokens", "-"), totals.get("messages", "-")))
            self.lbl_slots.config(text="并发槽：%s 使用中 / 上限 %s" % (slots.get("active", "-"), slots.get("limit", "-")))
            if models:
                self.lbl_model.config(text="可用模型：" + "、".join(str(m.get("id")) for m in models))
            self.lbl_status.config(text="上次更新 " + datetime.now().strftime("%H:%M:%S") + "（每 30 秒自动刷新）")
        except Exception as e:
            self._fail(e)

    def _fail(self, e):
        self._busy = False
        msg = str(e)
        self.lbl_used.config(text="反代未运行", fg="#dc2626")
        self.bar["value"] = 0
        self.lbl_reset.config(text="请先启动 freecode 桌面版并保持登录")
        self.lbl_tokens.config(text="")
        self.lbl_slots.config(text="")
        self.lbl_model.config(text="")
        self.lbl_status.config(text="错误：" + msg[:60])


if __name__ == "__main__":
    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.15)
    except Exception:
        pass
    QuotaApp(root)
    root.mainloop()
