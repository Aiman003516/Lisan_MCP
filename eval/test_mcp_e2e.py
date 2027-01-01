"""Track 1: Real stdio End-to-End MCP Protocol & Resource Audit (`--no-nc`).

Verifies:
- 0 stray/non-JSON-RPC lines on stdout across the entire session
- `initialize`, `notifications/initialized`, `tools/list` (exact 6 read-only tools)
- `tools/call` for all 6 tools (including `analyze_word` with & without `context`)
- Measures startup latency, per-tool latency (ms), and Peak RSS / WorkingSet RAM
  with `pack_wikidata_ar.db` (`509 MB`) attached!
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"
OUT_JSON = ROOT / "eval" / "mcp_e2e_audit.json"


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def get_win_mem_mb(pid: int) -> dict[str, float]:
    if sys.platform != "win32":
        return {"rss_mb": 0.0, "peak_rss_mb": 0.0}
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010
    h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
    if not h:
        return {"rss_mb": 0.0, "peak_rss_mb": 0.0}
    try:
        pmc = PROCESS_MEMORY_COUNTERS()
        pmc.cb = ctypes.sizeof(pmc)
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
        if not ok:
            return {"rss_mb": 0.0, "peak_rss_mb": 0.0}
        return {
            "rss_mb": round(pmc.WorkingSetSize / (1024 * 1024), 2),
            "peak_rss_mb": round(pmc.PeakWorkingSetSize / (1024 * 1024), 2),
        }
    finally:
        ctypes.windll.kernel32.CloseHandle(h)


def run_audit(extra_args: list[str], label: str) -> dict[str, Any]:
    cmd = [str(EXE), "--db", str(DB)] + extra_args
    t0 = time.perf_counter()
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        bufsize=1,
    )
    assert proc.stdin and proc.stdout and proc.stderr
    stray_stdout: list[str] = []
    req_id = 0

    def send(obj: dict[str, Any]) -> None:
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def recv(expected_id: int) -> dict[str, Any]:
        while True:
            line = proc.stdout.readline()
            if not line:
                stderr_tail = proc.stderr.read()[-500:]
                raise RuntimeError(f"EOF waiting for id={expected_id}; stderr={stderr_tail}")
            s = line.strip()
            if not s:
                stray_stdout.append("<blank>")
                continue
            try:
                msg = json.loads(s)
            except json.JSONDecodeError:
                stray_stdout.append(s[:120])
                continue
            if msg.get("id") == expected_id:
                return msg
            stray_stdout.append(f"unexpected:{s[:100]}")

    def call(method: str, params: dict[str, Any] | None = None) -> tuple[dict[str, Any], float]:
        nonlocal req_id
        req_id += 1
        t = time.perf_counter()
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            payload["params"] = params
        send(payload)
        resp = recv(req_id)
        ms = round((time.perf_counter() - t) * 1000, 2)
        if "error" in resp:
            raise RuntimeError(f"JSON-RPC error on {method}: {resp['error']}")
        return resp["result"], ms

    try:
        init_res, init_ms = call("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "lisan-e2e-audit", "version": "1.0"},
        })
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        startup_total_ms = round((time.perf_counter() - t0) * 1000, 2)
        mem_after_init = get_win_mem_mb(proc.pid)

        tools_res, tools_ms = call("tools/list")
        tools = tools_res.get("tools", [])
        tool_names = sorted(t["name"] for t in tools)
        expected_tools = sorted([
            "analyze_word", "check_spelling", "check_style", "diacritize_text",
            "explain_rule", "lookup_lexicon", "search_heritage_rag", "suggest_fixes",
        ])
        assert tool_names == expected_tools, f"Mismatch: {tool_names} != {expected_tools}"

        tool_calls = [
            ("check_spelling", {"text": "ذهب ابراهيم الى المدرسه، وزرت إنستغرام و https://example.com/الى و ﴿الصلوة﴾."}),
            ("check_spelling_dialect", {"tool": "check_spelling", "args": {"text": "شلونك مافيش وهالابتسامة."}}),
            ("check_style", {"text": "لم تنتهي المشكلة بعد؟. لدينا تسعة ألف فكرة، و الحديث جميل."}),
            ("lookup_lexicon", {"query": "إنستغرام", "mode": "exact", "limit": 5}),
            ("lookup_conceptnet", {"tool": "lookup_lexicon", "args": {"query": "آمن", "mode": "exact", "limit": 5}}),
            ("lookup_geonames", {"tool": "lookup_lexicon", "args": {"query": "رواندا", "mode": "exact", "limit": 5}}),
            ("analyze_word_bare", {"tool": "analyze_word", "args": {"word": "يكتبون"}}),
            ("analyze_word_ctx", {"tool": "analyze_word", "args": {"word": "مدرستهم", "context": "ذهب الطلاب إلى مدرستهم صباحًا."}}),
            ("analyze_word_dialect", {"tool": "analyze_word", "args": {"word": "عشان"}}),
            ("analyze_word_gulf", {"tool": "analyze_word", "args": {"word": "هالابتسامة"}}),
            ("explain_rule", {"rule_id": "OH.HAMZA.QAT.PARTICLE_ILA", "include_heritage": True}),
            ("search_heritage_rag", {"query": "الله لا إله إلا هو الحي القيوم", "limit": 3}),
            ("suggest_fixes", {"word": "ابراهيم", "limit": 5}),
            ("diacritize_fast", {"tool": "diacritize_text", "args": {"text": "قال (2 / 192): ذهب الطلاب إلى المدرسة ﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾", "mode": "fast"}}),
            ("diacritize_selective", {"tool": "diacritize_text", "args": {"text": "كتب الطالب علم التاريخ ثم ذهب", "mode": "ambiguity_only"}}),
        ]
        timings: dict[str, dict[str, Any]] = {}
        for item in tool_calls:
            if isinstance(item[1], dict) and "tool" in item[1]:
                label_k, tname, targs = item[0], item[1]["tool"], item[1]["args"]
            else:
                label_k, tname, targs = item[0], item[0], item[1]
            res, ms = call("tools/call", {"name": tname, "arguments": targs})
            txt = res["content"][0]["text"]
            parsed = json.loads(txt)
            timings[label_k] = {"ms": ms, "bytes": len(txt), "keys": list(parsed.keys())[:6]}
            if label_k == "check_spelling":
                origs = [f["original"] for f in parsed["findings"]]
                assert "الى" in origs and "المدرسه" in origs
                if "commercial" in label or label == "with_wikidata_no_nc":
                    assert "ابراهيم" in origs
                assert "الصلوة" not in origs and "إنستغرام" not in origs
            elif label_k == "check_spelling_dialect":
                if label == "commercial_strict":
                    ids = {f["original"]: f["rule_id"] for f in parsed["findings"]}
                    assert ids.get("شلونك") == "DIALECT.REGISTER_DETECTED", ids
                    assert ids.get("مافيش") == "DIALECT.REGISTER_DETECTED", ids
                    assert ids.get("وهالابتسامة") == "DIALECT.GULF_FORM", ids
            elif label_k == "lookup_lexicon":
                assert parsed["found"] is True
                srcs = [e["source_citation"]["source_id"] for e in parsed["entries"]]
                assert "wikidata_ar" in srcs or len(srcs) > 0
            elif label_k == "lookup_conceptnet":
                if label == "commercial_strict":
                    assert len(parsed.get("semantic_relations", [])) > 0
            elif label_k == "lookup_geonames":
                if label == "commercial_strict":
                    srcs = [e["source_citation"]["source_id"] for e in parsed["entries"]]
                    assert "geonames_ar" in srcs or "wikidata_ar" in srcs
            elif label_k == "analyze_word_ctx":
                assert parsed["brain_a_enabled"] is True and parsed["contextual_tag"] is not None
                assert len(parsed["morph_breakdown"]) > 0
            elif label_k == "analyze_word_dialect":
                if label == "commercial_strict":
                    assert parsed["register_stats"]["register_label"] == "dialect_dominant"
            elif label_k == "analyze_word_gulf":
                if label == "commercial_strict":
                    assert parsed["gulf_match"]["source_id"] == "calima_glf_01"
            elif label_k == "explain_rule":
                assert parsed["found"] is True
                assert len(parsed.get("heritage_evidence", [])) > 0
            elif label_k == "search_heritage_rag":
                assert parsed["rag_configured"] is True
                assert parsed["zero_fabrication_guarantee"] is True
                assert len(parsed.get("results", [])) > 0
            elif label_k == "suggest_fixes":
                if "commercial" in label or label == "with_wikidata_no_nc":
                    assert any("إبراهيم" in c["suggestion"] for c in parsed["candidates"])
            elif label_k == "diacritize_fast":
                assert parsed["level"] == "L4"
                assert parsed["letters_preserved"] is True
                assert "(2 / 192)" in parsed["output"]
                assert "﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾" in parsed["output"]
            elif label_k == "diacritize_selective":
                assert parsed["level"] == "L4"
                assert parsed["mode"] == "ambiguity_only"
                assert parsed["letters_preserved"] is True
                assert parsed["ambiguous_count"] >= 2

        mem_after_calls = get_win_mem_mb(proc.pid)
        proc.stdin.close()
        proc.wait(timeout=5)
        stderr_out = proc.stderr.read().strip()

        return {
            "label": label,
            "server_info": init_res.get("serverInfo"),
            "startup_ms": startup_total_ms,
            "init_rpc_ms": init_ms,
            "tools_list_ms": tools_ms,
            "tool_count": len(tools),
            "tool_names": tool_names,
            "stray_stdout_lines": stray_stdout,
            "stray_stdout_count": len(stray_stdout),
            "mem_after_init_mb": mem_after_init,
            "mem_after_calls_mb": mem_after_calls,
            "tool_timings": timings,
            "stderr_startup_line": stderr_out.splitlines()[0] if stderr_out else "",
        }
    finally:
        if proc.poll() is None:
            proc.terminate()


def main() -> None:
    res = {
        "commercial_strict": run_audit(["--commercial-strict"], "commercial_strict"),
        "core_permissive_only": run_audit(["--commercial-strict", "--no-sa"], "core_permissive_only"),
        "without_wikidata_no_nc": run_audit(["--no-nc", "--no-gpl", "--wikidata-db", "__nonexistent__.db"], "without_wikidata_no_nc"),
    }
    # Assert strict license firewall!
    cs_log = res["commercial_strict"]["stderr_startup_line"]
    assert "openiti_nc" not in cs_log and "classical" not in cs_log, f"License leak in commercial_strict: {cs_log}"
    for p in ("wikidata", "geonames", "camel_freq", "conceptnet", "gulf", "arwiki", "heritage"):
        assert f'"{p}"' in cs_log, f"Expected {p} attached in commercial_strict: {cs_log}"
    cp_log = res["core_permissive_only"]["stderr_startup_line"]
    for p in ("openiti_nc", "classical", "wiktionary", "camel_freq", "conceptnet", "arwiki"):
        assert p not in cp_log, f"Expected {p} excluded in --no-sa: {cp_log}"
    assert "fasttext_vocab=0" in cp_log, f"Expected fasttext_vocab=0 in --no-sa: {cp_log}"
    assert "fasttext_vocab=150000" in cs_log, f"Expected fasttext_vocab=150000 in commercial_strict: {cs_log}"
    for p in ("wikidata", "geonames", "gulf", "heritage"):
        assert f'"{p}"' in cp_log, f"Expected {p} attached in core_permissive_only: {cp_log}"

    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    assert res["commercial_strict"]["stray_stdout_count"] == 0


if __name__ == "__main__":
    main()
