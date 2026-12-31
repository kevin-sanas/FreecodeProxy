#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""共享配置读取：config.json / logs/runtime.json

- config.json：安装时生成，保存端口、随机本地 API Key、freecode 目录与版本
- logs/runtime.json：hook 启动时写入实际监听端口（端口被占用时会自动 +1）
"""
import json
import sys
from pathlib import Path

# PyInstaller 打包成 exe 后，配置/日志/备份都放在 exe 同目录
if getattr(sys, "frozen", False):
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent
CONFIG_FILE = ROOT / "config.json"
RUNTIME_FILE = ROOT / "logs" / "runtime.json"
DEFAULT_PORT = 5218
DEFAULT_KEY = "fcproxy-local-key-2026"
APP_VERSION = "1.3.0"
REPO_SLUG = "kevin-sanas/FreecodeProxy"
RELEASES_URL = "https://github.com/kevin-sanas/FreecodeProxy/releases/latest"


def load_config() -> dict:
    try:
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            cfg = {}
    except Exception:
        cfg = {}
    if not cfg.get("port"):
        cfg["port"] = DEFAULT_PORT
    if not cfg.get("api_key"):
        cfg["api_key"] = DEFAULT_KEY
    return cfg


def save_config(cfg: dict):
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def load_runtime() -> dict:
    try:
        rt = json.loads(RUNTIME_FILE.read_text(encoding="utf-8"))
        return rt if isinstance(rt, dict) else {}
    except Exception:
        return {}


def get_port() -> int:
    rt = load_runtime()
    try:
        p = int(rt.get("port") or 0)
        if p > 0:
            return p
    except Exception:
        pass
    try:
        return int(load_config().get("port") or DEFAULT_PORT)
    except Exception:
        return DEFAULT_PORT


def get_api_key() -> str:
    return str(load_config().get("api_key") or DEFAULT_KEY)


def get_base_url() -> str:
    return f"http://127.0.0.1:{get_port()}/v1"
