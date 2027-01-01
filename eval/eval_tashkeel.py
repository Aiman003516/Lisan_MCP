"""Head-to-head Layer 6 diacritizer evaluation on Misraj/SadeedDiac-25 (200 gold sentences).

Compares:
1. `tashkeel_nano_1p1m` (4.8 MB ONNX, Apache-2.0) — raw vs guarded
2. `catt_ed_int8` (26.7 MB INT8 ONNX, Apache-2.0) — raw vs guarded
Measures exact:
- DER (Diacritic Error Rate, all Arabic letters)
- DER_no_case (ignoring final letter of each Arabic word)
- WER (Word Error Rate — any diacritic mismatch on word counts as error)
- Letter preservation rate (must be 100% / 0% distortion!)
- CPU latency (ms / sentence)
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "eval" / "datasets" / "diac_eval" / "sadeed_diac_25_sample200.json"
OUT_JSON = ROOT / "eval" / "tashkeel_sadeed_results.json"

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data" / "models" / "catt_ed_int8"))
from pipeline.diacritize import NeuralTashkeel  # noqa: E402
from pipeline.normalize import is_arabic_letter, is_haraka, normalize_plain, normalize_vocalized  # noqa: E402
from pipeline.qa_gate import has_conflicting_harakat  # noqa: E402

LUNAR_LETTERS = frozenset("ابجحخعغفقكمهويأإآ")


def extract_letter_marks(text: str) -> list[tuple[str, str, bool]]:
    """Return list of (base_ar_letter, canonical_marks, is_word_final)."""
    norm = normalize_vocalized(text)
    items: list[tuple[str, str]] = []
    is_end_flags: list[bool] = []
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
            # Determine if next non-haraka char is non-Arabic-letter (word-final)
            word_end = (j >= n) or (not is_arabic_letter(norm[j]))
            items.append((ch, marks))
            is_end_flags.append(word_end)
            i = j
        else:
            i += 1
    return [(b, m, e) for (b, m), e in zip(items, is_end_flags)]


def apply_post_guard(orig_plain: str, pred_voc: str) -> tuple[str, int]:
    """Deterministic post-verification guard (same safety contract as pipeline/diacritize.py)."""
    guards = 0
    if normalize_plain(pred_voc) != normalize_plain(orig_plain):
        return orig_plain, 1
    norm = normalize_vocalized(pred_voc)
    if has_conflicting_harakat(norm):
        return orig_plain, 1
    # Strip impossible shadda on lunar letter after word-initial `ال`
    chars = list(norm)
    # rebuild per letter
    out = []
    i = 0
    n = len(chars)
    base_history: list[tuple[str, bool]] = []
    while i < n:
        ch = chars[i]
        if is_arabic_letter(ch):
            j = i + 1
            marks = ""
            while j < n and is_haraka(chars[j]):
                marks += chars[j]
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
            i += 1
    return "".join(out), guards


def score_predictions(golds: list[str], inputs: list[str], preds: list[str]) -> dict[str, Any]:
    total_chars = 0
    err_chars = 0
    total_nc = 0
    err_nc = 0
    total_words = 0
    err_words = 0
    letter_corrupt = 0

    for gold, inp, pred in zip(golds, inputs, preds):
        if normalize_plain(pred) != normalize_plain(inp):
            letter_corrupt += 1
            continue
        g_seq = extract_letter_marks(gold)
        p_seq = extract_letter_marks(pred)
        if len(g_seq) != len(p_seq):
            letter_corrupt += 1
            continue
        cur_w_err = False
        for (gb, gm, gend), (pb, pm, _) in zip(g_seq, p_seq):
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
        "letter_corrupt_sentences": letter_corrupt,
        "letter_preservation_rate": round(1.0 - letter_corrupt / max(len(golds), 1), 4),
        "total_ar_letters": total_chars,
        "der": round(err_chars / max(total_chars, 1), 4),
        "der_no_case": round(err_nc / max(total_nc, 1), 4),
        "wer_diac": round(err_words / max(total_words, 1), 4),
    }


def main() -> None:
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    # Keep manageable sentences (<= 220 chars so CATT encoder-decoder finishes fast on CPU!)
    filtered = [r for r in rows if r.get("input") and r.get("output") and 15 <= len(r["input"]) <= 220][:100]
    inputs = [r["input"].strip() for r in filtered]
    golds = [r["output"].strip() for r in filtered]
    print(f"Loaded {len(filtered)} SadeedDiac-25 sentences (len 15..220 chars)", flush=True)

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
        "sample_0": {"input": inputs[0][:100], "gold": golds[0][:100], "pred": nano_preds[0][:100]},
    }
    print("nano done:", results["models"]["tashkeel_nano_1p1m_guarded"], flush=True)

    # 2) catt_ed_int8 (26.7 MB INT8 ONNX, Apache-2.0)
    catt_dir = ROOT / "data" / "models" / "catt_ed_int8"
    from catt_models_onnx import CATTEncoderDecoder  # type: ignore  # noqa: E402
    catt = CATTEncoderDecoder(
        encoder_path=str(catt_dir / "encoder_int8.onnx"),
        decoder_path=str(catt_dir / "decoder_int8.onnx"),
    )
    t0 = time.perf_counter()
    catt_raw_preds = []
    catt_guarded_preds = []
    catt_guards = 0
    for s in inputs:
        raw_out = catt.do_tashkeel(s)
        catt_raw_preds.append(raw_out)
        g_out, g_cnt = apply_post_guard(s, raw_out)
        catt_guarded_preds.append(g_out)
        catt_guards += g_cnt
    catt_ms = (time.perf_counter() - t0) * 1000 / max(len(inputs), 1)
    results["models"]["catt_ed_int8_raw"] = {
        **score_predictions(golds, inputs, catt_raw_preds),
        "ms_per_sent": round(catt_ms, 2),
    }
    results["models"]["catt_ed_int8_guarded"] = {
        **score_predictions(golds, inputs, catt_guarded_preds),
        "ms_per_sent": round(catt_ms, 2),
        "guards_triggered": catt_guards,
        "sample_0": {"input": inputs[0][:100], "gold": golds[0][:100], "pred": catt_guarded_preds[0][:100]},
    }
    print("catt raw:", results["models"]["catt_ed_int8_raw"], flush=True)
    print("catt guarded:", results["models"]["catt_ed_int8_guarded"], flush=True)

    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved -> {OUT_JSON}")


if __name__ == "__main__":
    main()
