"""MCP stdio 서버 실제 프로토콜 점검.

mcp_server.py 를 자식 프로세스로 띄워 JSON-RPC 로 대화한다(클라이언트가 하는 것과 같은 방식).
실행: CREWPASS_OFFLINE=1 python3 tests/test_mcp_stdio.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "mcp_server.py")

env = dict(os.environ)
env.setdefault("CREWPASS_OFFLINE", "1")

proc = subprocess.Popen([sys.executable, SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True, cwd=ROOT, env=env)

PASS = FAIL = 0


def call(msg: dict) -> dict:
    proc.stdin.write(json.dumps(msg) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    return json.loads(line)


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  {detail}")


init = call({"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                        "clientInfo": {"name": "stdio-test", "version": "0"}}})
check("initialize", init["result"]["serverInfo"]["name"] == "crewpass", str(init)[:120])

proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
proc.stdin.flush()

tools = call({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
check("tools/list", {t["name"] for t in tools} == {"search_jobs", "get_job", "list_sources", "connect_job"})

res = call({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "search_jobs", "arguments": {"near": "미사역", "radius_km": 10, "limit": 3}}})
payload = json.loads(res["result"]["content"][0]["text"])
check("위치 검색", payload["count"] >= 0 and payload["anchor"]["label"], str(payload.get("count")))
check("출처 포함", all(j.get("source_url") and j.get("collected_at") for j in payload["jobs"]))

if payload["jobs"]:
    jid = payload["jobs"][0]["id"]
    got = call({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "get_job", "arguments": {"id": jid}}})
    check("get_job", json.loads(got["result"]["content"][0]["text"])["id"] == jid)

    conn = call({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                 "params": {"name": "connect_job", "arguments": {"id": jid, "kind": "link"}}})
    check("connect_job", conn["result"]["structuredContent"]["ok"] is True)

bad = call({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
            "params": {"name": "nope", "arguments": {}}})
check("오류 응답", bad["result"].get("isError") is True)

unknown = call({"jsonrpc": "2.0", "id": 7, "method": "resources/nope"})
check("unknown method", unknown["error"]["code"] == -32601)

proc.stdin.close()
proc.wait(timeout=10)
print(f"\nPASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
