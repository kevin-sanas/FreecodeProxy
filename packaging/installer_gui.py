#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FreeCode Proxy 安装程序（单文件 Setup exe 的源码）

用 PyInstaller 打包（--onefile --noconsole --add-data "payload;payload"）后即为
可直接分发、双击运行的 FreeCodeProxy-Setup.exe。

- 默认安装到 %LOCALAPPDATA%\\Programs\\FreeCodeProxy
- 复制 FreeCodeProxy.exe / freecode_proxy.js / README.md / LICENSE
- 创建桌面与开始菜单快捷方式
- 可选立即启动

静默模式:  FreeCodeProxy-Setup.exe --silent [--dir <路径>] [--no-shortcut] [--no-launch]
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

FILES = ["FreeCodeProxy.exe", "freecode_proxy.js", "README.md", "LICENSE"]
APP_NAME = "FreeCode Proxy"


def payload_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "payload"
    # 未打包时（从仓库运行）直接使用同级 release 目录
    return Path(__file__).resolve().parent.parent / "FreeCodeProxy-Release"


def default_target() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Programs" / "FreeCodeProxy"


def is_running(exe_name: str) -> bool:
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        class PE(ctypes.Structure):
            _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                        ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD),
                        ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]
        k = ctypes.windll.kernel32
        snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap in (-1, 0xFFFFFFFFFFFFFFFF):
            return False
        try:
            e = PE(); e.dwSize = ctypes.sizeof(PE)
            if not k.Process32FirstW(snap, ctypes.byref(e)):
                return False
            while True:
                if (e.szExeFile or "").lower() == exe_name.lower():
                    return True
                if not k.Process32NextW(snap, ctypes.byref(e)):
                    break
            return False
        finally:
            k.CloseHandle(snap)
    except Exception:
        return False


def _psq(v: str) -> str:
    return "'" + v.replace("'", "''") + "'"


def make_shortcuts(target_exe: Path, desktop: bool = True, start_menu: bool = True):
    icon = str(target_exe)
    ps = ["$ws = New-Object -ComObject WScript.Shell"]
    if desktop:
        ps += ["$desktop = [Environment]::GetFolderPath('Desktop')",
               "$lnk = $ws.CreateShortcut((Join-Path $desktop 'FreeCode Proxy.lnk'))",
               "$lnk.TargetPath = %s" % _psq(str(target_exe)),
               "$lnk.WorkingDirectory = %s" % _psq(str(target_exe.parent)),
               "$lnk.IconLocation = %s" % _psq(icon),
               "$lnk.Description = 'FreeCode Proxy 控制面板与额度查询'",
               "$lnk.Save()"]
    if start_menu:
        ps += ["$start = Join-Path ([Environment]::GetFolderPath('Programs')) 'FreeCode Proxy'",
               "New-Item -ItemType Directory -Force -Path $start | Out-Null",
               "$lnk2 = $ws.CreateShortcut((Join-Path $start 'FreeCode Proxy.lnk'))",
               "$lnk2.TargetPath = %s" % _psq(str(target_exe)),
               "$lnk2.WorkingDirectory = %s" % _psq(str(target_exe.parent)),
               "$lnk2.IconLocation = %s" % _psq(icon),
               "$lnk2.Description = 'FreeCode Proxy 控制面板与额度查询'",
               "$lnk2.Save()"]
    tmp = Path(tempfile.gettempdir()) / ("fcproxy_shortcut_" + str(os.getpid()) + ".ps1")
    tmp.write_text("\n".join(ps), encoding="utf-8-sig")
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp)],
                       check=False, timeout=30, capture_output=True, creationflags=flags)
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass


def install_to(target: Path, desktop=True, start_menu=True) -> Path:
    src = payload_dir()
    if not (src / "FreeCodeProxy.exe").exists():
        raise RuntimeError("安装包缺少 payload/FreeCodeProxy.exe（打包错误）")
    target.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        s = src / name
        if s.exists():
            shutil.copy2(s, target / name)
    exe = target / "FreeCodeProxy.exe"
    if desktop or start_menu:
        make_shortcuts(exe, desktop, start_menu)
    return exe


