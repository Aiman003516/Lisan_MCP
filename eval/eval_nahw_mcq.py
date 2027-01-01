"""Evaluate Lisan_MCP strictly & honestly across all 5,000 questions of QCRI Nahw-MCQ.csv (Apache-2.0).

Methodology (zero circularity, zero hallucination):
- Separates fill-in-the-blank questions (`....` / `___`) from conceptual/theory questions.
- For fill-in-the-blank questions, inserts gold answer `A_CorrectAnswer` and each distractor
  `B`, `C`, `D` into the sentence blank, runs `lisan-mcp.exe --no-nc` (`check_spelling` +
  `check_style` with `include_grammar=True`), and measures:
  * `clean_gold`: gold sentence has 0 L1/L2 errors inside/adjacent to the inserted answer
  * `false_alarm_gold`: engine wrongly flagged the gold answer itself (real bug signal!)
  * `flagged_any_distractor`: clean gold + at least 1 distractor flagged with L1/L2
  * `strict_eliminated_all3`: clean gold + all 3 distractors flagged deterministically
  * `exact_rule_hits`: count of findings per rule_id across distractors vs gold
- For conceptual questions, measures lexical/morphological grounding (`analyze_word` / `explain_rule`
  coverage on parenthesized target words) WITHOUT claiming MCQ solving.
- Groups metrics by `Lesson` across all lessons and reports the **weakest 10 topics**.
"""

from __future__ import annotations

import csv
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MCQ_PATH = ROOT / "eval" / "datasets" / "nahw_benchmark" / "Data" / "Nahw-MCQ.csv"
OUT_JSON = ROOT / "eval" / "nahw_mcq_results.json"
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"

sys.path.insert(0, str(ROOT / "eval"))
from eval_runner import McpStdioClient  # noqa: E402

BLANK_RE = re.compile(r"\.{3,}|_{2,}|…{2,}")
TASHKEEL_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")


def plain(s: str) -> str:
    return TASHKEEL_RE.sub("", s).strip()


def check_inserted(client: McpStdioClient, template: str, opt: str) -> tuple[list[dict[str, Any]], int, int]:
    """Insert `opt` at first blank and return (L1/L2 findings overlapping opt window, start, end)."""
    m = BLANK_RE.search(template)
    if not m:
        return [], 0, 0
    opt_clean = opt.strip()
    start = m.start()
    end = start + len(opt_clean)
    sent = template[: m.start()] + opt_clean + template[m.end() :]
    sp = client.call_tool(
        "check_spelling",
        {"text": sent, "include_oov": True, "include_grammar": False, "protect_quotes": False, "protect_quran_and_poetry": True},
    )
    st = client.call_tool(
        "check_style",
        {"text": sent, "include_oov": False, "include_grammar": True, "protect_quotes": False, "protect_quran_and_poetry": True},
    )
    # Keep only L1/L2 findings that overlap the inserted token window (or +/- 2 chars for punctuation/hamza)
    # Ignore pure punctuation issues in the question prompt itself (like ":")
    hits = []
    for f in sp.get("findings", []) + st.get("findings", []):
        if f["level"] not in ("L1", "L2"):
            continue
        fs, fe = f["span"]["start_char"], f["span"]["end_char"]
        if fe > start and fs < end:
            hits.append(f)
    return hits, start, end


