"""Canonical Arabic normalizer (byte-for-byte parity with src/normalize.rs).

Tiers:
- vocalized: NFC + canonical shadda-before-vowel ordering + dedup repeated identical
             marks + strip zero-width/bidi controls. Preserves harakat, tatweel, and glyphs.
- plain:     NFKC (folds Presentation Forms) + Persian/Urdu homoglyph folding +
             strip harakat/tatweel/invisible controls. Preserves alef/hamza, ta-marbuta,
             alef-maqsura.
- search:    plain + fold أ/إ/آ/ٱ -> ا, ة -> ه, ى -> ي, ؤ/ئ -> ء.
"""

from __future__ import annotations

import unicodedata

SHADDA = "\u0651"
TATWEEL = "\u0640"

INVISIBLE_CHARS = frozenset(
    {
        "\u200b",
        "\u200c",
        "\u200d",
        "\u200e",
        "\u200f",
        "\u202a",
        "\u202b",
        "\u202c",
        "\u202d",
        "\u202e",
        "\u2066",
        "\u2067",
        "\u2068",
        "\u2069",
        "\ufeff",
    }
)

HOMOGLYPH_MAP = str.maketrans(
    {
        "\u06a9": "\u0643",  # Persian Kaf ک -> ك
        "\u06aa": "\u0643",  # Swash Kaf ڪ -> ك
        "\u06cc": "\u064a",  # Farsi Yeh ی -> ي
        "\u06d0": "\u064a",  # Pashto Yeh ې -> ي
        "\u06cd": "\u064a",  # Yeh with tail ۍ -> ي
        "\u06c1": "\u0647",  # Urdu Heh goal ہ -> ه
        "\u06be": "\u0647",  # Heh doachashmee ھ -> ه
        "\u06c3": "\u0647",  # Teh marbuta goal ۃ -> ه
    }
)

SEARCH_FOLD_MAP = str.maketrans(
    {
        "\u0623": "\u0627",  # أ -> ا
        "\u0625": "\u0627",  # إ -> ا
        "\u0622": "\u0627",  # آ -> ا
        "\u0671": "\u0627",  # ٱ -> ا
        "\u0629": "\u0647",  # ة -> ه
        "\u0649": "\u064a",  # ى -> ي
        "\u0624": "\u0621",  # ؤ -> ء
        "\u0626": "\u0621",  # ئ -> ء
    }
)


def is_haraka(ch: str) -> bool:
    cp = ord(ch)
    return (
        0x0610 <= cp <= 0x061A
        or 0x064B <= cp <= 0x065F
        or cp == 0x0670
        or 0x06D6 <= cp <= 0x06ED
    )


def is_arabic_letter(ch: str) -> bool:
    cp = ord(ch)
    return (0x0621 <= cp <= 0x063A) or (0x0641 <= cp <= 0x064A) or cp in (0x0671,)


def is_presentation_form(ch: str) -> bool:
    cp = ord(ch)
    # Exclude ornate Quranic parentheses and intentional honorific ligatures (ﷺ ﷻ ﷽ ﷲ ﷴ).
    if cp in (0xFD3E, 0xFD3F, 0xFDF2, 0xFDF4, 0xFDFA, 0xFDFB, 0xFDFD):
        return False
    return (0xFB50 <= cp <= 0xFDFF) or (0xFE70 <= cp <= 0xFEFF)


def _canonicalize_harakat_order(text: str) -> str:
    """Place SHADDA before vowel marks inside each combining run and dedupe identical marks."""
    out: list[str] = []
    marks: list[str] = []

    def flush_marks() -> None:
        if not marks:
            return
        seen: set[str] = set()
        shadda_present = False
        others: list[str] = []
        for m in marks:
            if m in seen:
                continue
            seen.add(m)
            if m == SHADDA:
                shadda_present = True
            else:
                others.append(m)
        if shadda_present:
            out.append(SHADDA)
        out.extend(others)
        marks.clear()

    for ch in text:
        if is_haraka(ch):
            marks.append(ch)
        else:
            flush_marks()
            out.append(ch)
    flush_marks()
    return "".join(out)


def _fold_presentation_forms_nfkc(text: str) -> str:
    """Apply NFKC only to Arabic Presentation Forms while preserving Quranic brackets."""
    out: list[str] = []
    for ch in text:
        if is_presentation_form(ch):
            out.append(unicodedata.normalize("NFKC", ch))
        else:
            out.append(ch)
    return "".join(out)


def normalize_vocalized(text: str) -> str:
    cleaned = "".join(ch for ch in text if ch not in INVISIBLE_CHARS)
    cleaned = _fold_presentation_forms_nfkc(cleaned)
    cleaned = unicodedata.normalize("NFC", cleaned)
    return _canonicalize_harakat_order(cleaned)


def normalize_plain(text: str) -> str:
    cleaned = "".join(ch for ch in text if ch not in INVISIBLE_CHARS and ch != TATWEEL)
    cleaned = _fold_presentation_forms_nfkc(cleaned)
    cleaned = unicodedata.normalize("NFC", cleaned)
    cleaned = cleaned.translate(HOMOGLYPH_MAP)
    return "".join(ch for ch in cleaned if not is_haraka(ch))


def normalize_search(text: str) -> str:
    return normalize_plain(text).translate(SEARCH_FOLD_MAP)
