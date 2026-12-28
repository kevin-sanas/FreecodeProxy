#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工具调用冒烟测试：验证 OpenAI tools/tool_calls 映射是否正常（需要 freecode 运行中）"""
import json
import sys
import urllib.request

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
import proxy_config as pc
BASE = pc.get_base_url()
KEY = pc.get_api_key()

WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the current weather of a city",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string", "description": "City name"}},
            "required": ["city"],
        },
    },
}


def chat(payload):
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        return resp.read().decode("utf-8", "replace")


def test_nonstream():
    print("== non-stream tool call ==")
    out = chat({
        "model": "freecode-free",
        "max_tokens": 512,
        "stream": False,
        "messages": [{"role": "user", "content": "请调用 get_weather 工具查询北京现在的天气，拿到结果后再回答。"}],
        "tools": [WEATHER_TOOL],
        "tool_choice": "auto",
    })
    print(out[:1500])
    j = json.loads(out)
    msg = j["choices"][0]["message"]
    tcs = msg.get("tool_calls") or []
    assert tcs, "no tool_calls in non-stream response"
    tc = tcs[0]
    print("TOOL:", tc["id"], tc["function"]["name"], tc["function"]["arguments"])
    assert tc["function"]["name"] == "get_weather"
    args = json.loads(tc["function"]["arguments"])
    assert "city" in args, "arguments missing city"
    print("finish_reason:", j["choices"][0]["finish_reason"])

    print("\n== tool result round-trip ==")
    out2 = chat({
        "model": "freecode-free",
        "max_tokens": 512,
        "stream": False,
        "messages": [
            {"role": "user", "content": "请调用 get_weather 工具查询北京现在的天气，拿到结果后再回答。"},
            {"role": "assistant", "content": msg.get("content"), "tool_calls": tcs},
            {"role": "tool", "tool_call_id": tc["id"], "content": json.dumps({"weather": "sunny", "temp_c": 22}, ensure_ascii=False)},
        ],
        "tools": [WEATHER_TOOL],
    })
    print(out2[:1500])
    print("RESULT nonstream tools: OK")
    return tc["id"]


def test_stream():
    print("\n== stream tool call ==")
    payload = {
        "model": "freecode-free",
        "max_tokens": 512,
        "stream": True,
        "messages": [{"role": "user", "content": "请调用 get_weather 工具查询上海现在的天气。"}],
        "tools": [WEATHER_TOOL],
        "tool_choice": "auto",
    }
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        lines = [ln.decode("utf-8", "replace").strip() for ln in resp]
    data_lines = [ln[5:].strip() for ln in lines if ln.startswith("data:")]
    print("chunks:", len(data_lines))
    names, args, finish = {}, {}, None
    for d in data_lines:
        if d == "[DONE]":
            continue
        try:
            j = json.loads(d)
        except Exception:
            continue
        ch = j.get("choices", [{}])[0]
        delta = ch.get("delta") or {}
        for tc in delta.get("tool_calls", []) or []:
            idx = tc.get("index", 0)
            fn = tc.get("function") or {}
            if fn.get("name"):
                names[idx] = fn["name"]
            if fn.get("arguments"):
                args[idx] = args.get(idx, "") + fn["arguments"]
        if ch.get("finish_reason"):
            finish = ch["finish_reason"]
    print("names:", names)
    print("args raw:", args)
    print("finish_reason:", finish)
    assert any(n == "get_weather" for n in names.values()), "no tool name in stream"
    assert finish == "tool_calls", "finish_reason should be tool_calls"
    last_args = list(args.values())[-1]
    json.loads(last_args)  # 必须是合法 JSON
    print("RESULT stream tools: OK")


if __name__ == "__main__":
    try:
        test_nonstream()
        test_stream()
        print("\nALL TOOL TESTS PASSED")
    except Exception as e:
        print("FAILED:", repr(e))
        sys.exit(1)
