#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FreeCode Proxy 安装器（Windows）

自动检测本机环境:
  - 查找 freecode 安装目录与版本（写入 config.json）
  - 生成随机本地 API Key（config.json）
  - 若存在对应客户端，把本地代理写进 WorkBuddy / DeepSeek Harness 的配置
    （Trae CN 需在界面里手动添加自定义模型，见 README）

步骤:
  1. 备份原始 app.asar / freecode.exe 到 backup/（freecode 升级后自动刷新备份）
  2. 把 freecode_proxy.js 注入 app.asar（desktop/hook-v4-proxy.cjs + boot.cjs require）
  3. 修改 freecode.exe 的两个 Electron fuse（asar 完整性校验、OnlyLoadAppFromAsar）
  4. 创建桌面快捷方式 "FreeCode Proxy"（统一控制/额度小软件）

用法:  python install.py [freecode安装目录]
卸载:  python uninstall.py
"""
import datetime
import json
import os
import secrets
import shutil
import struct
import subprocess
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
BACKUP = ROOT / "backup"
HOOK_SRC = ROOT / "freecode_proxy.js"
FUSE_SENTINEL = b"dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX"
INJECTED_NAME = "desktop/hook-v4-proxy.cjs"

sys.path.insert(0, str(ROOT))
import proxy_config as pc  # noqa: E402


# --------------------------------------------------------------------------
# 环境检测
# --------------------------------------------------------------------------
def find_freecode_dir():
    """自动查找 freecode 安装目录（优先 %LOCALAPPDATA%\\Programs\\freecode）"""
    cands = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cands.append(Path(local) / "Programs" / "freecode")
    cands += [Path(r"C:\Program Files\freecode"), Path(r"C:\Program Files (x86)\freecode")]
    # 注册表卸载项（按 DisplayName 匹配）
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                k = winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Uninstall")
            except Exception:
                continue
            for i in range(winreg.QueryInfoKey(k)[0]):
                try:
                    kk = winreg.OpenKey(k, winreg.EnumKey(k, i))
                    try:
                        disp = str(winreg.QueryValueEx(kk, "DisplayName")[0]).lower()
                    except Exception:
                        disp = ""
                    if "freecode" not in disp:
                        continue
                    for val in ("InstallLocation", "DisplayIcon", "UninstallString"):
                        try:
                            v = str(winreg.QueryValueEx(kk, val)[0]).strip().strip('"')
                            p = Path(v)
                            if p.suffix.lower() == ".exe":
                                p = p.parent
                            if (p / "resources" / "app.asar").exists():
                                cands.append(p)
                        except Exception:
                            pass
                except Exception:
                    pass
    except Exception:
        pass
    for c in cands:
        try:
            if (c / "resources" / "app.asar").exists():
                return c
        except Exception:
            pass
    return None


def read_freecode_versions(install_dir: Path, asar_path: Path):
    fc_ver, eng_ver = None, None
    try:
        header, base, buf = read_asar(asar_path)
        node = header.get("files", {}).get("package.json")
        if node and not node.get("unpacked"):
            off = base + int(node["offset"])
            pkg = json.loads(buf[off:off + node["size"]].decode("utf-8"))
            fc_ver = pkg.get("version")
    except Exception:
        pass
    try:
        ev = json.loads((install_dir / "resources" / "engine" / "version.json").read_text(encoding="utf-8"))
        eng_ver = ev.get("engineVersion")
    except Exception:
        pass
    return fc_ver, eng_ver


# --------------------------------------------------------------------------
# asar 读写
# --------------------------------------------------------------------------
def read_asar(path: Path):
    buf = path.read_bytes()
    header_size = struct.unpack_from("<I", buf, 4)[0]
    str_size = struct.unpack_from("<I", buf, 12)[0]
    header = json.loads(buf[16:16 + str_size].decode("utf-8"))
    base = 8 + header_size
    return header, base, buf


def collect_files(header, base, buf):
    out = []

    def walk(node, prefix):
        for name, child in node.get("files", {}).items():
            rel = f"{prefix}/{name}" if prefix else name
            if "files" in child:
                walk(child, rel)
            else:
                unpacked = bool(child.get("unpacked"))
                data = None
                if not unpacked:
                    off = base + int(child["offset"])
                    data = buf[off:off + child["size"]]
                    if len(data) != child["size"]:
                        raise ValueError(f"truncated asar entry: {rel}")
                out.append({"rel": rel, "size": child["size"], "unpacked": unpacked, "data": data})

    walk(header, "")
    return out


def build_tree(files):
    root = {"files": {}}
    for f in sorted(files, key=lambda x: x["rel"]):
        parts = f["rel"].split("/")
        node = root
        for p in parts[:-1]:
            nxt = node["files"].get(p)
            if nxt is None or "files" not in nxt:
                nxt = {"files": {}}
                node["files"][p] = nxt
            node = nxt
        last = parts[-1]
        existing = node["files"].get(last)
        if existing is not None and "files" in existing:
            continue
        entry = {"size": f["size"], "offset": str(f.get("offset", 0))}
        if f["unpacked"]:
            entry["unpacked"] = True
        node["files"][last] = entry
    return root


def pack_asar(files, out_path: Path):
    cur = 0
    for f in sorted(files, key=lambda x: x["rel"]):
        if not f["unpacked"]:
            f["offset"] = cur
            cur += f["size"]

    header_str = ""
    header_size = 0
    pad = 0
    for _ in range(6):
        header_str = json.dumps(build_tree(files), ensure_ascii=False, separators=(",", ":"))
        str_size = len(header_str.encode("utf-8"))
        pad = (4 - str_size % 4) % 4
        new_size = 8 + str_size + pad
        if new_size == header_size:
            break
        header_size = new_size

    str_size = len(header_str.encode("utf-8"))
    pickle = struct.pack("<IIII", 4, header_size, header_size - 4, str_size)
    with open(out_path, "wb") as fp:
        fp.write(pickle)
        fp.write(header_str.encode("utf-8"))
        fp.write(b"\x00" * pad)
        for f in sorted(files, key=lambda x: x["rel"]):
            if f["unpacked"]:
                continue
            data = f["data"]
            if data is None or len(data) != f["size"]:
                raise ValueError(f"bad entry data: {f['rel']}")
            fp.write(data)


def asar_has_hook_marker(asar_path: Path) -> bool:
    try:
        header, _, _ = read_asar(asar_path)
        return INJECTED_NAME.split("/")[1] in header.get("files", {}).get("desktop", {}).get("files", {})
    except Exception:
        return False


def exe_fuse_state(exe_path: Path):
    try:
        data = exe_path.read_bytes()
        idx = data.find(FUSE_SENTINEL)
        if idx < 0:
            return None
        after = idx + len(FUSE_SENTINEL)
        return data[after + 2 + 4], data[after + 2 + 5]
    except Exception:
        return None


def patch_fuses(exe_path: Path):
    data = bytearray(exe_path.read_bytes())
    idx = data.find(FUSE_SENTINEL)
    if idx < 0:
        raise RuntimeError("fuse sentinel not found in freecode.exe")
    after = idx + len(FUSE_SENTINEL)
    count = data[after + 1]
    for fuse_idx in (4, 5):
        if fuse_idx < count:
            off = after + 2 + fuse_idx
            if data[off] == ord("1"):
                data[off] = ord("0")
    exe_path.write_bytes(bytes(data))


def _sha256(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------
# 桌面快捷方式
# --------------------------------------------------------------------------
def create_desktop_shortcut(install_dir: Path):
    if getattr(sys, "frozen", False):
        target = str(Path(sys.executable).resolve())
        args = ""
    else:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not pythonw.exists():
            pythonw = Path(sys.executable)
        app = ROOT / "fcproxy_app.py"
        if not app.exists():
            return
        target = str(pythonw)
        args = '"%s"' % app
    ico = install_dir / "resources" / "freecode.ico"
    def _psq(v: str) -> str:
        return "'" + v.replace("'", "''") + "'"

    ps = [
        "$ws = New-Object -ComObject WScript.Shell",
        "$desktop = [Environment]::GetFolderPath('Desktop')",
        "$lnk = $ws.CreateShortcut((Join-Path $desktop 'FreeCode Proxy.lnk'))",
        "$lnk.TargetPath = %s" % _psq(target),
        "$lnk.Arguments = %s" % _psq(args),
        "$lnk.WorkingDirectory = %s" % _psq(str(ROOT)),
        "$lnk.Description = 'FreeCode Proxy control panel and quota'",
    ]
    if ico.exists():
        ps.append("$lnk.IconLocation = %s" % _psq(str(ico)))
    ps.append("$lnk.Save()")
    tmp = ROOT / "logs" / "_mk_shortcut.ps1"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text("\n".join(ps), encoding="utf-8-sig")
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp)],
                       check=False, timeout=30, capture_output=True, creationflags=creationflags)
    except Exception:
        pass
    finally:
        try:
            tmp.unlink()
        except Exception:
            pass


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def install(install_dir=None, skip_exe: bool = False, integrations: bool = True):
    if install_dir is None:
        install_dir = find_freecode_dir()
        if install_dir is None:
            raise SystemExit("未能自动找到 freecode 安装目录，请手动传入：python install.py <freecode目录>")
    install_dir = Path(install_dir)
    res = install_dir / "resources"
    asar_path = res / "app.asar"
    exe_path = install_dir / "freecode.exe"
    if not asar_path.exists():
        raise SystemExit(f"找不到 {asar_path}，请确认 freecode 安装目录")

    # ---- 读取本机环境并生成 config.json ----
    fc_ver, eng_ver = read_freecode_versions(install_dir, asar_path)
    cfg = pc.load_config()
    first_time = not pc.CONFIG_FILE.exists()
    if first_time or cfg.get("api_key") == pc.DEFAULT_KEY:
        cfg["api_key"] = "fc-" + secrets.token_hex(16)
    cfg["port"] = int(cfg.get("port") or pc.DEFAULT_PORT)
    cfg["freecode_dir"] = str(install_dir)
    if fc_ver:
        cfg["freecode_version"] = fc_ver
    if eng_ver:
        cfg["engine_version"] = eng_ver
    pc.save_config(cfg)
    print(f"[env] freecode: {install_dir}  version={fc_ver or '?'}  engine={eng_ver or '?'}")

    BACKUP.mkdir(parents=True, exist_ok=True)
    bak_asar = BACKUP / "app.asar"
    bak_exe = BACKUP / "freecode.exe"

    # 备份管理：当前是未注入的官方新版 → 刷新备份；已注入 → 保留原备份不动
    if not bak_asar.exists():
        shutil.copy2(asar_path, bak_asar)
        print("[backup] 新建原始备份 backup/app.asar")
    elif not asar_has_hook_marker(asar_path) and _sha256(asar_path) != _sha256(bak_asar):
        shutil.copy2(asar_path, bak_asar)
        print("[backup] 检测到 freecode 更新：已用新版原始 app.asar 刷新备份")

    if exe_path.exists():
        if not bak_exe.exists():
            shutil.copy2(exe_path, bak_exe)
            print("[backup] 新建原始备份 backup/freecode.exe")
        else:
            state = exe_fuse_state(exe_path)
            if state == (ord("1"), ord("1")) and _sha256(exe_path) != _sha256(bak_exe):
                shutil.copy2(exe_path, bak_exe)
                print("[backup] 检测到 freecode 更新：已用新版原始 freecode.exe 刷新备份")

    header, base, buf = read_asar(bak_asar)
    files = collect_files(header, base, buf)

    hook_code = HOOK_SRC.read_text(encoding="utf-8")
    if '"__PROXY_DIR__"' not in hook_code:
        raise SystemExit("freecode_proxy.js 缺少 __PROXY_DIR__ 占位符")
    hook_code = hook_code.replace('"__PROXY_DIR__"', json.dumps(str(ROOT)))

    prefix = (
        'try { require("./hook-v4-proxy.cjs"); } catch (e) { '
        'try { require("fs").appendFileSync('
        + json.dumps(str(ROOT / "logs" / "boot-err.log")) +
        ', "boot require fail: " + String(e.stack || e) + "\\n"); } catch (e2) {} }\n'
    )

    boot_found = False
    hook_replaced = False
    for f in files:
        if f["rel"] == "desktop/boot.cjs":
            text = f["data"].decode("utf-8")
            if "hook-v4-proxy.cjs" not in text[:400]:
                text = prefix + text
            f["data"] = text.encode("utf-8")
            f["size"] = len(f["data"])
            boot_found = True
        if f["rel"] == INJECTED_NAME:
            f["data"] = hook_code.encode("utf-8")
            f["size"] = len(f["data"])
            f["unpacked"] = False
            hook_replaced = True
    if not boot_found:
        raise SystemExit("app.asar 内未找到 desktop/boot.cjs（freecode 版本结构可能已变化）")
    if not hook_replaced:
        hb = hook_code.encode("utf-8")
        files.append({"rel": INJECTED_NAME, "size": len(hb), "unpacked": False, "data": hb})

    tmp = res / "app.asar.new"
    pack_asar(files, tmp)
    try:
        os.replace(tmp, asar_path)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        raise SystemExit("无法写入 app.asar：请先完全退出 freecode 后重试")
    print(f"[ok] app.asar 已注入 hook ({asar_path})")

    if not skip_exe:
        patch_fuses(exe_path)
        print(f"[ok] freecode.exe fuses 已 patch ({exe_path})")

    app_dir = res / "app"
    if app_dir.exists():
        legacy = res / "app.disabled-by-proxy"
        if legacy.exists():
            shutil.rmtree(legacy)
        app_dir.rename(legacy)
        print(f"[ok] 已将干扰目录 {app_dir} 移动到 {legacy}")

    create_desktop_shortcut(install_dir)
    print("[ok] 已创建桌面快捷方式：FreeCode Proxy")

    if integrations:
        try:
            import integrations as integ
            print("[integrations]", integ.workbuddy_add())
            print("[integrations]", integ.dsh_add())
        except Exception as e:
            print("[warn] 客户端集成脚本出错（可稍后手动配置）:", e)

    cfg = pc.load_config()
    print("\n安装完成。")
    print("0) 双击桌面「FreeCode Proxy」打开控制面板/额度窗（也可启动 freecode）")
    print("1) 或运行 python start_freecode.cmd，并保持 freecode 登录、运行")
    print("2) OpenAI 兼容地址: http://127.0.0.1:%s/v1" % cfg["port"])
    print("3) API Key: %s" % cfg["api_key"])
    print("4) 模型名: freecode-free 或 free")
    print("5) Trae CN 配置步骤见 README.md")
    print("日志: " + str(ROOT / "logs" / "proxy.log"))


if __name__ == "__main__":
    install(sys.argv[1] if len(sys.argv) > 1 else None)
