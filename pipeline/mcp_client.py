"""Production stdio JSON-RPC client for `lisan-mcp` (zero external dependencies).

Shared by `pipeline/docx_engine.py`, `eval/*`, and downstream stdio MCP clients.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


class McpStdioClient:
    """Managed JSON-RPC 2.0 client speaking to `lisan-mcp` over stdio."""

    def __init__(self, exe: Path, db: Path, extra_args: list[str] | None = None) -> None:
        cmd = [str(exe), "--db", str(db)]
        if extra_args:
            cmd.extend(extra_args)
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._id = 0

    def __enter__(self) -> "McpStdioClient":
        self.initialize()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._id += 1
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            payload["params"] = params
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            err = self.proc.stderr.read() if self.proc.stderr else ""
            raise RuntimeError(f"MCP server closed stdout unexpectedly. stderr:\n{err}")
        return json.loads(line)

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def initialize(self, client_name: str = "lisan-mcp-client", client_version: str = "0.3.0") -> dict[str, Any]:
        res = self.request(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": client_name, "version": client_version},
            },
        )
        self.notify("notifications/initialized")
        return res

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        res = self.request("tools/call", {"name": name, "arguments": arguments})
        content = res["result"]["content"][0]["text"]
        return json.loads(content)

    def close(self) -> None:
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
                self.proc.wait(timeout=2)
            except Exception:
                pass
        for stream in (self.proc.stdout, self.proc.stderr):
            try:
                if stream and not stream.closed:
                    stream.close()
            except Exception:
                pass
