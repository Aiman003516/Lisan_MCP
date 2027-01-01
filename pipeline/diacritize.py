"""Layer 6 Prototype: Standalone Neuro-Symbolic Arabic Diacritizer (100% Offline).

Uses `tashkeel_nano_1p1m` (`4.8 MB` ONNX, `Apache-2.0`) via CPU `onnxruntime`
wrapped in our 3-stage safety architecture:
1. Pre-Constraints: protects Quranic ornate brackets `﴿...﴾`, inline/fenced code,
   URLs, and respects existing user-authored harakat (never silently overwrites them).
2. Neural Character Tagger: centered sliding window (`window=64, stride=32`) over
   the exact 171-token vocabulary and 15 diacritic classes (`0%` letter distortion!).
3. Post-Verification Guard: checks canonical shadda-before-vowel order, blocks
   conflicting vowels (`qa_gate.has_conflicting_harakat`), and tags every output
   with `origin="neural_onnx_guarded"` and `level="L4"` (review-only advisory).

Zero changes to the `lisan-mcp.exe` Rust binary size.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

from pipeline.normalize import is_arabic_letter, is_haraka, normalize_plain, normalize_vocalized
from pipeline.qa_gate import has_conflicting_harakat

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODEL_DIR = ROOT / "data" / "models" / "tashkeel_nano_1p1m"

# Exact 15-class diacritic schema from ahmadsy/tashkeel-nano-1p1m-commercial (Apache-2.0)
CLASS_MARKS: tuple[str, ...] = (
    "",                    # 0: bare
    "\u064e",              # 1: fatha
    "\u064f",              # 2: damma
    "\u0650",              # 3: kasra
    "\u0652",              # 4: sukun
    "\u064b",              # 5: fathatan
    "\u064c",              # 6: dammatan
    "\u064d",              # 7: kasratan
    "\u0651",              # 8: shadda
    "\u0651\u064e",        # 9: shadda + fatha
    "\u0651\u064f",        # 10: shadda + damma
    "\u0651\u0650",        # 11: shadda + kasra
    "\u0651\u064b",        # 12: shadda + fathatan
    "\u0651\u064c",        # 13: shadda + dammatan
    "\u0651\u064d",        # 14: shadda + kasratan
)

LUNAR_LETTERS = frozenset("ابجحخعغفقكمهويأإآ")
RE_PROTECTED = re.compile(
    r"```.*?```|`[^`\r\n]+`|https?://\S+|[\uFD3F][^\uFD3E]*[\uFD3E]|[\uFD3E][^\uFD3F]*[\uFD3F]",
    re.DOTALL,
)


def _find_protected(text: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in RE_PROTECTED.finditer(text)]


def _in_ranges(idx: int, ranges: list[tuple[int, int]]) -> bool:
    return any(s <= idx < e for s, e in ranges)


def _strip_diacritics_with_map(text: str) -> tuple[list[str], list[str], list[bool]]:
    """Split text into base chars, their original trailing marks, and Arabic-letter mask."""
    bases: list[str] = []
    orig_marks: list[str] = []
    is_ar: list[bool] = []
    for ch in text:
        if is_haraka(ch):
            if bases:
                orig_marks[-1] += ch
        else:
            bases.append(ch)
            orig_marks.append("")
            is_ar.append(is_arabic_letter(ch))
    return bases, orig_marks, is_ar


class NeuralTashkeel:
    def __init__(self, model_dir: Path = DEFAULT_MODEL_DIR) -> None:
        tok_data = json.loads((model_dir / "tokenizer.json").read_text(encoding="utf-8"))
        cfg = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        self.vocab: dict[str, int] = {ch: i for i, ch in enumerate(tok_data["vocab"])}
        self.unk_id: int = int(tok_data.get("unk", 3))
        self.bos_id: int = int(tok_data.get("bos", 1))
        self.eos_id: int = int(tok_data.get("eos", 2))
        dec = cfg.get("decoding", {})
        self.window: int = int(dec.get("window", 64))
        self.stride: int = int(dec.get("stride", 32))
        self.session = ort.InferenceSession(
            str(model_dir / "model.onnx"),
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name

    def _predict_window(self, chars: list[str]) -> np.ndarray:
        ids = [self.bos_id] + [self.vocab.get(c, self.unk_id) for c in chars] + [self.eos_id]
        arr = np.array([ids], dtype=np.int64)
        logits = self.session.run(None, {self.input_name: arr})[0][0]
        # Exclude BOS/EOS positions -> shape (len(chars), 15)
        return logits[1 : 1 + len(chars)]

    def diacritize(self, text: str, preserve_existing: bool = True) -> dict[str, Any]:
        """Diacritize Arabic text with pre-constraints and post-verification guards."""
        t0 = time.perf_counter()
        if not text:
            return {"output": "", "origin": "neural_onnx_guarded", "level": "L4", "elapsed_ms": 0.0, "guards_triggered": 0, "letters_preserved": True}

        prot_ranges = _find_protected(text)
        # Process raw text char-by-char, skipping protected spans verbatim.
        out_parts: list[str] = []
        guards_triggered = 0
        pos = 0
        segments: list[tuple[bool, str]] = []
        for s, e in prot_ranges:
            if s > pos:
                segments.append((False, text[pos:s]))
            segments.append((True, text[s:e]))
            pos = e
        if pos < len(text):
            segments.append((False, text[pos:]))

        for is_prot, seg in segments:
            if is_prot:
                out_parts.append(seg)
                continue

            bases, orig_marks, is_ar = _strip_diacritics_with_map(seg)
            n = len(bases)
            if n == 0:
                out_parts.append(seg)
                continue

            # Centered sliding-window decoding (most central window wins for each char)
            best_dist = [10**9] * n
            pred_cls = [0] * n
            if n <= self.window:
                logits = self._predict_window(bases)
                pred_cls = [int(np.argmax(logits[i])) for i in range(n)]
            else:
                starts = list(range(0, max(1, n - self.window + 1), self.stride))
                if starts[-1] != n - self.window:
                    starts.append(n - self.window)
                for st in starts:
                    end = min(n, st + self.window)
                    win_logits = self._predict_window(bases[st:end])
                    center = (st + end - 1) / 2.0
                    for j in range(end - st):
                        gi = st + j
                        dist = abs(gi - center)
                        if dist < best_dist[gi]:
                            best_dist[gi] = dist
                            pred_cls[gi] = int(np.argmax(win_logits[j]))

            # Post-verification guard + preserve author's existing harakat
            seg_out: list[str] = []
            for i, ch in enumerate(bases):
                if not is_ar[i]:
                    seg_out.append(ch + orig_marks[i])
                    continue
                if preserve_existing and orig_marks[i]:
                    seg_out.append(ch + orig_marks[i])
                    continue

                cls_id = pred_cls[i]
                marks = CLASS_MARKS[cls_id]

                # Guard 1: Never attach shadda to a lunar letter right after word-initial `ال`
                if "\u0651" in marks and ch in LUNAR_LETTERS and i >= 2:
                    if bases[i - 2] == "ا" and bases[i - 1] == "ل" and (i == 2 or not is_ar[i - 3]):
                        marks = marks.replace("\u0651", "")
                        guards_triggered += 1

                # Guard 2: No sukun/tanween on alef madd/wasla at word start
                if ch == "ا" and marks in ("\u0652", "\u064b", "\u064c", "\u064d"):
                    marks = ""
                    guards_triggered += 1

                seg_out.append(ch + marks)

            cand = normalize_vocalized("".join(seg_out))
            # Guard 3: Verify no conflicting vowels were emitted anywhere
            if has_conflicting_harakat(cand):
                cand = seg
                guards_triggered += 1
            out_parts.append(cand)

        final_text = "".join(out_parts)
        letters_ok = normalize_plain(final_text) == normalize_plain(text)
        if not letters_ok:
            # Fail-closed safety guarantee: NEVER corrupt original letters!
            final_text = text
            guards_triggered += 1

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "output": final_text,
            "origin": "neural_onnx_guarded",
            "model": "tashkeel-nano-1p1m-commercial (Apache-2.0)",
            "level": "L4",
            "letters_preserved": letters_ok,
            "guards_triggered": guards_triggered,
            "elapsed_ms": round(elapsed_ms, 2),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline guarded Arabic diacritizer (Layer 6 prototype)")
    parser.add_argument("--text", type=str, required=True)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args()
    dt = NeuralTashkeel(args.model_dir)
    print(json.dumps(dt.diacritize(args.text), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
