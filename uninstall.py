#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FreeCode Proxy 卸载器

1. 用 backup/app.asar、backup/freecode.exe 恢复 freecode 原始文件
2. 移除本工具向 WorkBuddy / DeepSeek Harness 配置里添加的模型/provider/凭据引用
3. Trae CN 的自定义模型条目需在 Trae 界面里手动删除（或保留不用）

用法: python uninstall.py [freecode安装目录]
请先完全退出 freecode，再运行本脚本；完成后重启 freecode 即为原版。
"""
import os
import shutil
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
BACKUP = ROOT / "backup"
sys.path.insert(0, str(ROOT))


def default_install_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local) / "Programs" / "freecode"


def uninstall(install_dir: Path | None = None, integrations: bool = True):
    install_dir = Path(install_dir) if install_dir else default_install_dir()
    res = install_dir / "resources"
    asar_path = res / "app.asar"
    exe_path = install_dir / "freecode.exe"
    bak_asar = BACKUP / "app.asar"
    bak_exe = BACKUP / "freecode.exe"
    if not bak_asar.exists():
        raise SystemExit(f"缺少原始备份 {bak_asar}（无法自动恢复）")

    try:
        shutil.copy2(bak_asar, asar_path)
        print(f"[ok] 已恢复 {asar_path}")
    except PermissionError:
        raise SystemExit("请先完全退出 freecode 后重试（app.asar 被占用）")

    if bak_exe.exists() and exe_path.exists():
        try:
            shutil.copy2(bak_exe, exe_path)
            print(f"[ok] 已恢复 {exe_path}")
        except PermissionError:
            print("[warn] freecode.exe 被占用：请退出 freecode 后手动用 backup/freecode.exe 覆盖")

    legacy = res / "app.disabled-by-proxy"
    if legacy.exists() and not (res / "app").exists():
        legacy.rename(res / "app")
        print("[ok] 已恢复 resources/app 目录名")

    if integrations:
        try:
            import integrations as integ
            print("[integrations]", integ.workbuddy_remove())
            print("[integrations]", integ.dsh_remove())
        except Exception as e:
            print("[warn] 客户端配置清理出错（可在对应客户端里手动删除 freecode 模型）:", e)

    print("\n卸载完成。重启 freecode 即恢复原版；辅助文件（backup/、logs/）可自行删除。")
    print("Trae CN: 请在 设置 → 模型 里手动删除名为 freecode-free / FreeCode 的自定义模型。")


if __name__ == "__main__":
    uninstall(sys.argv[1] if len(sys.argv) > 1 else None)