def main() -> None:
    if not MCQ_PATH.exists():
        raise FileNotFoundError(f"Missing {MCQ_PATH}")

    with MCQ_PATH.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    client = McpStdioClient(EXE, DB, extra_args=["--no-nc"])
    client.initialize()

    t0 = time.perf_counter()
    total_rows = len(rows)
    blank_total = 0
    blank_clean_gold = 0
    blank_false_alarm_gold = 0
    blank_flagged_any = 0
    blank_strict_all3 = 0
    gold_fp_rules: Counter[str] = Counter()
    dist_tp_rules: Counter[str] = Counter()
    gold_fp_samples: list[dict[str, Any]] = []

    concept_total = 0
    concept_grounded = 0

    by_lesson: dict[str, dict[str, int]] = defaultdict(lambda: {
        "total": 0,
        "blank_total": 0,
        "blank_clean_gold": 0,
        "blank_flagged_any": 0,
        "blank_strict_all3": 0,
        "blank_false_alarm_gold": 0,
        "concept_total": 0,
        "concept_grounded": 0,
    })

    paren_re = re.compile(r"\(([\u0621-\u065F\u0670]{2,})\)")

    try:
        for row in rows:
            lesson = (row.get("Lesson") or "غير مصنف").strip()
            q = (row.get("Question") or "").strip()
            a_gold = (row.get("A_CorrectAnswer") or "").strip()
            distractors = [(row.get(k) or "").strip() for k in ("B", "C", "D")]
            ls = by_lesson[lesson]
            ls["total"] += 1

            if BLANK_RE.search(q) and a_gold:
                blank_total += 1
                ls["blank_total"] += 1

                # Strip trailing question instruction after `.` if blank is in a standalone example sentence
                # (keep full text when blank is the main prompt).
                gold_hits, _, _ = check_inserted(client, q, a_gold)
                if not gold_hits:
                    blank_clean_gold += 1
                    ls["blank_clean_gold"] += 1
                else:
                    blank_false_alarm_gold += 1
                    ls["blank_false_alarm_gold"] += 1
                    for gh in gold_hits:
                        gold_fp_rules[gh["rule_id"]] += 1
                    if len(gold_fp_samples) < 20:
                        gold_fp_samples.append({
                            "id": row.get("SerialID"),
                            "lesson": lesson,
                            "q": q[:120],
                            "gold": a_gold,
                            "flagged": [(h["rule_id"], h["original"], h.get("suggestion")) for h in gold_hits],
                        })

                dist_flagged = 0
                for d_opt in distractors:
                    if not d_opt:
                        continue
                    d_hits, _, _ = check_inserted(client, q, d_opt)
                    if d_hits:
                        dist_flagged += 1
                        for dh in d_hits:
                            dist_tp_rules[dh["rule_id"]] += 1

                if not gold_hits and dist_flagged >= 1:
                    blank_flagged_any += 1
                    ls["blank_flagged_any"] += 1
                if not gold_hits and dist_flagged == 3:
                    blank_strict_all3 += 1
                    ls["blank_strict_all3"] += 1
            else:
                concept_total += 1
                ls["concept_total"] += 1
                # Check zero-hallucination morphological grounding on first parenthesized target word (or gold word)
                m_par = paren_re.search(q)
                target = m_par.group(1) if m_par else (a_gold if len(a_gold.split()) == 1 and re.search(r"[\u0621-\u064A]", a_gold) else "")
                if target:
                    an = client.call_tool("analyze_word", {"word": target})
                    if an.get("morph_analyses") or an.get("analyses"):
                        concept_grounded += 1
                        ls["concept_grounded"] += 1
    finally:
        client.close()

    elapsed = round(time.perf_counter() - t0, 2)

    lesson_rows = []
    for name, s in by_lesson.items():
        bt = s["blank_total"]
        any_rate = round(s["blank_flagged_any"] / bt, 4) if bt else None
        clean_rate = round(s["blank_clean_gold"] / bt, 4) if bt else None
        fp_rate = round(s["blank_false_alarm_gold"] / bt, 4) if bt else None
        lesson_rows.append({
            "lesson": name,
            **s,
            "blank_clean_gold_rate": clean_rate,
            "blank_flagged_any_rate": any_rate,
            "blank_gold_fp_rate": fp_rate,
        })

    # Weakest 10 topics (among lessons with >= 10 fill-in-the-blank questions, ranked by lowest flagged_any_rate then highest gold_fp_rate)
    blank_lessons = [x for x in lesson_rows if x["blank_total"] >= 10]
    weakest_10 = sorted(
        blank_lessons,
        key=lambda x: (x["blank_flagged_any_rate"] or 0.0, -(x["blank_gold_fp_rate"] or 0.0), -x["blank_total"]),
    )[:10]

    # Also top 10 highest gold false-alarm topics (real precision signals!)
    highest_fp_10 = sorted(
        [x for x in blank_lessons if x["blank_false_alarm_gold"] > 0],
        key=lambda x: (-(x["blank_gold_fp_rate"] or 0.0), -x["blank_false_alarm_gold"]),
    )[:10]

    strongest_10 = sorted(
        blank_lessons,
        key=lambda x: (-(x["blank_flagged_any_rate"] or 0.0), x["blank_gold_fp_rate"] or 0.0),
    )[:10]

    report = {
        "dataset": "Nahw-MCQ.csv",
        "license_spdx": "Apache-2.0",
        "total_questions": total_rows,
        "unique_lessons": len(by_lesson),
        "elapsed_seconds": elapsed,
        "fill_in_blank": {
            "count": blank_total,
            "clean_gold": blank_clean_gold,
            "clean_gold_rate": round(blank_clean_gold / max(blank_total, 1), 4),
            "false_alarm_gold": blank_false_alarm_gold,
            "false_alarm_gold_rate": round(blank_false_alarm_gold / max(blank_total, 1), 4),
            "flagged_any_distractor_clean_gold": blank_flagged_any,
            "flagged_any_rate": round(blank_flagged_any / max(blank_total, 1), 4),
            "strict_eliminated_all3": blank_strict_all3,
            "strict_all3_rate": round(blank_strict_all3 / max(blank_total, 1), 4),
            "gold_fp_by_rule": gold_fp_rules.most_common(15),
            "distractor_tp_by_rule": dist_tp_rules.most_common(15),
        },
        "conceptual_questions": {
            "count": concept_total,
            "morph_lexicon_grounded": concept_grounded,
            "grounded_rate": round(concept_grounded / max(concept_total, 1), 4),
        },
        "weakest_10_blank_topics": weakest_10,
        "highest_gold_fp_10_topics": highest_fp_10,
        "strongest_10_blank_topics": strongest_10,
        "gold_fp_samples": gold_fp_samples,
        "all_lessons": sorted(lesson_rows, key=lambda x: -x["total"]),
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        k: v for k, v in report.items() if k != "all_lessons"
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
