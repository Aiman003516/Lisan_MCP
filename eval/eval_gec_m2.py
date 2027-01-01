"""Official M2-based GEC Evaluation for Lisan_MCP (QALB-2014/2015 & ZAEBUC).

STRICT POLICY:
- Non-Commercial datasets live strictly inside gitignored `eval/datasets/gec_eval_nc/`.
- Runs `lisan-mcp.exe --no-nc` in TWO clearly separated modes:
  1. `L1_strict`: undisputed `L1` deterministic rules only (no OOV, no GR.*).
  2. `L1_L2_full`: `L1` + `L2` (`OOV.UNKNOWN_WORD`, `OH.HAMZA.PROPER_NOUN`, `GR.*`).
- Uses `Brain B v2 Medium` consensus gating optionally on `GR.HAMZA.CASE_PRONOUN` (`--with-brain-b`).
- Never tunes on test splits! Outputs exact token-span TP, FP, FN, Precision, Recall, F0.5, and FP/1k words.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
GEC_DIR = ROOT / "eval" / "datasets" / "gec_eval_nc"
OUT_JSON = ROOT / "eval" / "gec_m2_results.json"
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"

sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "pipeline"))
from eval_runner import McpStdioClient  # noqa: E402


def parse_m2(path: Path) -> list[tuple[list[str], dict[tuple[int, int], set[str]]]]:
    """Parse M2 file into list of (src_tokens, gold_edits_by_span)."""
    sentences: list[tuple[list[str], dict[tuple[int, int], set[str]]]] = []
    cur_toks: list[str] | None = None
    cur_edits: dict[tuple[int, int], set[str]] = {}

    for raw_ln in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = raw_ln.strip()
        if not ln:
            if cur_toks is not None:
                sentences.append((cur_toks, cur_edits))
                cur_toks = None
                cur_edits = {}
            continue
        if ln.startswith("S "):
            cur_toks = ln[2:].split()
            cur_edits = {}
        elif ln.startswith("A ") and cur_toks is not None:
            parts = ln[2:].split("|||")
            if len(parts) < 3:
                continue
            span_s = parts[0].split()
            if len(span_s) != 2:
                continue
            s, e = int(span_s[0]), int(span_s[1])
            etype = parts[1]
            corr = parts[2]
            if etype == "noop" or (s == -1 and e == -1):
                continue
            cur_edits.setdefault((s, e), set()).add(corr)

    if cur_toks is not None:
        sentences.append((cur_toks, cur_edits))
    return sentences


def char_offsets_for_tokens(tokens: list[str]) -> list[tuple[int, int]]:
    offsets = []
    pos = 0
    for t in tokens:
        offsets.append((pos, pos + len(t)))
        pos += len(t) + 1  # joined by single space
    return offsets


def map_finding_to_token_span(fs: int, fe: int, tok_offsets: list[tuple[int, int]]) -> tuple[int, int] | None:
    s_idx = None
    e_idx = None
    for i, (ts, te) in enumerate(tok_offsets):
        if te > fs and ts < fe:
            if s_idx is None:
                s_idx = i
            e_idx = i + 1
    if s_idx is None or e_idx is None:
        return None
    return (s_idx, e_idx)


def f_beta(p: float, r: float, beta: float = 0.5) -> float:
    b2 = beta * beta
    if p + r == 0:
        return 0.0
    return (1 + b2) * p * r / (b2 * p + r)


def eval_file(
    client: McpStdioClient,
    m2_path: Path,
    mode: str,
    max_sents: int = 0,
    brain_b: Any | None = None,
) -> dict[str, Any]:
    sents = parse_m2(m2_path)
    if max_sents > 0:
        sents = sents[:max_sents]

    total_words = 0
    total_gold = 0
    tp_span = 0
    tp_exact = 0
    fp_span = 0
    fp_by_rule: Counter[str] = Counter()
    tp_by_rule: Counter[str] = Counter()

    t0 = time.perf_counter()
    for tokens, gold_edits in sents:
        total_words += len(tokens)
        total_gold += len(gold_edits)
        sent = " ".join(tokens)
        tok_offsets = char_offsets_for_tokens(tokens)

        use_oov = mode in ("L1_L2_full", "L1_L2_brain_b")
        use_gr = mode in ("L1_L2_full", "L1_L2_brain_b")

        sp = client.call_tool("check_spelling", {
            "text": sent,
            "include_oov": use_oov,
            "include_grammar": False,
            "include_style_advisories": False,
            "protect_quotes": False,
            "protect_quran_and_poetry": True,
        })
        st = client.call_tool("check_style", {
            "text": sent,
            "include_oov": False,
            "include_grammar": use_gr,
            "include_style_advisories": False,
            "protect_quotes": False,
            "protect_quran_and_poetry": True,
        })

        # Keep unique predicted token spans
        pred_by_span: dict[tuple[int, int], tuple[str, str | None]] = {}
        raw_findings = sp.get("findings", []) + st.get("findings", [])
        b_tags = None
        for f in raw_findings:
            lvl = f["level"]
            rid = f["rule_id"]
            if mode == "L1_strict" and lvl != "L1":
                continue
            if mode in ("L1_L2_full", "L1_L2_brain_b") and lvl not in ("L1", "L2"):
                continue
            # Optional Dual-Brain filter for GR.HAMZA.CASE_PRONOUN when `brain_b` is active
            if mode == "L1_L2_brain_b" and rid == "GR.HAMZA.CASE_PRONOUN" and f.get("origin") == "brain_a_case" and brain_b is not None:
                if b_tags is None:
                    b_tags = brain_b.predict(tokens)
                # Keep only if Brain B agrees on case
                span = map_finding_to_token_span(f["span"]["start_char"], f["span"]["end_char"], tok_offsets)
                if not span:
                    continue
                bt = b_tags[span[0]]
                sug = f.get("suggestion") or ""
                exp = "n" if "ؤ" in sug else ("g" if "ئ" in sug else "a")
                if bt.get("cas") != exp or bt.get("cas_conf", 0) < 0.85:
                    continue
            span = map_finding_to_token_span(f["span"]["start_char"], f["span"]["end_char"], tok_offsets)
            if span is None:
                continue
            if span not in pred_by_span:
                pred_by_span[span] = (rid, f.get("suggestion"))

        for span, (rid, sug) in pred_by_span.items():
            # Match exact span OR overlapping single-token edit
            matched_golds = gold_edits.get(span)
            if matched_golds is None:
                # Check if a gold edit overlaps this span (common for merged/split words)
                for (gs, ge), gset in gold_edits.items():
                    if gs < span[1] and ge > span[0]:
                        matched_golds = gset
                        break
            if matched_golds is not None:
                tp_span += 1
                tp_by_rule[rid] += 1
                if sug is not None and sug.strip() in matched_golds:
                    tp_exact += 1
            else:
                fp_span += 1
                fp_by_rule[rid] += 1

    elapsed = round(time.perf_counter() - t0, 2)
    fn_span = max(0, total_gold - tp_span)
    p_det = tp_span / (tp_span + fp_span) if (tp_span + fp_span) else 0.0
    p_exact = tp_exact / (tp_span + fp_span) if (tp_span + fp_span) else 0.0
    r_det = tp_span / total_gold if total_gold else 0.0
    r_exact = tp_exact / total_gold if total_gold else 0.0

    return {
        "file": m2_path.name,
        "mode": mode,
        "sentences": len(sents),
        "words": total_words,
        "gold_edits": total_gold,
        "elapsed_s": elapsed,
        "tp_span": tp_span,
        "tp_exact": tp_exact,
        "fp": fp_span,
        "fn_span": fn_span,
        "precision_span": round(p_det, 4),
        "recall_span": round(r_det, 4),
        "f0_5_span": round(f_beta(p_det, r_det, 0.5), 4),
        "precision_exact": round(p_exact, 4),
        "recall_exact": round(r_exact, 4),
        "f0_5_exact": round(f_beta(p_exact, r_exact, 0.5), 4),
        "fp_per_1k_words": round(fp_span * 1000 / max(total_words, 1), 3),
        "top_tp_rules": tp_by_rule.most_common(10),
        "top_fp_rules": fp_by_rule.most_common(10),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-sents", type=int, default=0, help="0 = full split")
    parser.add_argument("--with-brain-b", action="store_true")
    args = parser.parse_args()

    targets = [
        ("qalb14_dev", GEC_DIR / "qalb14" / "qalb14_dev.nopnx.m2"),
        ("qalb14_test", GEC_DIR / "qalb14" / "qalb14_test.nopnx.m2"),
        ("qalb15_L1_test", GEC_DIR / "qalb15" / "qalb15_L1-test.nopnx.m2"),
        ("qalb15_L2_test", GEC_DIR / "qalb15" / "qalb15_L2-test.nopnx.m2"),
        ("zaebuc_dev_nopnx", GEC_DIR / "zaebuc" / "zaebuc_dev.nopnx.m2"),
        ("zaebuc_test_nopnx", GEC_DIR / "zaebuc" / "zaebuc_test.nopnx.m2"),
        ("zaebuc_test_pnx", GEC_DIR / "zaebuc" / "zaebuc_test.m2"),
    ]

    brain_b = None
    if args.with_brain_b:
        from brain_b_runner import BrainBOnnx  # noqa: E402
        brain_b = BrainBOnnx(variant="medium", models_dir=ROOT / "data" / "models" / "brains_v2")

    client = McpStdioClient(EXE, DB, extra_args=["--no-nc"])
    client.initialize()
    results: dict[str, Any] = {"max_sents": args.max_sents, "benchmarks": {}}
    try:
        modes = ["L1_strict", "L1_L2_full"] + (["L1_L2_brain_b"] if args.with_brain_b else [])
        for label, path in targets:
            if not path.exists():
                continue
            results["benchmarks"][label] = {}
            for m in modes:
                r = eval_file(client, path, m, max_sents=args.max_sents, brain_b=brain_b)
                results["benchmarks"][label][m] = r
                print(
                    f"[{label} | {m}] sents={r['sentences']} words={r['words']:,} gold={r['gold_edits']} | "
                    f"TP={r['tp_span']} (exact={r['tp_exact']}) FP={r['fp']} FN={r['fn_span']} | "
                    f"P={r['precision_span']:.4f} R={r['recall_span']:.4f} F0.5={r['f0_5_span']:.4f} | "
                    f"FP/1k={r['fp_per_1k_words']}",
                    flush=True,
                )
    finally:
        client.close()

    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved -> {OUT_JSON}")


if __name__ == "__main__":
    main()
