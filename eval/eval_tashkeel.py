"""Head-to-head Layer 6 diacritizer evaluation on Misraj/SadeedDiac-25 (500 gold sentences).

Includes Track 3 Alignment Fix (`project_marks_onto_original`):
- `CATTEncoderDecoder` strips digits (`464`, `(2 / 192)`), hyphens, parentheses, and punctuation.
- `project_marks_onto_original(orig, pred_voc)` aligns ONLY Arabic base letters using a greedy
  lookahead subsequence matcher and projects the model's harakat onto the UNTOUCHED original
  string — guaranteeing **100.0% preservation of digits, punctuation, spaces, and letters!**
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA_500 = ROOT / "eval" / "datasets" / "diac_eval" / "sadeed_diac_25_sample500.json"
OUT_JSON = ROOT / "eval" / "tashkeel_sadeed_500_results.json"

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data" / "models" / "catt_ed_int8"))
from pipeline.diacritize import NeuralTashkeel  # noqa: E402
from pipeline.normalize import is_arabic_letter, is_haraka, normalize_plain, normalize_vocalized  # noqa: E402
from pipeline.qa_gate import has_conflicting_harakat  # noqa: E402

LUNAR_LETTERS = frozenset("ابجحخعغفقكمهويأإآ")


def _extract_ar_pairs(text: str) -> list[tuple[str, str]]:
    norm = normalize_vocalized(text)
    pairs: list[tuple[str, str]] = []
    n = len(norm)
    i = 0
    while i < n:
        ch = norm[i]
        if is_arabic_letter(ch):
            j = i + 1
            marks = ""
            while j < n and is_haraka(norm[j]):
                marks += norm[j]
                j += 1
            pairs.append((ch, marks))
            i = j
        else:
            i += 1
    return pairs


def _fold_alef_ya(ch: str) -> str:
    if ch in ("أ", "إ", "آ", "ٱ"):
        return "ا"
    if ch == "ى":
        return "ي"
    if ch == "ة":
        return "ه"
    return ch


def project_marks_onto_original(orig: str, pred_voc: str) -> tuple[str, int, int]:
    """Project predicted Arabic diacritics onto the UNTOUCHED original string.

    Preserves 100.0% of digits, punctuation, spaces, Latin letters, and original Arabic
    base letters (hamzas, ta-marbuta, alef-maqsura).
    Returns (aligned_text, matched_letters, total_ar_letters).
    """
    pred_pairs = _extract_ar_pairs(pred_voc)
    p_idx = 0
    p_len = len(pred_pairs)
    out: list[str] = []
    matched = 0
    total_ar = 0
    n = len(orig)
    i = 0

    while i < n:
        ch = orig[i]
        if not is_arabic_letter(ch):
            out.append(ch)
            i += 1
            continue
        # Skip existing marks in `orig` (input is usually plain)
        j = i + 1
        orig_marks = ""
        while j < n and is_haraka(orig[j]):
            orig_marks += orig[j]
            j += 1
        total_ar += 1
        if orig_marks:
            out.append(ch + orig_marks)
            i = j
            continue

        # Greedy small-window match on Arabic letter sequence
        ch_fold = _fold_alef_ya(ch)
        found = -1
        lookahead = min(p_len, p_idx + 12)
        for k in range(p_idx, lookahead):
            if pred_pairs[k][0] == ch or _fold_alef_ya(pred_pairs[k][0]) == ch_fold:
                found = k
                break
        if found != -1:
            out.append(ch + pred_pairs[found][1])
            p_idx = found + 1
            matched += 1
        else:
            out.append(ch)
        i = j

    return "".join(out), matched, total_ar


def extract_letter_marks(text: str) -> list[tuple[str, str, bool]]:
    norm = normalize_vocalized(text)
    items: list[tuple[str, str, bool]] = []
    n = len(norm)
    i = 0
    while i < n:
        ch = norm[i]
        if is_arabic_letter(ch):
            j = i + 1
            marks = ""
            while j < n and is_haraka(norm[j]):
                marks += norm[j]
                j += 1
            word_end = (j >= n) or (not is_arabic_letter(norm[j]))
            items.append((ch, marks, word_end))
            i = j
        else:
            i += 1
    return items


def apply_post_guard(orig_plain: str, pred_voc: str) -> tuple[str, int]:
    guards = 0
    if normalize_plain(pred_voc) != normalize_plain(orig_plain):
        return orig_plain, 1
    norm = normalize_vocalized(pred_voc)
    if has_conflicting_harakat(norm):
        return orig_plain, 1
    out: list[str] = []
    base_history: list[tuple[str, bool]] = []
    i = 0
    n = len(norm)
    while i < n:
        ch = norm[i]
        if is_arabic_letter(ch):
            j = i + 1
            marks = ""
            while j < n and is_haraka(norm[j]):
                marks += norm[j]
                j += 1
            if (
                "\u0651" in marks
                and ch in LUNAR_LETTERS
                and len(base_history) >= 2
                and base_history[-2][0] == "ا"
                and base_history[-1][0] == "ل"
                and (len(base_history) == 2 or not base_history[-3][1])
            ):
                marks = marks.replace("\u0651", "")
                guards += 1
            if ch == "ا" and marks in ("\u0652", "\u064b", "\u064c", "\u064d"):
                marks = ""
                guards += 1
            out.append(ch + marks)
            base_history.append((ch, True))
            i = j
        else:
            out.append(ch)
            base_history.append((ch, False))
            i = i + 1
    return "".join(out), guards


def score_predictions(golds: list[str], inputs: list[str], preds: list[str]) -> dict[str, Any]:
    total_chars = err_chars = total_nc = err_nc = total_words = err_words = 0
    letter_corrupt = exact_str_preserved = 0
    for gold, inp, pred in zip(golds, inputs, preds):
        if normalize_plain(pred) != normalize_plain(inp):
            letter_corrupt += 1
            continue
        exact_str_preserved += 1
        g_seq = extract_letter_marks(gold)
        p_seq = extract_letter_marks(pred)
        if len(g_seq) != len(p_seq):
            letter_corrupt += 1
            continue
        cur_w_err = False
        for (_, gm, gend), (_, pm, _) in zip(g_seq, p_seq):
            total_chars += 1
            if gm != pm:
                err_chars += 1
                cur_w_err = True
            if not gend:
                total_nc += 1
                if gm != pm:
                    err_nc += 1
            else:
                total_words += 1
                if cur_w_err:
                    err_words += 1
                cur_w_err = False
    return {
        "samples": len(golds),
        "exact_plain_preserved": exact_str_preserved,
        "letter_corrupt_sentences": letter_corrupt,
        "letter_preservation_rate": round(1.0 - letter_corrupt / max(len(golds), 1), 4),
        "total_ar_letters": total_chars,
        "der": round(err_chars / max(total_chars, 1), 4),
        "der_no_case": round(err_nc / max(total_nc, 1), 4),
        "wer_diac": round(err_words / max(total_words, 1), 4),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=500)
    ap.add_argument("--batch-size", type=int, default=16)
    args = ap.parse_args()

    rows = json.loads(DATA_500.read_text(encoding="utf-8"))
    # Keep sentences where plain(input) == plain(output) and length 10..240 chars
    filtered = [
        r for r in rows
        if r.get("input") and r.get("output")
        and 10 <= len(r["input"].strip()) <= 240
        and normalize_plain(r["input"].strip()) == normalize_plain(r["output"].strip())
    ][: args.limit]
    inputs = [r["input"].strip() for r in filtered]
    golds = [r["output"].strip() for r in filtered]
    print(f"Loaded {len(filtered)} clean SadeedDiac-25 sentences", flush=True)

    results: dict[str, Any] = {"dataset": "Misraj/SadeedDiac-25", "count": len(filtered), "models": {}}

    # 1) tashkeel_nano_1p1m (4.8 MB ONNX, Apache-2.0)
    nano = NeuralTashkeel()
    t0 = time.perf_counter()
    nano_preds = []
    nano_guards = 0
    for s in inputs:
        r = nano.diacritize(s, preserve_existing=False)
        nano_preds.append(r["output"])
        nano_guards += r.get("guards_triggered", 0)
    nano_ms = (time.perf_counter() - t0) * 1000 / max(len(inputs), 1)
    results["models"]["tashkeel_nano_1p1m_guarded"] = {
        **score_predictions(golds, inputs, nano_preds),
        "ms_per_sent": round(nano_ms, 2),
        "guards_triggered": nano_guards,
    }
    print("nano:", json.dumps(results["models"]["tashkeel_nano_1p1m_guarded"]), flush=True)

    # 2) catt_ed_int8 (26.7 MB INT8 ONNX, Apache-2.0) — batched + alignment projection + post-guard!
    catt_dir = ROOT / "data" / "models" / "catt_ed_int8"
    from catt_models_onnx import CATTEncoderDecoder  # type: ignore  # noqa: E402
    catt = CATTEncoderDecoder(
        encoder_path=str(catt_dir / "encoder_int8.onnx"),
        decoder_path=str(catt_dir / "decoder_int8.onnx"),
    )
    t0 = time.perf_counter()
    # Length-sort batches to avoid ~3x wasted O(L^2) autoregressive padding work on CPU!
    order = sorted(range(len(inputs)), key=lambda i: len(inputs[i]))
    sorted_inputs = [inputs[i] for i in order]
    catt_sorted_outs: list[str] = []
    num_batches = (len(sorted_inputs) + args.batch_size - 1) // args.batch_size
    for b_idx in range(num_batches):
        lo = b_idx * args.batch_size
        hi = min(len(sorted_inputs), lo + args.batch_size)
        chunk = sorted_inputs[lo:hi]
        bt0 = time.perf_counter()
        catt_sorted_outs.extend(catt.do_tashkeel_batch(chunk, batch_size=len(chunk), verbose=False))
        print(
            f"  catt batch {b_idx + 1}/{num_batches} ({hi}/{len(sorted_inputs)}, max_len={max(len(x) for x in chunk)}) "
            f"done in {time.perf_counter() - bt0:.1f}s",
            flush=True,
        )
    catt_raw_outs = [""] * len(inputs)
    for pos, orig_idx in enumerate(order):
        catt_raw_outs[orig_idx] = catt_sorted_outs[pos]
    catt_ms = (time.perf_counter() - t0) * 1000 / max(len(inputs), 1)

    aligned_preds = []
    guarded_preds = []
    matched_tot = ar_tot = guards_tot = 0
    for inp, raw_out in zip(inputs, catt_raw_outs):
        proj, m, tot = project_marks_onto_original(inp, raw_out)
        matched_tot += m
        ar_tot += tot
        aligned_preds.append(proj)
        g_out, gc = apply_post_guard(inp, proj)
        guarded_preds.append(g_out)
        guards_tot += gc

    results["models"]["catt_ed_int8_raw"] = {
        **score_predictions(golds, inputs, catt_raw_outs),
        "ms_per_sent": round(catt_ms, 2),
    }
    results["models"]["catt_ed_int8_projected_guarded"] = {
        **score_predictions(golds, inputs, guarded_preds),
        "ms_per_sent": round(catt_ms, 2),
        "alignment_letter_match_rate": round(matched_tot / max(ar_tot, 1), 4),
        "guards_triggered": guards_tot,
        "sample_digit_preserved": {
            "input": inputs[0][:120],
            "raw_catt": catt_raw_outs[0][:120],
            "projected": guarded_preds[0][:120],
            "gold": golds[0][:120],
        },
    }
    print("catt raw:", json.dumps(results["models"]["catt_ed_int8_raw"]), flush=True)
    print("catt projected+guarded:", json.dumps(results["models"]["catt_ed_int8_projected_guarded"], ensure_ascii=False), flush=True)

    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved -> {OUT_JSON}")


if __name__ == "__main__":
    main()