def _arg(name: str, default=None):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def main():
    silent = "--silent" in sys.argv
    if silent:
        target = Path(_arg("--dir", str(default_target())))
        exe = install_to(target, desktop="--no-shortcut" not in sys.argv, start_menu="--no-shortcut" not in sys.argv)
        if "--no-launch" not in sys.argv:
            subprocess.Popen([str(exe)], cwd=str(target))
        print("installed to", target)
        return

    import tkinter as tk
    from tkinter import filedialog, ttk

    FONT = "Microsoft YaHei UI"
    root = tk.Tk()
    root.title("FreeCode Proxy 安装")
    root.geometry("500x330")
    root.minsize(480, 320)
    root.configure(bg="#eef2f7")
    try:
        ico = payload_dir() / "freecode.ico"
        if ico.exists():
            root.iconbitmap(str(ico))
    except Exception:
        pass

    st = ttk.Style()
    try:
        st.theme_use("clam")
    except Exception:
        pass
    st.configure("Go.TButton", font=(FONT, 10, "bold"), padding=(16, 8), background="#2563eb", foreground="white", borderwidth=0)
    st.map("Go.TButton", background=[("active", "#1d4ed8")])
    st.configure("TButton", font=(FONT, 9), padding=(10, 6))

    tk.Label(root, text="FreeCode Proxy", font=(FONT, 17, "bold"), bg="#eef2f7", fg="#0f172a").pack(pady=(16, 2))
    tk.Label(root, text="把 freecode 的免费 DeepSeek 额度变成本地 OpenAI 兼容接口", font=(FONT, 9), bg="#eef2f7", fg="#64748b").pack()
    card = tk.Frame(root, bg="white", highlightbackground="#e2e8f0", highlightthickness=1)
    card.pack(fill="x", padx=18, pady=12)

    tk.Label(card, text="安装位置", font=(FONT, 9), bg="white", fg="#374151").grid(row=0, column=0, sticky="w", padx=12, pady=(12, 4))
    var_path = tk.StringVar(value=str(default_target()))
    ent = tk.Entry(card, textvariable=var_path, font=("Consolas", 9), width=48)
    ent.grid(row=1, column=0, sticky="we", padx=12, pady=2)

    def browse():
        d = filedialog.askdirectory(initialdir=str(Path(var_path.get()).parent))
        if d:
            var_path.set(d)

    ttk.Button(card, text="浏览…", command=browse).grid(row=1, column=1, padx=(4, 10))
    card.columnconfigure(0, weight=1)

    var_desktop = tk.BooleanVar(value=True)
    var_start = tk.BooleanVar(value=True)
    var_launch = tk.BooleanVar(value=True)
    opts = tk.Frame(card, bg="white")
    opts.grid(row=2, column=0, columnspan=2, sticky="w", padx=10, pady=(6, 10))
    for text, var in [("创建桌面快捷方式", var_desktop), ("创建开始菜单快捷方式", var_start), ("安装后立即启动", var_launch)]:
        tk.Checkbutton(opts, text=text, variable=var, bg="white", font=(FONT, 9), activebackground="white").pack(side="left", padx=4)

    lbl_status = tk.Label(root, text="点击「立即安装」开始（无需关闭 freecode）", font=(FONT, 9), bg="#eef2f7", fg="#64748b")
    lbl_status.pack(pady=(0, 6))

    def do_install():
        target = Path(var_path.get().strip() or str(default_target()))
        if is_running("FreeCodeProxy.exe"):
            lbl_status.config(text="检测到 FreeCode Proxy 正在运行，请先关闭它的窗口后再点安装", fg="#dc2626")
            return
        try:
            lbl_status.config(text="正在安装…", fg="#2563eb")
            root.update()
            exe = install_to(target, var_desktop.get(), var_start.get())
            lbl_status.config(text="安装完成：" + str(target), fg="#16a34a")
            if var_launch.get():
                subprocess.Popen([str(exe)], cwd=str(target))
            root.after(800, root.destroy)
        except Exception as e:
            lbl_status.config(text="安装失败：" + str(e)[:120], fg="#dc2626")

    btns = tk.Frame(root, bg="#eef2f7")
    btns.pack()
    ttk.Button(btns, text="立即安装", style="Go.TButton", command=do_install).pack(side="left", padx=6)
    ttk.Button(btns, text="取消", command=root.destroy).pack(side="left", padx=6)
    tk.Label(root, text="安装后可随时在开始菜单/桌面找到 FreeCode Proxy；卸载见安装目录说明", font=(FONT, 8), bg="#eef2f7", fg="#94a3b8").pack(side="bottom", pady=6)

    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        try:
            import tkinter.messagebox as mb
            mb.showerror("安装失败", str(e))
        except Exception:
            pass
