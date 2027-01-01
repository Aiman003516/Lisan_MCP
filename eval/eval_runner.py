"""External benchmark runner for Lisan_MCP over live stdio MCP JSON-RPC.

Measures Precision, Recall, F0.5, and protected-span edit violations against any
externally supplied human-annotated JSONL dataset. Never fabricates scores.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


class McpStdioClient:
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

    def initialize(self) -> dict[str, Any]:
        res = self.request(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "lisan-eval-runner", "version": "0.1.0"},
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
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.terminate()
            self.proc.wait(timeout=3)
        except Exception:
            self.proc.kill()


def compute_f_beta(precision: float, recall: float, beta: float = 0.5) -> float:
    if precision == 0.0 and recall == 0.0:
        return 0.0
    b2 = beta * beta
    return (1 + b2) * precision * recall / (b2 * precision + recall)


def evaluate(exe: Path, db: Path, dataset: Path, include_style: bool) -> dict[str, Any]:
    if not dataset.exists():
        raise FileNotFoundError(
            f"External dataset not found: {dataset}\n"
            "Download a real human-annotated benchmark (see eval/README.md)."
        )

    client = McpStdioClient(exe, db)
    tp = fp = fn = 0
    protected_violations = 0
    total_words = 0
    rows = 0

    try:
        client.initialize()
        with dataset.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                item = json.loads(line)
                text = item["text"]
                total_words += len(text.split())
                rows += 1

                gold = {(e["original"], e.get("suggestion")) for e in item.get("gold_edits", [])}
                spelling = client.call_tool(
                    "check_spelling",
                    {"text": text, "include_style_advisories": include_style},
                )
                style = client.call_tool(
                    "check_style",
                    {"text": text, "include_style_advisories": include_style},
                )
                all_findings = spelling.get("findings", []) + style.get("findings", [])
                protected_spans = spelling.get("text_stats", {}).get("protected_spans", [])

                preds: set[tuple[str, str | None]] = set()
                for fd in all_findings:
                    if fd.get("severity") == "style_advisory" and not include_style:
                        continue
                    sp = fd["span"]
                    for ps in protected_spans:
                        psp = ps["span"]
                        if sp["start_char"] < psp["end_char"] and sp["end_char"] > psp["start_char"]:
                            protected_violations += 1
                    preds.add((fd["original"], fd.get("suggestion")))

                tp += len(preds & gold)
                fp += len(preds - gold)
                fn += len(gold - preds)
    finally:
        client.close()

    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    f05 = compute_f_beta(precision, recall, 0.5)
    fp_per_1k = (fp / total_words * 1000.0) if total_words > 0 else 0.0

    return {
        "dataset": str(dataset),
        "rows_evaluated": rows,
        "total_words": total_words,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f0_5": round(f05, 4),
        "fp_per_1k_words": round(fp_per_1k, 3),
        "protected_span_violations": protected_violations,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Lisan_MCP against an external JSONL dataset")
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--include-style", action="store_true")
    args = parser.parse_args()
    metrics = evaluate(args.exe, args.db, args.dataset, args.include_style)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    if metrics["protected_span_violations"] > 0:
        sys.exit(2)


if __name__ == "__main__":
    main()
