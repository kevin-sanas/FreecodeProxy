#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FreeCode Proxy —— 控制面板 / 额度悬浮窗（Windows）

一个窗口完成：
  - 查看本机 freecode 检测结果、代理状态（端口、本地 Key）
  - 查看免费额度：今日已用 %、进度条、重置时间、tokens、并发槽、账号
  - 启动 freecode、刷新、复制接入参数、安装/修复补丁、卸载补丁
  - 每 30 秒自动刷新

依赖：Python 3 标准库（tkinter）。代理需 freecode 桌面版运行并登录。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tkinter import ttk

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import proxy_config as pc  # noqa: E402

FONT = "Microsoft YaHei UI"
MONO = "Consolas"
TZ = timezone(timedelta(hours=8))
BG = "#eef2f7"
CARD = "#ffffff"
LINE = "#e2e8f0"
TEXT = "#0f172a"
SUBTEXT = "#64748b"
ACCENT = "#2563eb"
ACCENT_DARK = "#1d4ed8"
GREEN = "#16a34a"
AMBER = "#d97706"
RED = "#dc2626"
REFRESH_MS = 30000


# --------------------------------------------------------------------------
# 无窗口子进程检测（不再调用 tasklist，避免每次刷新都闪一个黑窗）
# --------------------------------------------------------------------------
def freecode_running() -> bool:
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_wchar * 260),
            ]
        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap == -1 or snap == 0xFFFFFFFFFFFFFFFF:
            return False
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            if not k32.Process32FirstW(snap, ctypes.byref(entry)):
                return False
            while True:
                if (entry.szExeFile or "").lower() == "freecode.exe":
                    return True
                if not k32.Process32NextW(snap, ctypes.byref(entry)):
                    break
            return False
        finally:
            k32.CloseHandle(snap)
    except Exception:
        return False


def fetch_quota(port: int, key: str, timeout: float = 20.0):
    url = f"http://127.0.0.1:{port}/v1/quota"
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def detect_env():
    """返回 (install_dir, asar_injected, fuses_patched)"""
    try:
        import install as inst
        d = inst.find_freecode_dir()
        if d is None:
            cfg_dir = pc.load_config().get("freecode_dir")
            if cfg_dir and (Path(cfg_dir) / "resources" / "app.asar").exists():
                d = Path(cfg_dir)
        if d is None:
            return None, False, False
        asar = d / "resources" / "app.asar"
        exe = d / "freecode.exe"
        return d, inst.asar_has_hook_marker(asar), inst.exe_fuse_state(exe) == (ord("0"), ord("0"))
    except Exception:
        return None, False, False


class ProxyApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q = queue.Queue()
        self.busy = False
        self.show_key = False
        self.install_dir = None
        self.injected = False
        self.fuses = False
        self.last_update = None
        self.key = ""
        self.port = pc.DEFAULT_PORT

        root.title("FreeCode Proxy")
        root.geometry("520x690")
        root.minsize(500, 670)
        root.configure(bg=BG)
        try:
            ico = None
            cfgd = pc.load_config().get("freecode_dir")
            if cfgd:
                ico = Path(cfgd) / "resources" / "freecode.ico"
            if ico and ico.exists():
                root.iconbitmap(str(ico))
        except Exception:
            pass

        self._init_style()
        self._build()

        self.refresh_env()
        self.refresh()
        self._schedule_poll()

    # ---------------- ttk 样式 ----------------
    def _init_style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("Body.TLabel", background=CARD, foreground=TEXT, font=(FONT, 9))
        st.configure("Sub.TLabel", background=CARD, foreground=SUBTEXT, font=(FONT, 9))
        st.configure("Card.TFrame", background=CARD)
        st.configure("Accent.TButton", font=(FONT, 10, "bold"), padding=(14, 8), background=ACCENT,
                     foreground="white", borderwidth=0, focusthickness=0)
        st.map("Accent.TButton", background=[("active", ACCENT_DARK), ("disabled", "#93c5fd")])
        st.configure("TButton", font=(FONT, 9), padding=(10, 6))
        st.configure("Ghost.TButton", font=(FONT, 8), padding=(6, 2), background=CARD, foreground=ACCENT, borderwidth=0)
        st.map("Ghost.TButton", background=[("active", "#eff6ff")])
        st.configure("Quota.Horizontal.TProgressbar", troughcolor="#e2e8f0", background=GREEN, thickness=16,
                     borderwidth=0)
        st.configure("Top.TCheckbutton", background=BG, foreground=SUBTEXT, font=(FONT, 9))

    def _card(self, parent, **kw):
        f = tk.Frame(parent, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        f.pack(fill="x", padx=16, pady=7, **kw)
        return f

    # ---------------- 界面 ----------------
    def _build(self):
        root = self.root

        # ---- 顶栏 ----
        head = tk.Frame(root, bg=BG)
        head.pack(fill="x", padx=18, pady=(14, 4))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left", anchor="w")
        tk.Label(left, text="FreeCode Proxy", font=(FONT, 18, "bold"), bg=BG, fg=TEXT).pack(anchor="w")
        tk.Label(left, text="免费的 DeepSeek 4.1 Flash · 本地 OpenAI 兼容网关", font=(FONT, 9), bg=BG, fg=SUBTEXT).pack(anchor="w")
        self.var_top = tk.BooleanVar(value=False)
        ttk.Checkbutton(head, text="置顶", variable=self.var_top, style="Top.TCheckbutton",
                        command=self._toggle_top).pack(side="right", anchor="n")

        # ---- 环境卡片 ----
        env = self._card(root)
        self.dot = tk.Label(env, text="●", font=(FONT, 12), bg=CARD, fg=AMBER)
        self.dot.grid(row=0, column=0, rowspan=2, padx=(14, 8), pady=10, sticky="n")
        self.lbl_env1 = tk.Label(env, text="检测环境…", font=(FONT, 9, "bold"), bg=CARD, fg=TEXT, anchor="w")
        self.lbl_env1.grid(row=0, column=1, sticky="w", pady=(10, 0))
        self.lbl_env2 = tk.Label(env, text="", font=(FONT, 8), bg=CARD, fg=SUBTEXT, anchor="w", justify="left")
        self.lbl_env2.grid(row=1, column=1, sticky="w", pady=(1, 10))

        # ---- 额度卡片 ----
        qcard = self._card(root)
        top = tk.Frame(qcard, bg=CARD)
        top.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(top, text="今日免费额度", font=(FONT, 10, "bold"), bg=CARD, fg=TEXT).pack(side="left")
        self.lbl_updated = tk.Label(top, text="", font=(FONT, 8), bg=CARD, fg=SUBTEXT)
        self.lbl_updated.pack(side="right")

        self.lbl_used = tk.Label(qcard, text="—", font=(FONT, 30, "bold"), bg=CARD, fg=GREEN)
        self.lbl_used.pack(pady=(2, 0))
        self.bar = ttk.Progressbar(qcard, maximum=100, length=440, mode="determinate",
                                   style="Quota.Horizontal.TProgressbar")
        self.bar.pack(pady=(2, 8), padx=14, fill="x")

        grid = tk.Frame(qcard, bg=CARD)
        grid.pack(fill="x", padx=16, pady=(0, 10))
        grid.columnconfigure(1, weight=1)
        self.lbl_reset = self._info_row(grid, 0, "额度重置")
        self.lbl_tokens = self._info_row(grid, 1, "今日用量")
        self.lbl_slots = self._info_row(grid, 2, "并发槽")
        self.lbl_account = self._info_row(grid, 3, "账号")

        # ---- 接入参数卡片 ----
        ccard = self._card(root)
        tk.Label(ccard, text="接入参数（OpenAI 兼容）", font=(FONT, 10, "bold"), bg=CARD, fg=TEXT).pack(
            anchor="w", padx=14, pady=(10, 2))
        self.row_url = self._conn_row(ccard, "Base URL", "url")
        self.row_key = self._conn_row(ccard, "API Key", "key", toggle=True)
        self.row_model = self._conn_row(ccard, "Model", "model")
        tk.Frame(ccard, bg=CARD, height=8).pack()

        # ---- 按钮区 ----
        btns = tk.Frame(root, bg=BG)
        btns.pack(fill="x", padx=16, pady=(4, 0))
        self.btn_start = ttk.Button(btns, text="启动 freecode", style="Accent.TButton", command=self.start_freecode)
        self.btn_start.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_refresh = ttk.Button(btns, text="刷新额度", command=self.refresh, width=12)
        self.btn_refresh.pack(side="left", padx=4)
        self.btn_copy = ttk.Button(btns, text="复制接入参数", command=self.copy_conn, width=14)
        self.btn_copy.pack(side="left", padx=(4, 0))

        btns2 = tk.Frame(root, bg=BG)
        btns2.pack(fill="x", padx=16, pady=(8, 0))
        self.btn_install = ttk.Button(btns2, text="安装 / 修复补丁", command=self.do_install)
        self.btn_install.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.btn_uninstall = ttk.Button(btns2, text="卸载补丁", command=self.do_uninstall)
        self.btn_uninstall.pack(side="left", fill="x", expand=True, padx=4)
        self.btn_openlog = ttk.Button(btns2, text="打开日志", command=self.open_logs)
        self.btn_openlog.pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.lbl_status = tk.Label(root, text="", font=(FONT, 8), bg=BG, fg=SUBTEXT, wraplength=484, justify="left")
        self.lbl_status.pack(side="bottom", fill="x", padx=18, pady=8)

    def _info_row(self, parent, row, name):
        tk.Label(parent, text=name, font=(FONT, 8), bg=CARD, fg=SUBTEXT, width=8, anchor="w").grid(
            row=row, column=0, sticky="w", pady=2)
        v = tk.Label(parent, text="—", font=(FONT, 9), bg=CARD, fg=TEXT, anchor="w")
        v.grid(row=row, column=1, sticky="w", pady=2)
        return v

    def _conn_row(self, parent, label, kind, toggle=False):
        f = tk.Frame(parent, bg=CARD)
        f.pack(fill="x", padx=14, pady=3)
        tk.Label(f, text=label, font=(FONT, 8), bg=CARD, fg=SUBTEXT, width=9, anchor="w").pack(side="left")
        v = tk.Label(f, text="", font=(MONO, 9), bg=CARD, fg=TEXT, anchor="w")
        v.pack(side="left", fill="x", expand=True)
        if toggle:
            self.btn_eye = ttk.Button(f, text="显示", style="Ghost.TButton", command=self._toggle_key)
            self.btn_eye.pack(side="right", padx=(4, 0))
        b = ttk.Button(f, text="复制", style="Ghost.TButton", command=lambda: self._copy_text(kind))
        b.pack(side="right")
        return v

    # ---------------- 显示逻辑 ----------------
    def _toggle_top(self):
        self.root.attributes("-topmost", bool(self.var_top.get()))

    def _toggle_key(self):
        self.show_key = not self.show_key
        self._render_conn()
        self.btn_eye.config(text="隐藏" if self.show_key else "显示")

    def _render_conn(self):
        cfg = pc.load_config()
        self.key = str(cfg.get("api_key") or "")
        self.port = int(cfg.get("port") or pc.DEFAULT_PORT)
        self.row_url.config(text="http://127.0.0.1:%s/v1" % self.port)
        if self.show_key:
            self.row_key.config(text=self.key)
        else:
            k = self.key
            self.row_key.config(text=(k[:6] + "…" + k[-4:]) if len(k) > 12 else "••••••••")
        self.row_model.config(text="freecode-free")

    def _copy_text(self, kind):
        if kind == "url":
            txt = self.row_url.cget("text")
        elif kind == "key":
            txt = self.key
        else:
            txt = "freecode-free"
        self._clip(txt)

    def _clip(self, txt):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(txt)
            self._status("已复制到剪贴板")
        except Exception as e:
            self._status("复制失败：" + str(e))

    def _status(self, msg):
        self.lbl_status.config(text=msg)

    def refresh_env(self):
        self.install_dir, self.injected, self.fuses = detect_env()
        running = freecode_running()
        cfg = pc.load_config()
        ver = cfg.get("freecode_version") or "?"
        if self.install_dir is None:
            self.dot.config(fg=RED)
            self.lbl_env1.config(text="未检测到 freecode")
            self.lbl_env2.config(text="请先安装 freecode 桌面版并登录，然后点「安装 / 修复补丁」")
            self._render_conn()
            return
        if running and self.injected:
            self.dot.config(fg=GREEN)
        elif self.injected:
            self.dot.config(fg=AMBER)
        else:
            self.dot.config(fg=RED)
        self.lbl_env1.config(text="freecode %s  ·  %s" % (ver, str(self.install_dir)))
        self.lbl_env2.config(text="状态：%s    补丁：%s    fuses：%s    engine：%s" % (
            "运行中" if running else "未运行",
            "已注入" if self.injected else "未安装",
            "已修改" if self.fuses else "原版",
            cfg.get("engine_version") or "?"))
        self._render_conn()

    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.refresh_env()
        port, key = pc.get_port(), pc.get_api_key()
        threading.Thread(target=self._fetch_worker, args=(port, key), daemon=True).start()
        self.root.after(100, self._poll)

    def _fetch_worker(self, port, key):
        try:
            data = fetch_quota(port, key)
            self.q.put(("quota", data))
        except Exception as e:
            self.q.put(("quota_err", str(e)))

    def _poll(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "quota":
                    self._apply(payload)
                elif kind == "quota_err":
                    self._fail_quota(payload)
                elif kind == "msg":
                    self.lbl_status.config(text=payload)
                    self.busy = False
                    self.refresh()
                    return
        except queue.Empty:
            pass
        if self.busy:
            self.root.after(100, self._poll)

    def _apply(self, data):
        self.busy = False
        try:
            usage = data.get("usage", {}).get("usage", {})
            today = usage.get("today", {})
            totals = usage.get("totals", {})
            slots = data.get("accountSlotStatus", {})
            profile = data.get("profile", {})
            used = today.get("usedRatio")
            if isinstance(used, (int, float)):
                pct = used * 100
                self.lbl_used.config(text="%.2f%%" % pct)
                self.bar["value"] = max(0, min(100, pct))
                color = RED if pct >= 95 else (AMBER if pct >= 80 else GREEN)
                self.lbl_used.config(fg=color)
                try:
                    self.bar.configure(background=color)
                except Exception:
                    pass
            resets = today.get("resetsAt")
            if resets:
                try:
                    dt = datetime.fromisoformat(resets.replace("Z", "+00:00")).astimezone(TZ)
                    self.lbl_reset.config(text="%s（北京时间）" % dt.strftime("%Y-%m-%d %H:%M:%S"))
                except Exception:
                    self.lbl_reset.config(text=str(resets))
            self.lbl_tokens.config(text="%s tokens / %s 条消息" % (totals.get("tokens", "-"), totals.get("messages", "-")))
            self.lbl_slots.config(text="%s 使用中 / 上限 %s" % (slots.get("active", "-"), slots.get("limit", "-")))
            self.lbl_account.config(text=str(profile.get("name", "-")))
            self.last_update = datetime.now()
            self.lbl_updated.config(text="更新于 " + self.last_update.strftime("%H:%M:%S"))
            self._status("额度为只读查询，不消耗额度 · 每 30 秒自动刷新")
        except Exception as e:
            self._fail_quota(str(e))

    def _fail_quota(self, err):
        self.busy = False
        self.lbl_used.config(text="—", fg=RED)
        self.bar["value"] = 0
        self.lbl_reset.config(text="读取失败：需要 freecode 运行且补丁已安装并登录")
        self.lbl_tokens.config(text="—")
        self.lbl_slots.config(text="—")
        self.lbl_account.config(text="—")
        self.lbl_updated.config(text="")
        self._status("读取额度失败：" + str(err)[:140])

    # ---------------- 动作 ----------------
    def _schedule_poll(self):
        self.root.after(REFRESH_MS, self._tick)

    def _tick(self):
        self.refresh()
        self._schedule_poll()

    def start_freecode(self):
        exe = (self.install_dir / "freecode.exe") if self.install_dir else None
        if not exe or not exe.exists():
            self._status("未找到 freecode.exe，请先安装 freecode 或点「安装 / 修复补丁」")
            return
        try:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if False else 0
            subprocess.Popen([str(exe)], cwd=str(self.install_dir))
            self._status("正在启动 freecode… 几秒后会自动刷新状态")
            self.root.after(6000, self.refresh)
        except Exception as e:
            self._status("启动失败：" + str(e))

    def copy_conn(self):
        cfg = pc.load_config()
        text = "Base URL: http://127.0.0.1:%s/v1\nAPI Key: %s\nModel: freecode-free" % (
            cfg.get("port") or pc.DEFAULT_PORT, cfg.get("api_key"))
        self._clip(text)

    def open_logs(self):
        try:
            d = ROOT / "logs"
            d.mkdir(exist_ok=True)
            os.startfile(str(d))
        except Exception as e:
            self._status("打开日志目录失败：" + str(e))

    def do_install(self):
        self._status("正在安装 / 修复补丁（请先完全关闭 freecode）…")
        self.busy = True

        def work():
            try:
                import install as inst
                inst.install(self.install_dir)
                self.q.put(("msg", "安装完成。请启动 freecode 后点「刷新额度」。"))
            except SystemExit as e:
                self.q.put(("msg", "安装中断：" + str(e)))
            except Exception as e:
                self.q.put(("msg", "安装失败：" + str(e)))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self._poll)

    def do_uninstall(self):
        self._status("正在卸载补丁（请先完全关闭 freecode）…")
        self.busy = True

        def work():
            try:
                import uninstall as un
                un.uninstall(self.install_dir)
                self.q.put(("msg", "卸载完成：freecode 已恢复原版，客户端配置已清理。"))
            except SystemExit as e:
                self.q.put(("msg", "卸载中断：" + str(e)))
            except Exception as e:
                self.q.put(("msg", "卸载失败：" + str(e)))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self._poll)


if __name__ == "__main__":
    root = tk.Tk()
    try:
        root.tk.call("tk", "scaling", 1.1)
    except Exception:
        pass
    ProxyApp(root)
    root.mainloop()
