"""Layer 6 Production Neuro-Symbolic Arabic Diacritizer (100% Offline, Dual-Mode).

Supports two Apache-2.0 CPU `onnxruntime` backends wrapped in our 3-stage safety architecture:
- `mode="fast"`     → `tashkeel_nano_1p1m` (`4.8 MB` ONNX, ~25 ms/sent, `DER=3.51%` on SadeedDiac-25)
- `mode="accurate"` → `catt_ed_int8` (`26.7 MB` INT8 ONNX, `DER=1.37%` on SadeedDiac-25)
  using `project_marks_onto_original` so **100.0% of digits, punctuation, spaces, Latin chars,
  and original Arabic base letters are preserved verbatim**.

3-Stage Safety Guarantee:
1. Pre-Constraints: protects Quranic ornate brackets `﴿...﴾`, inline/fenced code, URLs,
   and respects existing user-authored harakat (`preserve_existing=True`).
2. Local Neural Model: CPU ONNX inference only (zero cloud calls).
3. Post-Verification Guard: canonical shadda/haraka order, lunar-letter after `ال` shadda strip,
   no sukun/tanween on bare alef, blocks conflicting vowels (`qa_gate.has_conflicting_harakat`),
   fail-closed letter preservation (`normalize_plain(out) == normalize_plain(in)`), and tags
   every output strictly as `origin="neural_onnx_guarded"`, `level="L4"` (review-only advisory).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.normalize import is_arabic_letter, is_haraka, normalize_plain, normalize_vocalized  # noqa: E402
from pipeline.qa_gate import has_conflicting_harakat  # noqa: E402

DEFAULT_NANO_DIR = ROOT / "data" / "models" / "tashkeel_nano_1p1m"
DEFAULT_CATT_DIR = ROOT / "data" / "models" / "catt_ed_int8"
DEFAULT_CORE_DB = ROOT / "data" / "lisan_core.db"

# Stage-1 pre-constraint locked vocalizations for undisputed Arabic function words
# (applied ONLY when `preserve_existing` sees no author-supplied mark on that token).
LOCKED_FUNCTION_WORDS: dict[str, str] = {
    "من": "مِنْ",       # Note: skipped if followed by verb/pron_rel context — see below!
    "إلى": "إِلَى",
    "على": "عَلَى",
    "في": "فِي",
    "عن": "عَنْ",
    "مع": "مَعَ",
    "الذي": "الَّذِي",
    "التي": "الَّتِي",
    "الذين": "الَّذِينَ",
    "إن": "إِنَّ",
    "أن": "أَنَّ",
    "لكن": "لَكِنَّ",
    "حتى": "حَتَّى",
    "ثم": "ثُمَّ",
    "أو": "أَوْ",
    "لم": "لَمْ",
    "لن": "لَنْ",
    "لا": "لَا",
    "قد": "قَدْ",
    "كان": "كَانَ",
}
# `من` (`مِنْ` vs `مَنْ`), `إن`, `أن`, `لكن` can be homographs in classical Arabic;
# keep lock list strictly to truly undisputed unvocalized function words:
SAFE_LOCKED_FUNCTION_WORDS: dict[str, str] = {
    k: v for k, v in LOCKED_FUNCTION_WORDS.items()
    if k not in ("من", "إن", "أن", "لكن")
}

# Common homographs that deserve vocalization even if absent from SQLite
CURATED_AMBIGUOUS_HOMOGRAPHS: frozenset[str] = frozenset({
    "من", "علم", "عمل", "حمل", "كتب", "ذهب", "ألم", "الم", "شعر", "ملك",
    "عقد", "قبل", "بعد", "خلق", "سلم", "صلح", "وجد", "أمر", "بعض", "قدر",
    "حسن", "حرم", "صبر", "نزل", "جمع", "حكم", "قتل", "دخل", "خرج", "فهم",
    "صدق", "كبر", "صغر", "نفع", "طلب", "درس", "شغل", "فرح", "حزن", "نصر",
})

_AMBIG_CACHE: dict[str, bool] = {}


def _is_word_morph_ambiguous(plain: str, db_path: Path = DEFAULT_CORE_DB) -> bool:
    """Return True if `plain` has ≥2 distinct vocalized stems/entries in ALMOR/core DB."""
    if not plain or len(plain) < 2:
        return False
    if plain in CURATED_AMBIGUOUS_HOMOGRAPHS:
        return True
    if plain in _AMBIG_CACHE:
        return _AMBIG_CACHE[plain]
    ambig = False
    if db_path.exists():
        import sqlite3
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            rows = conn.execute(
                "SELECT COUNT(DISTINCT lemma_vocalized) FROM lexicon_entries WHERE lemma_plain = ?",
                (plain,),
            ).fetchone()
            conn.close()
            ambig = bool(rows and rows[0] >= 2)
        except Exception:
            ambig = False
    _AMBIG_CACHE[plain] = ambig
    return ambig


def apply_locked_function_words(
    orig_seg: str,
    voc_seg: str,
    preserve_existing: bool = True,
) -> tuple[str, int]:
    """Stage-1/3 guard: lock unambiguous function words unless author already vocalized them."""
    locked = 0
    orig_tokens = re.findall(r"[\u0621-\u065F\u0670\u0671]+|\s+|[^\u0621-\u065F\u0670\u0671\s]+", orig_seg)
    voc_tokens = re.findall(r"[\u0621-\u065F\u0670\u0671]+|\s+|[^\u0621-\u065F\u0670\u0671\s]+", voc_seg)
    if len(orig_tokens) != len(voc_tokens):
        return voc_seg, 0
    out: list[str] = []
    for ot, vt in zip(orig_tokens, voc_tokens):
        ot_plain = normalize_plain(ot)
        if ot_plain in SAFE_LOCKED_FUNCTION_WORDS:
            author_marked = any(is_haraka(c) for c in ot)
            if preserve_existing and author_marked:
                out.append(ot)
                continue
            target = SAFE_LOCKED_FUNCTION_WORDS[ot_plain]
            if vt != target and normalize_plain(target) == ot_plain:
                out.append(target)
                locked += 1
                continue
        out.append(vt)
    return "".join(out), locked


def select_ambiguity_only(
    orig_text: str,
    full_voc_text: str,
    preserve_existing: bool = True,
    db_path: Path = DEFAULT_CORE_DB,
) -> tuple[str, list[str]]:
    """Book-friendly selective vocalization: apply harakat ONLY to ambiguous homographs."""
    orig_parts = re.findall(r"[\u0621-\u065F\u0670\u0671]+|\s+|[^\u0621-\u065F\u0670\u0671\s]+", orig_text)
    voc_parts = re.findall(r"[\u0621-\u065F\u0670\u0671]+|\s+|[^\u0621-\u065F\u0670\u0671\s]+", full_voc_text)
    if len(orig_parts) != len(voc_parts):
        return orig_text, []
    out: list[str] = []
    ambiguous_tokens: list[str] = []
    for ot, vt in zip(orig_parts, voc_parts):
        if any(is_arabic_letter(c) for c in ot):
            author_marked = any(is_haraka(c) for c in ot)
            if preserve_existing and author_marked:
                out.append(ot)
                continue
            plain = normalize_plain(ot)
            if _is_word_morph_ambiguous(plain, db_path):
                out.append(vt)
                ambiguous_tokens.append(plain)
            else:
                out.append(ot)
        else:
            out.append(ot)
    return "".join(out), ambiguous_tokens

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


def _split_segments(text: str) -> list[tuple[bool, str]]:
    prot_ranges = _find_protected(text)
    segments: list[tuple[bool, str]] = []
    pos = 0
    for s, e in prot_ranges:
        if s > pos:
            segments.append((False, text[pos:s]))
        segments.append((True, text[s:e]))
        pos = e
    if pos < len(text):
        segments.append((False, text[pos:]))
    return segments


def _strip_diacritics_with_map(text: str) -> tuple[list[str], list[str], list[bool]]:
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


def project_marks_onto_original(
    orig: str,
    pred_voc: str,
    preserve_existing: bool = True,
) -> tuple[str, int, int]:
    """Project predicted Arabic diacritics onto the UNTOUCHED original string.

    Guarantees 100.0% preservation of digits, punctuation, parentheses, spaces,
    Latin letters, and original Arabic base letters (hamzas, ta-marbuta, alef-maqsura).
    Returns `(aligned_text, matched_letters, total_ar_letters)`.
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
        j = i + 1
        orig_marks = ""
        while j < n and is_haraka(orig[j]):
            orig_marks += orig[j]
            j += 1
        total_ar += 1
        ch_fold = _fold_alef_ya(ch)
        found = -1
        lookahead = min(p_len, p_idx + 12)
        for k in range(p_idx, lookahead):
            if pred_pairs[k][0] == ch or _fold_alef_ya(pred_pairs[k][0]) == ch_fold:
                found = k
                break
        if preserve_existing and orig_marks:
            out.append(ch + orig_marks)
            if found != -1:
                p_idx = found + 1
                matched += 1
            i = j
            continue
        if found != -1:
            out.append(ch + pred_pairs[found][1])
            p_idx = found + 1
            matched += 1
        else:
            out.append(ch + orig_marks)
        i = j

    return "".join(out), matched, total_ar


