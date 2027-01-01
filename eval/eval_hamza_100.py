"""Eval #4: Balanced 100-sentence unvocalized `GR.HAMZA.CASE_PRONOUN` audit.

Constructs a clean, balanced 100-sentence benchmark (34 nominative `n`, 33 accusative `a`,
33 genitive `g`) using unambiguous Arabic syntactic frames with attached-pronoun hamza nouns
(`أبناؤنا/أبناءنا/أبنائنا`, `علماؤنا/علماءنا/علمائنا`, `أصدقاؤك/أصدقاءك/أصدقائك`,
`رؤساؤكم/رؤساءكم/رؤسائكم`, `شراؤها/شراءها/شرائها`, `بناؤه/بناءه/بنائه`, `لقاؤهم/لقاءهم/لقائهم`),
including **BOTH correct spellings (must NOT flag!) AND corrupted spellings (must catch!)**,
and compares:
1. `Brain A v2` solo (via `lisan-mcp.exe` `GR.HAMZA.CASE_PRONOUN`)
2. `Brain B v2 Medium` solo (CPU INT8 ONNX)
3. **Dual-Brain `A + B Medium` consensus**
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT_JSON = ROOT / "eval" / "hamza_100_results.json"
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"

sys.path.insert(0, str(ROOT / "eval"))
sys.path.insert(0, str(ROOT / "pipeline"))
from eval_runner import McpStdioClient  # noqa: E402
from brain_b_runner import BrainBOnnx  # noqa: E402

FORMS = [
    ("أبناؤنا", "أبناءنا", "أبنائنا"),
    ("علماؤنا", "علماءنا", "علمائنا"),
    ("أصدقاؤك", "أصدقاءك", "أصدقائك"),
    ("رؤساؤكم", "رؤساءكم", "رؤسائكم"),
    ("شراؤها", "شراءها", "شرائها"),
    ("بناؤه", "بناءه", "بنائه"),
    ("لقاؤهم", "لقاءهم", "لقائهم"),
    ("وزراؤه", "وزراءه", "وزرائه"),
    ("أداؤكم", "أداءكم", "أدائكم"),
    ("أطباؤنا", "أطباءنا", "أطبائنا"),
]

# Unambiguous syntactic frames: (template, gold_case)
FRAMES = [
    # Nominative (34 total via cycling)
    ("عاد {w} إلى المدينة مبكرًا.", "n"),
    ("نجح {w} في تحقيق الهدف المنشود.", "n"),
    ("حضر {w} الاجتماع السنوي للجمعية.", "n"),
    ("يشهد {w} على أهمية التعاون المشترك.", "n"),
    # Accusative (33)
    ("شكرت الإدارة {w} على جهودهم الكبيرة.", "a"),
    ("رأى المدير {w} داخل القاعة الرئيسية.", "a"),
    ("إن {w} يستحقون كل التقدير والاحترام.", "a"),
    ("أكرمت الجامعة {w} في الحفل الختامي.", "a"),
    # Genitive (33)
    ("استمعت اللجنة إلى {w} باهتمام بالغ.", "g"),
    ("كتب الصحفي تقريرًا عن {w} ومشروعاتهم.", "g"),
    ("أعجب الجمهور بدور {w} في التطوير.", "g"),
    ("تحدث الرئيس مع {w} حول الخطط القادمة.", "g"),
]


def build_100() -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    # Balance: 34 n, 33 a, 33 g — half correct (negative control), half wrong (positive error!)
    plan = [("n", 34), ("a", 33), ("g", 33)]
    idx_case = {"n": 0, "a": 1, "g": 2}
    wrong_cycle = {"n": [1, 2], "a": [0, 2], "g": [0, 1]}
    seq = 0
    for cas, count in plan:
        c_frames = [fr for fr in FRAMES if fr[1] == cas]
        for k in range(count):
            seq += 1
            tpl, _ = c_frames[k % len(c_frames)]
            triple = FORMS[(k + seq) % len(FORMS)]
            is_error = (k % 2 == 1)
            gold_word = triple[idx_case[cas]]
            if is_error:
                w_idx = wrong_cycle[cas][(k // 2) % 2]
                shown_word = triple[w_idx]
            else:
                shown_word = gold_word
            items.append({
                "id": seq,
                "case": cas,
                "is_error": is_error,
                "shown_word": shown_word,
                "gold_word": gold_word,
                "sentence": tpl.format(w=shown_word),
            })
    return items


def main() -> None:
    items = build_100()
    c = McpStdioClient(EXE, DB, extra_args=["--no-nc"])
    c.initialize()
    bb = BrainBOnnx(variant="medium", models_dir=ROOT / "data" / "models" / "brains_v2")

    stats = {
        "brain_a_solo": {"tp": 0, "fp": 0, "fn": 0, "tn": 0},
        "brain_b_solo": {"tp": 0, "fp": 0, "fn": 0, "tn": 0},
        "dual_ab_agree": {"tp": 0, "fp": 0, "fn": 0, "tn": 0},
    }
    cases_breakdown: dict[str, dict[str, int]] = {
        c_tag: {"total": 0, "a_ok": 0, "b_ok": 0, "dual_ok": 0}
        for c_tag in ("n", "a", "g")
    }
    errors_detail: list[dict[str, Any]] = []

    try:
        for it in items:
            sent = it["sentence"]
            w = it["shown_word"]
            gold_cas = it["case"]
            is_err = it["is_error"]
            cases_breakdown[gold_cas]["total"] += 1

            # 1) Brain A v2 solo (via live MCP GR.HAMZA.CASE_PRONOUN)
            st = c.call_tool("check_style", {"text": sent, "include_oov": False, "include_grammar": True})
            a_hit = next((f for f in st.get("findings", []) if f["rule_id"] == "GR.HAMZA.CASE_PRONOUN" and f["original"] == w), None)
            a_pred_err = a_hit is not None
            a_sug = a_hit.get("suggestion") if a_hit else None
            a_exact = (a_sug == it["gold_word"]) if is_err else (not a_pred_err)

            # 2) Brain B v2 Medium solo
            toks = sent.split()
            b_res = bb.predict(toks)
            bt = next((t for tk, t in zip(toks, b_res) if w in tk), {})
            b_cas = bt.get("cas", "na")
            b_pred_err = (b_cas in ("n", "a", "g")) and (b_cas != ("n" if "ؤ" in w else ("g" if "ئ" in w else "a")))
            b_exact = (b_cas == gold_cas)

            # 3) Dual-Brain agreement (flag ONLY when A flags AND B predicts the SAME target case!)
            a_target_cas = ("n" if "ؤ" in a_sug else ("g" if "ئ" in a_sug else "a")) if a_sug else None
            dual_pred_err = bool(a_pred_err and a_target_cas == b_cas)
            dual_exact = (dual_pred_err and b_cas == gold_cas) if is_err else (not dual_pred_err)

            if a_exact:
                cases_breakdown[gold_cas]["a_ok"] += 1
            if b_exact:
                cases_breakdown[gold_cas]["b_ok"] += 1
            if dual_exact:
                cases_breakdown[gold_cas]["dual_ok"] += 1

            for key, pred_err, exact_fix in [
                ("brain_a_solo", a_pred_err, a_sug == it["gold_word"]),
                ("brain_b_solo", b_pred_err, b_cas == gold_cas),
                ("dual_ab_agree", dual_pred_err, dual_pred_err and b_cas == gold_cas),
            ]:
                if is_err:
                    if pred_err and exact_fix:
                        stats[key]["tp"] += 1
                    elif pred_err and not exact_fix:
                        stats[key]["fp"] += 1
                    else:
                        stats[key]["fn"] += 1
                else:
                    if pred_err:
                        stats[key]["fp"] += 1
                    else:
                        stats[key]["tn"] += 1

            if (is_err and not dual_exact) or (not is_err and (a_pred_err or b_pred_err)):
                errors_detail.append({
                    "id": it["id"],
                    "case": gold_cas,
                    "is_error": is_err,
                    "shown": w,
                    "gold": it["gold_word"],
                    "a_sug": a_sug,
                    "b_cas": b_cas,
                    "b_conf": bt.get("cas_conf"),
                    "sent": sent,
                })
    finally:
        c.close()

    def metrics(d: dict[str, int]) -> dict[str, Any]:
        tp, fp, fn, tn = d["tp"], d["fp"], d["fn"], d["tn"]
        p = tp / (tp + fp) if (tp + fp) else 0.0
        r = tp / (tp + fn) if (tp + fn) else 0.0
        f05 = 1.25 * p * r / (0.25 * p + r) if (p + r) else 0.0
        acc = (tp + tn) / max(tp + fp + fn + tn, 1)
        return {**d, "precision": round(p, 4), "recall": round(r, 4), "f0_5": round(f05, 4), "accuracy": round(acc, 4)}

    report = {
        "total_sentences": len(items),
        "positive_errors": sum(1 for x in items if x["is_error"]),
        "negative_controls": sum(1 for x in items if not x["is_error"]),
        "brain_a_solo": metrics(stats["brain_a_solo"]),
        "brain_b_solo": metrics(stats["brain_b_solo"]),
        "dual_ab_agree": metrics(stats["dual_ab_agree"]),
        "by_case": cases_breakdown,
        "sample_disagreements": errors_detail[:15],
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
