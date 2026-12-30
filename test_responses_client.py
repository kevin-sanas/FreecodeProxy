#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Responses API 冒烟测试（需要已打入新 hook 的 freecode 正在运行）

覆盖：非流式 /v1/responses、流式 SSE 事件、function 工具调用回程。
"""
import json
import sys
import urllib.request
import uuid
from pathlib import Path as _Path

_sys = sys
_sys.path.insert(0, str(_Path(__file__).resolve().parent))
import proxy_config as pc

BASE = pc.get_base_url()
KEY = pc.get_api_key()


def post(path, payload):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"},
    )
    return urllib.request.urlopen(req, timeout=180)


def main():
    tool = {
        "type": "function",
        "name": "get_weather",
        "description": "Get current weather for a city",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
    }

    print("== /v1/responses non-stream ==")
    payload = {
        "model": "freecode-free",
        "instructions": "You are a concise assistant.",
        "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Reply with exactly one word: PONG"}]}],
        "max_output_tokens": 128,
        "stream": False,
    }
    resp = json.loads(post("/responses", payload).read().decode("utf-8"))
    print(json.dumps(resp, ensure_ascii=False)[:800])
    assert resp.get("object") == "response" and resp.get("status") == "completed", resp
    texts = [p.get("text", "") for item in resp.get("output", []) if item.get("type") == "message" for p in item.get("content", [])]
    print("RESULT:", "OK" if any(t.strip() for t in texts) else "EMPTY")
    assert any(t.strip() for t in texts)

    print("\n== /v1/responses stream ==")
    payload = {
        "model": "freecode-free",
        "instructions": "You are a concise assistant.",
        "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Reply with exactly one word: STREAMED"}]}],
        "max_output_tokens": 128,
        "stream": True,
    }
    names, done_resp = [], None
    with post("/responses", payload) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = json.loads(line[5:].strip())
            names.append(data.get("type"))
            if data.get("type") == "response.completed":
                done_resp = data.get("response")
    print("events:", names[:6], "...", names[-3:])
    assert names and names[0] == "response.created" and "response.output_text.delta" in names and names[-1] == "response.completed", names
    assert done_resp and done_resp.get("status") == "completed"
    print("RESULT: OK")

    print("\n== /v1/responses stream + tool call ==")
    call_id = "call_" + uuid.uuid4().hex[:12]
    payload = {
        "model": "freecode-free",
        "instructions": "You must call the get_weather tool for the city the user asks about. Do not answer in text.",
        "input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "What is the weather in Shanghai? Use the get_weather tool."}]}],
        "tools": [tool],
        "tool_choice": {"type": "function", "name": "get_weather"},
        "max_output_tokens": 256,
        "stream": True,
    }
    tool_item, done_resp, names = None, None, []
    with post("/responses", payload) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = json.loads(line[5:].strip())
            names.append(data.get("type"))
            if data.get("type") == "response.completed":
                done_resp = data.get("response")
    if done_resp:
        for item in done_resp.get("output", []):
            if item.get("type") == "function_call":
                tool_item = item
                break
    print("events:", names[:6], "...", names[-3:])
    if tool_item:
        print("tool_call:", tool_item.get("name"), tool_item.get("call_id"), tool_item.get("arguments", "")[:120])
        assert tool_item.get("name") == "get_weather" and tool_item.get("call_id")
        json.loads(tool_item.get("arguments", "{}"))
        print("RESULT: OK")
    else:
        print("RESULT: 上游本轮未返回工具调用（模型行为，不一定是代理错误）；响应片段：",
              json.dumps(done_resp, ensure_ascii=False)[:400] if done_resp else names)
        sys.exit(2)


if __name__ == "__main__":
    main()