def apply_post_guard(orig_seg: str, cand_voc: str) -> tuple[str, int]:
    """Apply deterministic Arabic diacritic post-verification rules."""
    guards = 0
    if normalize_plain(cand_voc) != normalize_plain(orig_seg):
        return orig_seg, 1
    norm = normalize_vocalized(cand_voc)
    if has_conflicting_harakat(norm):
        return orig_seg, 1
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
            # Guard 1: Never attach shadda to a lunar letter right after word-initial `ال`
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
            # Guard 2: No sukun/tanween on bare alef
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
    final_seg = "".join(out)
    if normalize_plain(final_seg) != normalize_plain(orig_seg):
        return orig_seg, guards + 1
    return final_seg, guards


class NeuralTashkeel:
    """Fast local diacritizer (`tashkeel_nano_1p1m`, `4.8 MB` ONNX, `Apache-2.0`)."""

    def __init__(self, model_dir: Path = DEFAULT_NANO_DIR) -> None:
        tok_data = json.loads((model_dir / "tokenizer.json").read_text(encoding="utf-8"))
        cfg = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        self.vocab: dict[str, int] = {ch: i for i, ch in enumerate(tok_data["vocab"])}
        self.unk_id: int = int(tok_data.get("unk", 3))
        self.bos_id: int = int(tok_data.get("bos", 1))
        self.eos_id: int = int(tok_data.get("eos", 2))
        dec = cfg.get("decoding", {})
        self.window: int = int(dec.get("window", 64))
        self.stride: int = int(dec.get("stride", 32))
        import onnxruntime as ort

        self.session = ort.InferenceSession(
            str(model_dir / "model.onnx"),
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name

    def _predict_window(self, chars: list[str]) -> Any:
        import numpy as np

        ids = [self.bos_id] + [self.vocab.get(c, self.unk_id) for c in chars] + [self.eos_id]
        arr = np.array([ids], dtype=np.int64)
        logits = self.session.run(None, {self.input_name: arr})[0][0]
        return logits[1 : 1 + len(chars)]

    def diacritize(self, text: str, preserve_existing: bool = True) -> dict[str, Any]:
        import numpy as np

        t0 = time.perf_counter()
        if not text:
            return {
                "output": "",
                "origin": "neural_onnx_guarded",
                "mode": "fast",
                "model": "tashkeel-nano-1p1m-commercial (Apache-2.0)",
                "level": "L4",
                "elapsed_ms": 0.0,
                "guards_triggered": 0,
                "letters_preserved": True,
            }

        out_parts: list[str] = []
        guards_triggered = 0
        for is_prot, seg in _split_segments(text):
            if is_prot:
                out_parts.append(seg)
                continue
            bases, orig_marks, is_ar = _strip_diacritics_with_map(seg)
            n = len(bases)
            if n == 0:
                out_parts.append(seg)
                continue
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
            seg_out: list[str] = []
            for i, ch in enumerate(bases):
                if not is_ar[i]:
                    seg_out.append(ch + orig_marks[i])
                    continue
                if preserve_existing and orig_marks[i]:
                    seg_out.append(ch + orig_marks[i])
                    continue
                seg_out.append(ch + CLASS_MARKS[pred_cls[i]])
            guarded, gc = apply_post_guard(seg, "".join(seg_out))
            locked_seg, lc = apply_locked_function_words(seg, guarded, preserve_existing=preserve_existing)
            guards_triggered += gc + lc
            out_parts.append(locked_seg)

        final_text = "".join(out_parts)
        letters_ok = normalize_plain(final_text) == normalize_plain(text)
        if not letters_ok:
            final_text = text
            guards_triggered += 1
        return {
            "output": final_text,
            "origin": "neural_onnx_guarded",
            "mode": "fast",
            "model": "tashkeel-nano-1p1m-commercial (Apache-2.0)",
            "level": "L4",
            "letters_preserved": letters_ok,
            "guards_triggered": guards_triggered,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }


class CattTashkeel:
    """High-accuracy local diacritizer (`catt_ed_int8`, `26.7 MB`, `Apache-2.0`).

    Uses `project_marks_onto_original` + length-sorted batching + 3-stage guards.
    """

    def __init__(self, model_dir: Path = DEFAULT_CATT_DIR, max_chunk_chars: int = 220) -> None:
        self.model_dir = model_dir
        self.max_chunk_chars = max_chunk_chars
        if str(model_dir) not in sys.path:
            sys.path.insert(0, str(model_dir))
        from catt_models_onnx import CATTEncoderDecoder  # type: ignore

        self.model = CATTEncoderDecoder(
            encoder_path=str(model_dir / "encoder_int8.onnx"),
            decoder_path=str(model_dir / "decoder_int8.onnx"),
        )

    def _chunk_segment(self, seg: str) -> list[str]:
        if len(seg) <= self.max_chunk_chars:
            return [seg]
        chunks: list[str] = []
        cur = ""
        for part in re.split(r"([\n.؟!؛،]+)", seg):
            if not part:
                continue
            if len(cur) + len(part) <= self.max_chunk_chars:
                cur += part
            else:
                if cur:
                    chunks.append(cur)
                if len(part) <= self.max_chunk_chars:
                    cur = part
                else:
                    # Hard wrap by whitespace if single clause exceeds limit
                    words = re.split(r"(\s+)", part)
                    sub = ""
                    for w in words:
                        if len(sub) + len(w) <= self.max_chunk_chars:
                            sub += w
                        else:
                            if sub:
                                chunks.append(sub)
                            sub = w
                    cur = sub
        if cur:
            chunks.append(cur)
        return chunks

    def diacritize_batch(
        self,
        texts: list[str],
        batch_size: int = 16,
        preserve_existing: bool = True,
    ) -> list[dict[str, Any]]:
        t0 = time.perf_counter()
        if not texts:
            return []
        all_chunks: list[str] = []
        # Map each text -> list of (is_prot, literal_or_chunk_idx)
        plans: list[list[tuple[bool, Any]]] = []
        for text in texts:
            plan: list[tuple[bool, Any]] = []
            for is_prot, seg in _split_segments(text):
                if is_prot or not any(is_arabic_letter(c) for c in seg):
                    plan.append((True, seg))
                else:
                    for ch_str in self._chunk_segment(seg):
                        plan.append((False, len(all_chunks)))
                        all_chunks.append(ch_str)
            plans.append(plan)

        raw_preds = [""] * len(all_chunks)
        if all_chunks:
            order = sorted(range(len(all_chunks)), key=lambda i: len(all_chunks[i]))
            sorted_chunks = [all_chunks[i] for i in order]
            sorted_outs: list[str] = []
            for lo in range(0, len(sorted_chunks), batch_size):
                hi = min(len(sorted_chunks), lo + batch_size)
                sorted_outs.extend(
                    self.model.do_tashkeel_batch(
                        sorted_chunks[lo:hi],
                        batch_size=hi - lo,
                        verbose=False,
                    )
                )
            for pos, orig_idx in enumerate(order):
                raw_preds[orig_idx] = sorted_outs[pos]

        total_ms = (time.perf_counter() - t0) * 1000.0
        per_ms = total_ms / max(len(texts), 1)
        results: list[dict[str, Any]] = []
        for orig_text, plan in zip(texts, plans):
            out_parts: list[str] = []
            guards = 0
            matched_tot = 0
            ar_tot = 0
            for is_prot, item in plan:
                if is_prot:
                    out_parts.append(item)
                else:
                    seg_orig = all_chunks[item]
                    proj, m, tot = project_marks_onto_original(
                        seg_orig,
                        raw_preds[item],
                        preserve_existing=preserve_existing,
                    )
                    matched_tot += m
                    ar_tot += tot
                    guarded, gc = apply_post_guard(seg_orig, proj)
                    locked_seg, lc = apply_locked_function_words(seg_orig, guarded, preserve_existing=preserve_existing)
                    guards += gc + lc
                    out_parts.append(locked_seg)
            final_text = "".join(out_parts)
            letters_ok = normalize_plain(final_text) == normalize_plain(orig_text)
            if not letters_ok:
                final_text = orig_text
                guards += 1
            results.append(
                {
                    "output": final_text,
                    "origin": "neural_onnx_guarded",
                    "mode": "accurate",
                    "model": "catt_ed_int8 + project_marks_onto_original (Apache-2.0)",
                    "level": "L4",
                    "letters_preserved": letters_ok,
                    "alignment_letter_match_rate": round(matched_tot / max(ar_tot, 1), 4) if ar_tot else 1.0,
                    "guards_triggered": guards,
                    "elapsed_ms": round(per_ms, 2),
                }
            )
        return results

    def diacritize(self, text: str, preserve_existing: bool = True) -> dict[str, Any]:
        return self.diacritize_batch([text], batch_size=1, preserve_existing=preserve_existing)[0]


def diacritize_text(
    text: str,
    mode: str = "fast",
    preserve_existing: bool = True,
) -> dict[str, Any]:
    if mode == "ambiguity_only":
        base_backend = "accurate" if (DEFAULT_CATT_DIR / "encoder_int8.onnx").exists() else "fast"
        full_res = diacritize_text(text, mode=base_backend, preserve_existing=preserve_existing)
        selective, amb_toks = select_ambiguity_only(
            text, full_res["output"], preserve_existing=preserve_existing
        )
        letters_ok = normalize_plain(selective) == normalize_plain(text)
        return {
            "output": selective if letters_ok else text,
            "origin": "neural_onnx_guarded_selective",
            "mode": "ambiguity_only",
            "model": f"selective({base_backend})",
            "level": "L4",
            "letters_preserved": letters_ok,
            "ambiguous_tokens_vocalized": amb_toks,
            "ambiguous_count": len(amb_toks),
            "guards_triggered": full_res.get("guards_triggered", 0),
            "elapsed_ms": full_res.get("elapsed_ms", 0.0),
        }
    if mode == "accurate":
        if not (DEFAULT_CATT_DIR / "encoder_int8.onnx").exists():
            raise FileNotFoundError(f"catt_ed_int8 model not found in {DEFAULT_CATT_DIR}")
        return CattTashkeel(DEFAULT_CATT_DIR).diacritize(text, preserve_existing=preserve_existing)
    if not (DEFAULT_NANO_DIR / "model.onnx").exists():
        raise FileNotFoundError(f"tashkeel_nano_1p1m model not found in {DEFAULT_NANO_DIR}")
    return NeuralTashkeel(DEFAULT_NANO_DIR).diacritize(text, preserve_existing=preserve_existing)


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline guarded Arabic diacritizer (Layer 6)")
    parser.add_argument("--text", type=str, default=None)
    parser.add_argument("--mode", choices=["fast", "accurate", "ambiguity_only"], default="fast")
    parser.add_argument("--no-preserve-existing", action="store_true")
    parser.add_argument("--stdin-json", action="store_true")
    args = parser.parse_args()

    if args.stdin_json:
        payload = json.loads(sys.stdin.read() or "{}")
        text = str(payload.get("text", ""))
        mode = str(payload.get("mode", "fast"))
        if mode not in ("fast", "accurate", "ambiguity_only"):
            mode = "fast"
        preserve = bool(payload.get("preserve_existing", True))
        # Ensure pure JSON on stdout (redirect any model load prints to stderr).
        import contextlib
        with contextlib.redirect_stdout(sys.stderr):
            res = diacritize_text(text, mode=mode, preserve_existing=preserve)
        print(json.dumps(res, ensure_ascii=False))
        return

    if args.text is None:
        parser.error("--text or --stdin-json is required")
    res = diacritize_text(args.text, mode=args.mode, preserve_existing=not args.no_preserve_existing)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
