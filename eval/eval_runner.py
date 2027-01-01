"""External benchmark runner for Lisan_MCP over live stdio MCP JSON-RPC.

Measures Precision, Recall, F0.5, and protected-span edit violations against any
externally supplied human-annotated JSONL dataset. Never fabricates scores.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline.mcp_client import McpStdioClient  # noqa: E402, F401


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
