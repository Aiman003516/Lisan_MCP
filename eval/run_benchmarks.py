"""External human-annotated benchmark evaluator for Lisan_MCP (honest, zero fabrication).

Runs live `lisan-mcp.exe` over stdio against:
1. `Nahw-Passage.json` (QCRI, Apache-2.0, 511 human-annotated errors across 100 MSA passages)
2. `MAQAM_Q_All_uthmani.csv` & `MAQAM_Q_All_imlaay.csv` (CAMeL Lab, CC-BY-4.0, full Quran):
   - Test A: Wrapped in ornate Quranic brackets ﴿...﴾ -> MUST have 0 edits (protected-span guarantee).
   - Test B: Unbracketed raw Quranic text -> measures rule FP rate per 1,000 words (baseline before Layer 2 hash guard).

Writes structured JSON results for inclusion in BENCHMARKS.md.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eval_runner import McpStdioClient, compute_f_beta  # noqa: E402
from pipeline.normalize import normalize_plain, normalize_vocalized  # noqa: E402

ORTHO_KEYWORDS = (
    "همز",
    "الهمز",
    "تاء",
    "مربوطة",
    "مبسوطة",
    "مفتوحة",
    "الألف",
    "ألف",
    "الفارقة",
    "لينة",
    "مقصورة",
    "إملا",
    "كتابة",
    "رسم",
    "وصل",
    "قطع",
    "فصل",
    "ياء",
    "ضاد",
    "ظاء",
    "تنوين",
    "الترقيم",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def is_likely_ortho_item(item: dict[str, Any]) -> bool:
    """Heuristic slice tag ONLY (reported separately alongside overall metrics)."""
    exp = str(item.get("explanation") or "")
    err = str(item.get("error") or "")
    cor = str(item.get("correction") or "")
    # Pure spelling/hamza/alef-maqsura/ta-marbuta changes without case-ending syntax words
    if any(k in exp for k in ORTHO_KEYWORDS):
        # Keep hamza / ortho items even if explanation mentions syntactic role for hamza seat
        if any(k in exp for k in ("همز", "مربوطة", "مقصورة", "الفارقة", "وصل", "قطع", "لينة", "ضاد", "ظاء", "تنوين")):
            return True
    # Also catch single-char alef/hamza/ta/ya confusion directly
    ep, cp = normalize_plain(err), normalize_plain(cor)
    if ep != cp and len(ep) == len(cp):
        diffs = [(a, b) for a, b in zip(ep, cp) if a != b]
        ortho_pairs = {
            ("ا", "أ"), ("أ", "ا"), ("ا", "إ"), ("إ", "ا"), ("أ", "إ"), ("إ", "أ"),
            ("ة", "ه"), ("ه", "ة"), ("ى", "ي"), ("ي", "ى"), ("ض", "ظ"), ("ظ", "ض"),
            ("ؤ", "ئ"), ("ئ", "ؤ"), ("ء", "ؤ"), ("ؤ", "ء"), ("ء", "ئ"), ("ئ", "ء"),
            ("ى", "ا"), ("ا", "ى"),
        }
        if diffs and all(pair in ortho_pairs for pair in diffs):
            return True
    return False


def eval_nahw_passage(client: McpStdioClient, dataset_path: Path) -> dict[str, Any]:
    raw_items: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    passages: dict[int, str] = {}
    gold_by_pid: dict[int, list[dict[str, Any]]] = defaultdict(list)

    for item in raw_items:
        pid = int(item["passage_id"])
        passages[pid] = item["passage"]
        gold_by_pid[pid].append(item)

    total_words = sum(len(p.split()) for p in passages.values())
    tp_exact = tp_norm = 0
    fp_total = 0
    tp_ortho = 0
    fn_ortho = 0
    gold_ortho_total = 0

    rule_hits: Counter[str] = Counter()
    rule_fps: Counter[str] = Counter()
    false_positives: list[dict[str, Any]] = []
    true_positives: list[dict[str, Any]] = []

    t0 = time.perf_counter()
    for pid in sorted(passages):
        text = passages[pid]
        golds = gold_by_pid[pid]
        for g in golds:
            if is_likely_ortho_item(g):
                gold_ortho_total += 1

        # Evaluate with quote protection disabled? Keep default protect_quotes=True,
        # AND note how many protected spans appear in Nahw-Passage.
        sp = client.call_tool(
            "check_spelling",
            {
                "text": text,
                "protect_quotes": True,
                "protect_quran_and_poetry": True,
                "include_style_advisories": False,
            },
        )
        st = client.call_tool(
            "check_style",
            {
                "text": text,
                "protect_quotes": True,
                "protect_quran_and_poetry": True,
                "include_style_advisories": False,
            },
        )
        findings = [
            fd
            for fd in sp.get("findings", []) + st.get("findings", [])
            if fd.get("severity") in ("error", "warning") and not fd["rule_id"].startswith("CONS.")
        ]

        # Build lookup sets for gold items in this passage.
        gold_norm_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        matched_gold_ids: set[int] = set()
        for idx, g in enumerate(golds):
            gold_norm_map[normalize_vocalized(g["error"])].append((idx, g))

        for fd in findings:
            orig = str(fd["original"])
            sug = str(fd.get("suggestion") or "")
            rid = fd["rule_id"]
            # Strip punctuation/whitespace edge cases when matching detached waw etc.
            orig_n = normalize_vocalized(orig.strip())
            candidates = gold_norm_map.get(orig_n, [])
            matched = False
            exact_sug = False
            for idx, g in candidates:
                if idx in matched_gold_ids:
                    continue
                g_cor_n = normalize_vocalized(str(g["correction"]).strip())
                g_err_n = normalize_vocalized(str(g["error"]).strip())
                sug_n = normalize_vocalized(sug.strip())
                if orig_n == g_err_n:
                    matched = True
                    matched_gold_ids.add(idx)
                    if sug_n == g_cor_n or normalize_plain(sug) == normalize_plain(str(g["correction"])):
                        exact_sug = True
                    if is_likely_ortho_item(g):
                        tp_ortho += 1
                    true_positives.append(
                        {
                            "passage_id": pid,
                            "rule_id": rid,
                            "original": orig,
                            "suggestion": sug,
                            "gold_correction": g["correction"],
                            "exact_correction_match": exact_sug,
                        }
                    )
                    break

            if matched:
                tp_norm += 1
                if exact_sug:
                    tp_exact += 1
                rule_hits[rid] += 1
            else:
                fp_total += 1
                rule_fps[rid] += 1
                false_positives.append(
                    {
                        "passage_id": pid,
                        "rule_id": rid,
                        "original": orig,
                        "suggestion": sug,
                        "explanation": fd.get("rule_title_ar", ""),
                        "context": text[:160],
                    }
                )

        for idx, g in enumerate(golds):
            if idx not in matched_gold_ids and is_likely_ortho_item(g):
                fn_ortho += 1

    elapsed = time.perf_counter() - t0
    total_gold = len(raw_items)
    fn_all = total_gold - tp_norm

    prec_detect = tp_norm / (tp_norm + fp_total) if (tp_norm + fp_total) > 0 else 0.0
    rec_all = tp_norm / total_gold if total_gold > 0 else 0.0
    f05_all = compute_f_beta(prec_detect, rec_all, 0.5)

    prec_corr = tp_exact / (tp_norm + fp_total) if (tp_norm + fp_total) > 0 else 0.0
    rec_ortho = tp_ortho / gold_ortho_total if gold_ortho_total > 0 else 0.0
    f05_ortho = compute_f_beta(prec_detect, rec_ortho, 0.5)

    return {
        "dataset": dataset_path.name,
        "sha256": sha256_file(dataset_path),
        "license_spdx": "Apache-2.0",
        "passages": len(passages),
        "total_words": total_words,
        "total_gold_errors": total_gold,
        "gold_ortho_slice_count": gold_ortho_total,
        "elapsed_seconds": round(elapsed, 2),
        "overall": {
            "tp_span_detected": tp_norm,
            "tp_exact_correction": tp_exact,
            "fp": fp_total,
            "fn": fn_all,
            "precision_detection": round(prec_detect, 4),
            "precision_exact_correction": round(prec_corr, 4),
            "recall_all_errors": round(rec_all, 4),
            "f0_5_all_errors": round(f05_all, 4),
            "fp_per_1k_words": round(fp_total / total_words * 1000.0, 3) if total_words else 0.0,
        },
        "ortho_slice_heuristic": {
            "note": "Heuristic subset of Nahw-Passage items tagged as orthography/hamza/alef/ta-marbuta; reported alongside overall metrics.",
            "gold_count": gold_ortho_total,
            "tp": tp_ortho,
            "fn": fn_ortho,
            "recall_slice": round(rec_ortho, 4),
            "f0_5_slice_using_overall_precision": round(f05_ortho, 4),
        },
        "rule_hits": dict(rule_hits.most_common()),
        "rule_false_positives": dict(rule_fps.most_common()),
        "true_positives": true_positives,
        "false_positives": false_positives,
    }


def load_maqam_verses(csv_path: Path) -> list[tuple[int, int, str]]:
    verses: dict[tuple[int, int], list[str]] = defaultdict(list)
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            s = int(row["surah_index"])
            v = int(row["verse_index"])
            w = (row["word"] or "").strip()
            if w:
                verses[(s, v)].append(w)
    return [(s, v, " ".join(ws)) for (s, v), ws in sorted(verses.items())]


def eval_maqam(client: McpStdioClient, csv_path: Path, label: str, max_verses: int = 0) -> dict[str, Any]:
    verses = load_maqam_verses(csv_path)
    if max_verses > 0:
        verses = verses[:max_verses]
    total_words = sum(len(text.split()) for _s, _v, text in verses)

    # Test A: Wrapped in ornate Quranic brackets ﴿...﴾ in batches of 50 verses
    t0 = time.perf_counter()
    protected_violations = 0
    violation_samples: list[dict[str, Any]] = []
    batch_size = 50
    for i in range(0, len(verses), batch_size):
        chunk = verses[i : i + batch_size]
        wrapped = "\n".join(f"\ufd3f{text}\ufd3e" for _s, _v, text in chunk)
        sp = client.call_tool(
            "check_spelling",
            {
                "text": wrapped,
                "protect_quotes": True,
                "protect_quran_and_poetry": True,
                "include_style_advisories": True,
            },
        )
        st = client.call_tool(
            "check_style",
            {
                "text": wrapped,
                "protect_quotes": True,
                "protect_quran_and_poetry": True,
                "include_style_advisories": True,
            },
        )
        for fd in sp.get("findings", []) + st.get("findings", []):
            if fd["rule_id"].startswith("CONS."):
                continue
            protected_violations += 1
            if len(violation_samples) < 10:
                violation_samples.append(
                    {"rule_id": fd["rule_id"], "original": fd["original"], "suggestion": fd.get("suggestion")}
                )

    # Test B: Unbracketed raw Quranic text (measures false positives without ﴿...﴾ guard)
    unbracketed_fps: Counter[str] = Counter()
    unbracketed_samples: list[dict[str, Any]] = []
    unbracketed_total = 0
    for i in range(0, len(verses), batch_size):
        chunk = verses[i : i + batch_size]
        plain_chunk = "\n".join(text for _s, _v, text in chunk)
        sp = client.call_tool(
            "check_spelling",
            {
                "text": plain_chunk,
                "protect_quotes": True,
                "protect_quran_and_poetry": True,
                "include_style_advisories": False,
            },
        )
        st = client.call_tool(
            "check_style",
            {
                "text": plain_chunk,
                "protect_quotes": True,
                "protect_quran_and_poetry": True,
                "include_style_advisories": False,
            },
        )
        for fd in sp.get("findings", []) + st.get("findings", []):
            if fd["rule_id"].startswith("CONS."):
                continue
            rid = fd["rule_id"]
            unbracketed_fps[rid] += 1
            unbracketed_total += 1
            if len(unbracketed_samples) < 20:
                unbracketed_samples.append(
                    {"rule_id": rid, "original": fd["original"], "suggestion": fd.get("suggestion")}
                )

    elapsed = time.perf_counter() - t0
    return {
        "dataset": csv_path.name,
        "label": label,
        "sha256": sha256_file(csv_path),
        "license_spdx": "CC-BY-4.0",
        "verses_evaluated": len(verses),
        "total_words": total_words,
        "elapsed_seconds": round(elapsed, 2),
        "bracketed_protected_violations": protected_violations,
        "bracketed_violation_samples": violation_samples,
        "unbracketed_total_triggers": unbracketed_total,
        "unbracketed_triggers_per_1k_words": round(unbracketed_total / total_words * 1000.0, 3) if total_words else 0.0,
        "unbracketed_by_rule": dict(unbracketed_fps.most_common()),
        "unbracketed_samples": unbracketed_samples,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run real external benchmarks on Lisan_MCP")
    parser.add_argument("--exe", type=Path, default=ROOT / "target" / "release" / "lisan-mcp.exe")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "lisan_core.db")
    parser.add_argument("--datasets-dir", type=Path, default=ROOT / "eval" / "datasets")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "benchmark_results.json")
    parser.add_argument("--maqam-max-verses", type=int, default=0, help="0 = all 6236 verses")
    args = parser.parse_args()

    client = McpStdioClient(args.exe, args.db)
    results: dict[str, Any] = {
        "db_sha256": sha256_file(args.db),
        "exe_sha256": sha256_file(args.exe),
    }
    try:
        client.initialize()

        nahw_path = args.datasets_dir / "Nahw-Passage.json"
        if nahw_path.exists():
            print("[bench] Running Nahw-Passage.json ...", flush=True)
            results["nahw_passage"] = eval_nahw_passage(client, nahw_path)
            ov = results["nahw_passage"]["overall"]
            print(
                f"[bench] Nahw-Passage: TP={ov['tp_span_detected']} FP={ov['fp']} "
                f"FN={ov['fn']} P={ov['precision_detection']} R={ov['recall_all_errors']} F0.5={ov['f0_5_all_errors']}",
                flush=True,
            )

        uth_path = args.datasets_dir / "MAQAM_Q_All_uthmani.csv"
        if uth_path.exists():
            print("[bench] Running MAQAM Uthmani ...", flush=True)
            results["maqam_uthmani"] = eval_maqam(client, uth_path, "uthmani", args.maqam_max_verses)
            m = results["maqam_uthmani"]
            print(
                f"[bench] MAQAM Uthmani: verses={m['verses_evaluated']} "
                f"bracketed_violations={m['bracketed_protected_violations']} "
                f"unbracketed_triggers={m['unbracketed_total_triggers']} "
                f"({m['unbracketed_triggers_per_1k_words']}/1k words)",
                flush=True,
            )

        iml_path = args.datasets_dir / "MAQAM_Q_All_imlaay.csv"
        if iml_path.exists():
            print("[bench] Running MAQAM Imla'i ...", flush=True)
            results["maqam_imlaay"] = eval_maqam(client, iml_path, "imlaay", args.maqam_max_verses)
            m = results["maqam_imlaay"]
            print(
                f"[bench] MAQAM Imla'i: verses={m['verses_evaluated']} "
                f"bracketed_violations={m['bracketed_protected_violations']} "
                f"unbracketed_triggers={m['unbracketed_total_triggers']} "
                f"({m['unbracketed_triggers_per_1k_words']}/1k words)",
                flush=True,
            )
    finally:
        client.close()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[bench] Saved -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
