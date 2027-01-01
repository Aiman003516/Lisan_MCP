"""Layer 6 Word-Ending (I'rab) & Selective Ambiguity Benchmark on `MAQAM Imla'i`.

Measures exact case/mood final-letter diacritic accuracy (`i'rab` ending accuracy)
and overall DER/letter preservation of `tashkeel_nano_1p1m` (`fast`) vs
`catt_ed_int8 + project_marks_onto_original` (`accurate`) vs `ambiguity_only`
on a deterministic 120-verse sample from `Q_All_imlaay.csv` (`CC-BY-4.0`).
"""

from __future__ import annotations

import csv
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAQAM_IMLAAY = ROOT / "data" / "packs" / "wave1_raw" / "maqam_full" / "data" / "tanzil_words.csv"
OUT_JSON = ROOT / "eval" / "tashkeel_iirab_results.json"

sys.path.insert(0, str(ROOT))
from pipeline.diacritize import CattTashkeel, NeuralTashkeel, select_ambiguity_only  # noqa: E402
from pipeline.normalize import is_arabic_letter, is_haraka, normalize_plain, normalize_vocalized  # noqa: E402


def _word_letter_marks(word: str) -> list[tuple[str, str]]:
    w = normalize_vocalized(word)
    pairs = []
    i = 0
    while i < len(w):
        if is_arabic_letter(w[i]):
            j = i + 1
            m = ""
            while j < len(w) and is_haraka(w[j]):
                m += w[j]
                j += 1
            pairs.append((w[i], m))
            i = j
        else:
            i += 1
    return pairs


def _score_pairs(gold_verses: list[str], pred_verses: list[str]) -> dict[str, float]:
    total_chars = 0
    err_chars = 0
    total_words = 0
    end_ok = 0
    preserved = 0
    for g, p in zip(gold_verses, pred_verses):
        if normalize_plain(g) == normalize_plain(p):
            preserved += 1
        g_ws = g.split()
        p_ws = p.split()
        if len(g_ws) != len(p_ws):
            continue
        for gw, pw in zip(g_ws, p_ws):
            gp = _word_letter_marks(gw)
            pp = _word_letter_marks(pw)
            if len(gp) != len(pp) or not gp:
                continue
            total_words += 1
            if gp[-1][1] == pp[-1][1]:
                end_ok += 1
            for (_, gm), (_, pm) in zip(gp, pp):
                total_chars += 1
                if gm != pm:
                    err_chars += 1
    return {
        "letter_preserved_pct": round(preserved * 100.0 / max(len(gold_verses), 1), 2),
        "der_pct": round(err_chars * 100.0 / max(total_chars, 1), 2),
        "iirab_ending_acc_pct": round(end_ok * 100.0 / max(total_words, 1), 2),
        "words_scored": total_words,
    }


def main() -> None:
    if not MAQAM_IMLAAY.exists():
        print("[tashkeel_iirab] SKIP: MAQAM Imla'i not found.")
        return

    by_sv: dict[tuple[int, int], list[str]] = defaultdict(list)
    with MAQAM_IMLAAY.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            s = int(row["surah_index"])
            v = int(row["verse_index"])
            w = (row.get("tanzil_diac_imlaay") or "").strip().replace("\u0640", "").replace("\u0670", "")
            if w:
                by_sv[(s, v)].append(w)

    all_verses = [" ".join(words) for _, words in sorted(by_sv.items()) if 4 <= len(words) <= 22]
    # Deterministic evenly spaced 120-verse sample
    step = max(1, len(all_verses) // 120)
    gold = all_verses[::step][:120]
    bare = [normalize_plain(v) for v in gold]

    t0 = time.perf_counter()
    nano = NeuralTashkeel()
    nano_preds = [nano.diacritize(b, preserve_existing=False)["output"] for b in bare]
    nano_ms = round((time.perf_counter() - t0) * 1000.0 / len(bare), 2)

    t1 = time.perf_counter()
    catt = CattTashkeel()
    catt_preds = [r["output"] for r in catt.diacritize_batch(bare, batch_size=16, preserve_existing=False)]
    catt_ms = round((time.perf_counter() - t1) * 1000.0 / len(bare), 2)

    sel_cov_words = 0
    tot_bare_words = 0
    sel_preserved = 0
    for b, cp in zip(bare, catt_preds):
        sel, amb = select_ambiguity_only(b, cp, preserve_existing=True)
        if normalize_plain(sel) == normalize_plain(b):
            sel_preserved += 1
        sel_cov_words += len(amb)
        tot_bare_words += len(b.split())

    report = {
        "corpus": "MAQAM tanzil_words.csv tanzil_diac_imlaay (CC-BY-4.0, 120-verse deterministic sample)",
        "verses": len(gold),
        "fast_nano": {**_score_pairs(gold, nano_preds), "ms_per_verse": nano_ms},
        "accurate_catt_projected": {**_score_pairs(gold, catt_preds), "ms_per_verse": catt_ms},
        "ambiguity_only_selective": {
            "letter_preserved_pct": round(sel_preserved * 100.0 / len(bare), 2),
            "words_vocalized_pct": round(sel_cov_words * 100.0 / max(tot_bare_words, 1), 2),
            "ambiguous_words_marked": sel_cov_words,
            "total_words": tot_bare_words,
        },
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
