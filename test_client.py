#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""冒烟测试：确认 freecode 反代可用（需要 freecode 正在运行）"""
import json
import sys
import urllib.request

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
import proxy_config as pc
BASE = pc.get_base_url()
KEY = pc.get_api_key()


def call(path, payload=None, stream=False):
    url = BASE + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method="POST" if payload is not None else "GET",
        headers={
            "Authorization": "Bearer " + KEY,
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        if stream:
            chunks = []
            while True:
                line = resp.readline()
                if not line:
                    break
                chunks.append(line.decode("utf-8", "replace").strip())
            return "\n".join(chunks)
        return resp.read().decode("utf-8", "replace")


def main():
    print("== /v1/models ==")
    print(call("/models")[:600])

    print("\n== non-stream ==")
    out = call("/chat/completions", {
        "model": "freecode-free",
        "max_tokens": 256,
        "stream": False,
        "messages": [{"role": "user", "content": "Reply with exactly one word: PONG"}],
    })
    print(out)
    try:
        j = json.loads(out)
        text = j["choices"][0]["message"]["content"]
        print("RESULT:", "OK" if text.strip() else "EMPTY")
    except Exception as e:
        print("parse failed:", e)
        sys.exit(1)

    print("\n== stream ==")
    out = call("/chat/completions", {
        "model": "freecode-free",
        "max_tokens": 256,
        "stream": True,
        "messages": [{"role": "user", "content": "Reply with exactly one word: STREAMED"}],
    }, stream=True)
    print(out[:1500])
    print("RESULT:", "OK" if "data: [DONE]" in out else "NO DONE")


if __name__ == "__main__":
    main()
