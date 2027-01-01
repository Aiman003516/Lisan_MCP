"""Track 5: Clean-Room Onboarding Audit.

Simulates a brand-new GitHub user cloning ONLY tracked files into an empty temp directory
(no `data/` packs, no `eval/datasets/`, no hardcoded paths!), running the exact Quick Start
steps from `README.md`:
1. `python -m unittest discover -s pipeline -v`
2. `python -m pipeline.build_db`
3. Starting `lisan-mcp.exe --db data/lisan_core.db --no-nc` over stdio and checking `initialize` + `tools/list` + `check_spelling`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "target" / "release" / ("lisan-mcp.exe" if os.name == "nt" else "lisan-mcp")

def main() -> None:
    with tempfile.TemporaryDirectory(prefix="lisan_cleanroom_") as tmp:
        td = Path(tmp)
        for d in ("pipeline", "rules", "schema", "tests"):
            shutil.copytree(ROOT / d, td / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        # 1) Python tests from clean room
        r1 = subprocess.run(["python", "-m", "unittest", "discover", "-s", "pipeline", "-v"], cwd=td, capture_output=True, text=True, encoding="utf-8")
        assert r1.returncode == 0, r1.stderr

        # 2) Build base DB from scratch (no downloads, relative paths only!)
        r2 = subprocess.run(["python", "-m", "pipeline.build_db"], cwd=td, capture_output=True, text=True, encoding="utf-8")
        assert r2.returncode == 0, r2.stderr
        build_info = json.loads(r2.stdout)

        # 3) Live stdio startup from clean room using ONLY relative `--db data/lisan_core.db`
        proc = subprocess.Popen(
            [str(EXE), "--db", "data/lisan_core.db", "--no-nc"],
            cwd=td,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        assert proc.stdin and proc.stdout and proc.stderr
        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "cleanroom", "version": "1.0"}},
        }) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n")
        proc.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "check_spelling", "arguments": {"text": "الاطفال يلعبون امام المدرسه الان."}},
        }) + "\n")
        proc.stdin.flush()
        proc.stdin.close()
        out_lines = [ln.strip() for ln in proc.stdout.read().splitlines() if ln.strip()]
        proc.wait(timeout=10)
        assert len(out_lines) == 3, f"Expected 3 pure JSON-RPC lines, got {len(out_lines)}: {out_lines}"
        init_obj = json.loads(out_lines[0])
        tools_obj = json.loads(out_lines[1])
        call_obj = json.loads(out_lines[2])
        parsed_call = json.loads(call_obj["result"]["content"][0]["text"])
        origs = [f["original"] for f in parsed_call["findings"]]
        assert "الاطفال" in origs and "امام" in origs and "المدرسه" in origs and "الان" in origs

        print(json.dumps({
            "cleanroom_ok": True,
            "python_tests": "PASSED",
            "rules_loaded": build_info.get("rules_loaded"),
            "db_bytes": build_info.get("db_size_bytes"),
            "jsonrpc_lines": len(out_lines),
            "tool_count": len(tools_obj["result"]["tools"]),
            "server_info": init_obj["result"]["serverInfo"],
            "sample_findings": origs,
        }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
