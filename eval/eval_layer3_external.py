"""External Layer 3 morphological evaluation (honest, zero fabrication).

Evaluates the live Rust `lisan-mcp.exe` ALMOR analyzer (`analyze_word`) against:
1. `root-extraction-validation-data` (3 human-corrected gold CSVs, CC-BY-4.0)
2. `UD_Arabic-PUD` (`ar_pud-ud-test.conllu`, CC-BY-SA-4.0 — lemma & UPOS coverage/recall@any)
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from eval_runner import McpStdioClient  # noqa: E402
from pipeline.normalize import is_arabic_letter, normalize_plain, normalize_search  # noqa: E402

UPOS_TO_CAMEL: dict[str, set[str]] = {
    "NOUN": {"noun", "noun_num", "noun_quant", "noun_prop", "adj"},
    "PROPN": {"noun_prop", "noun", "adj"},
    "VERB": {"verb", "verb_nom", "verb_pseudo"},
    "AUX": {"verb", "part_verb", "verb_pseudo"},
    "ADJ": {"adj", "adj_comp", "adj_num", "noun"},
    "ADV": {"adv", "adv_rel", "noun", "prep"},
    "ADP": {"prep", "noun"},
    "PRON": {"pron", "pron_dem", "pron_rel", "pron_exclam"},
    "CCONJ": {"conj", "part_connect"},
    "SCONJ": {"conj_sub", "conj", "part_verb"},
    "PART": {"part", "part_neg", "part_fut", "part_interrog", "part_voc", "part_focus", "part_restrict", "part_det"},
    "NUM": {"noun_num", "adj_num", "noun"},
}


def compact_root(raw: str | None) -> str:
    if not raw:
        return ""
    return "".join(c for c in normalize_search(raw) if is_arabic_letter(c))


def eval_root_csvs(client: McpStdioClient, datasets_dir: Path) -> dict[str, Any]:
    files = sorted(datasets_dir.glob("*-sample.csv"))
    total = 0
    with_root_gold = 0
    top1_hit = 0
    any_hit = 0
    no_analysis = 0
    misses: list[dict[str, Any]] = []
    t0 = time.perf_counter()

    for fp in files:
        with fp.open("r", encoding="utf-8", errors="replace", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                word = (row.get("word") or "").strip()
                raw_gold = (row.get("root") or "").strip()
                if not word or not any(is_arabic_letter(c) for c in word):
                    continue
                total += 1
                # '#' means function word / single letter with no triliteral+ root
                if not raw_gold or raw_gold == "#":
                    continue
                gold_roots = {compact_root(g) for g in raw_gold.split("\\") if compact_root(g)}
                if not gold_roots:
                    continue
                with_root_gold += 1

                res = client.call_tool("analyze_word", {"word": word})
                ma = res.get("morph_analyses", [])
                pred_roots = [compact_root(a.get("root_spaced")) for a in ma if a.get("root_spaced")]
                if not ma:
                    no_analysis += 1
                if pred_roots and pred_roots[0] in gold_roots:
                    top1_hit += 1
                    any_hit += 1
                elif any(pr in gold_roots for pr in pred_roots):
                    any_hit += 1
                elif len(misses) < 20:
                    misses.append({"word": word, "gold": sorted(gold_roots), "pred": pred_roots[:4]})

    elapsed = time.perf_counter() - t0
    return {
        "files": [f.name for f in files],
        "rows_total": total,
        "rows_with_gold_root": with_root_gold,
        "no_analysis": no_analysis,
        "top1_accuracy": round(top1_hit / with_root_gold, 4) if with_root_gold else 0.0,
        "oracle_any_accuracy": round(any_hit / with_root_gold, 4) if with_root_gold else 0.0,
        "top1_hits": top1_hit,
        "oracle_any_hits": any_hit,
        "elapsed_seconds": round(elapsed, 2),
        "sample_misses": misses,
    }


def eval_ud_pud(client: McpStdioClient, conllu_path: Path, max_tokens: int = 1500) -> dict[str, Any]:
    tokens_seen = 0
    covered = 0
    pos_hit_any = 0
    lemma_hit_any = 0
    t0 = time.perf_counter()
    seen_cache: dict[str, list[dict[str, Any]]] = {}

    with conllu_path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line or line.startswith("#"):
                continue
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 5 or "-" in parts[0] or "." in parts[0]:
                continue
            form, lemma, upos = parts[1], parts[2], parts[3]
            if upos in ("PUNCT", "SYM", "X") or not any(is_arabic_letter(c) for c in form):
                continue
            # Skip single-letter clitic subtokens in UD that are merged in raw Arabic surface words
            if len(normalize_plain(form)) < 2:
                continue
            tokens_seen += 1
            if form not in seen_cache:
                res = client.call_tool("analyze_word", {"word": form})
                seen_cache[form] = res.get("morph_analyses", [])
            ma = seen_cache[form]
            if ma:
                covered += 1
                allowed_pos = UPOS_TO_CAMEL.get(upos, set())
                if any((a.get("pos") or "") in allowed_pos for a in ma):
                    pos_hit_any += 1
                gold_lem = normalize_search(lemma.split("-")[0].split("_")[0])
                if any(normalize_search((a.get("lemma") or "").split("-")[0]) == gold_lem for a in ma):
                    lemma_hit_any += 1
            if tokens_seen >= max_tokens:
                break

    elapsed = time.perf_counter() - t0
    return {
        "file": conllu_path.name,
        "tokens_evaluated": tokens_seen,
        "unique_surface_types": len(seen_cache),
        "coverage_rate": round(covered / tokens_seen, 4) if tokens_seen else 0.0,
        "pos_recall_any": round(pos_hit_any / tokens_seen, 4) if tokens_seen else 0.0,
        "lemma_recall_any": round(lemma_hit_any / tokens_seen, 4) if tokens_seen else 0.0,
        "elapsed_seconds": round(elapsed, 2),
        "note": "Evaluates out-of-context ALMOR candidate set (recall@any = correct tag/lemma appears among returned analyses); UD splits some clitics separately.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Layer 3 ALMOR on UD_Arabic-PUD and gold root CSVs")
    parser.add_argument("--exe", type=Path, default=ROOT / "target" / "release" / "lisan-mcp.exe")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "lisan_core.db")
    parser.add_argument("--datasets-dir", type=Path, default=ROOT / "eval" / "datasets")
    parser.add_argument("--out", type=Path, default=ROOT / "eval" / "layer3_external_results.json")
    args = parser.parse_args()

    client = McpStdioClient(args.exe, args.db, extra_args=["--no-nc"])
    try:
        client.initialize()
        print("[l3-bench] Evaluating root-extraction-validation-data ...", flush=True)
        roots = eval_root_csvs(client, args.datasets_dir)
        print(f"[l3-bench] Roots: top1={roots['top1_accuracy']} oracle_any={roots['oracle_any_accuracy']} ({roots['rows_with_gold_root']} rows)", flush=True)

        ud_path = args.datasets_dir / "ar_pud-ud-test.conllu"
        ud = {}
        if ud_path.exists():
            print("[l3-bench] Evaluating UD_Arabic-PUD ...", flush=True)
            ud = eval_ud_pud(client, ud_path)
            print(f"[l3-bench] UD-PUD: cov={ud['coverage_rate']} pos_any={ud['pos_recall_any']} lem_any={ud['lemma_recall_any']} ({ud['tokens_evaluated']} tokens)", flush=True)
    finally:
        client.close()

    res = {"roots_validation": roots, "ud_arabic_pud": ud}
    args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[l3-bench] Saved -> {args.out}", flush=True)


if __name__ == "__main__":
    main()
