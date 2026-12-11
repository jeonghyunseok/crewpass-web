#!/usr/bin/env python3
"""크루패스 MCP 서버 (stdio, JSON-RPC 2.0).

Claude Desktop·Cursor 등 MCP 클라이언트에 아래처럼 등록한다.

```json
{
  "mcpServers": {
    "crewpass": {
      "command": "python3",
      "args": ["/workspace/projects/crewpass-web/mcp_server.py"]
    }
  }
}
```

한 줄씩 JSON-RPC 메시지를 읽어 응답을 쓴다(stdout은 프로토콜 전용, 로그는 stderr).
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import mcp_core  # noqa: E402


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                         "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            sys.stdout.flush()
            continue

        # batch 지원
        if isinstance(msg, list):
            replies = [r for r in (mcp_core.handle(m) for m in msg) if r is not None]
            if replies:
                sys.stdout.write(json.dumps(replies, ensure_ascii=False) + "\n")
                sys.stdout.flush()
            continue

        reply = mcp_core.handle(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
