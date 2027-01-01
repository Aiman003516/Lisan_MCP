//! Canonical Arabic normalizer — byte-for-byte parity with `pipeline/normalize.py`.
//!
//! Tiers:
//! - `vocalized`: strip invisible controls, NFKC-fold Arabic Presentation Forms
//!   (excluding Quranic ornate brackets U+FD3E/U+FD3F), NFC, canonical shadda-before-vowel
//!   order, deduplicate repeated identical marks.
//! - `plain`: additionally strip tatweel + harakat and fold Persian/Urdu homoglyphs
//!   (`ک/ڪ -> ك`, `ی/ې/ۍ -> ي`, `ہ/ھ/ۃ -> ه`). Preserves hamza, `ة`, and `ى`.
//! - `search`: `plain` + fold `أ/إ/آ/ٱ -> ا`, `ة -> ه`, `ى -> ي`, `ؤ/ئ -> ء`.

use std::collections::HashSet;
use unicode_normalization::UnicodeNormalization;

pub const SHADDA: char = '\u{0651}';
pub const TATWEEL: char = '\u{0640}';

#[inline]
pub fn is_invisible(ch: char) -> bool {
    matches!(
        ch,
        '\u{200B}'..='\u{200F}' | '\u{202A}'..='\u{202E}' | '\u{2066}'..='\u{2069}' | '\u{FEFF}'
    )
}

#[inline]
pub fn is_haraka(ch: char) -> bool {
    let cp = ch as u32;
    (0x0610..=0x061A).contains(&cp)
        || (0x064B..=0x065F).contains(&cp)
        || cp == 0x0670
        || (0x06D6..=0x06ED).contains(&cp)
}

#[inline]
pub fn is_arabic_letter(ch: char) -> bool {
    let cp = ch as u32;
    (0x0621..=0x063A).contains(&cp) || (0x0641..=0x064A).contains(&cp) || cp == 0x0671
}

#[inline]
pub fn is_arabic_char(ch: char) -> bool {
    is_arabic_letter(ch) || is_haraka(ch) || ch == TATWEEL || is_homoglyph(ch)
}

#[inline]
pub fn is_homoglyph(ch: char) -> bool {
    matches!(
        ch,
        '\u{06A9}' | '\u{06AA}' | '\u{06CC}' | '\u{06D0}' | '\u{06CD}' | '\u{06C1}' | '\u{06BE}' | '\u{06C3}'
    )
}

#[inline]
pub fn is_presentation_form(ch: char) -> bool {
    let cp = ch as u32;
    // Preserve ornate Quranic brackets and intentional honorific ligatures (ﷺ ﷻ ﷽ ﷲ ﷴ).
    if matches!(cp, 0xFD3E | 0xFD3F | 0xFDF2 | 0xFDF4 | 0xFDFA | 0xFDFB | 0xFDFD) {
        return false;
    }
    (0xFB50..=0xFDFF).contains(&cp) || (0xFE70..=0xFEFF).contains(&cp)
}

#[inline]
pub fn fold_homoglyph(ch: char) -> char {
    match ch {
        '\u{06A9}' | '\u{06AA}' => '\u{0643}', // ک/ڪ -> ك
        '\u{06CC}' | '\u{06D0}' | '\u{06CD}' => '\u{064A}', // ی/ې/ۍ -> ي
        '\u{06C1}' | '\u{06BE}' | '\u{06C3}' => '\u{0647}', // ہ/ھ/ۃ -> ه
        _ => ch,
    }
}

#[inline]
fn fold_search_char(ch: char) -> char {
    match ch {
        '\u{0623}' | '\u{0625}' | '\u{0622}' | '\u{0671}' => '\u{0627}', // أ/إ/آ/ٱ -> ا
        '\u{0629}' => '\u{0647}',                                       // ة -> ه
        '\u{0649}' => '\u{064A}',                                       // ى -> ي
        '\u{0624}' | '\u{0626}' => '\u{0621}',                          // ؤ/ئ -> ء
        _ => ch,
    }
}

fn fold_presentation_forms_nfkc(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for ch in text.chars() {
        if is_presentation_form(ch) {
            out.extend(std::iter::once(ch).nfkc());
        } else {
            out.push(ch);
        }
    }
    out
}

fn canonicalize_harakat_order(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut marks: Vec<char> = Vec::new();

    let flush = |out: &mut String, marks: &mut Vec<char>| {
        if marks.is_empty() {
            return;
        }
        let mut seen = HashSet::new();
        let mut has_shadda = false;
        let mut others = Vec::new();
        for &m in marks.iter() {
            if !seen.insert(m) {
                continue;
            }
            if m == SHADDA {
                has_shadda = true;
            } else {
                others.push(m);
            }
        }
        if has_shadda {
            out.push(SHADDA);
        }
        for o in others {
            out.push(o);
        }
        marks.clear();
    };

    for ch in text.chars() {
        if is_haraka(ch) {
            marks.push(ch);
        } else {
            flush(&mut out, &mut marks);
            out.push(ch);
        }
    }
    flush(&mut out, &mut marks);
    out
}

pub fn normalize_vocalized(text: &str) -> String {
    let stripped: String = text.chars().filter(|&c| !is_invisible(c)).collect();
    let folded = fold_presentation_forms_nfkc(&stripped);
    let nfc: String = folded.nfc().collect();
    canonicalize_harakat_order(&nfc)
}

pub fn normalize_plain(text: &str) -> String {
    let stripped: String = text
        .chars()
        .filter(|&c| !is_invisible(c) && c != TATWEEL)
        .collect();
    let folded = fold_presentation_forms_nfkc(&stripped);
    let nfc: String = folded.nfc().collect();
    nfc.chars()
        .map(fold_homoglyph)
        .filter(|&c| !is_haraka(c))
        .collect()
}

pub fn normalize_search(text: &str) -> String {
    normalize_plain(text).chars().map(fold_search_char).collect()
}

pub fn diacritic_density(text: &str) -> f64 {
    let mut base = 0usize;
    let mut marks = 0usize;
    for ch in text.chars() {
        if is_arabic_letter(ch) {
            base += 1;
        } else if is_haraka(ch) {
            marks += 1;
        }
    }
    if base == 0 {
        0.0
    } else {
        marks as f64 / base as f64
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde::Deserialize;

    #[derive(Deserialize)]
    struct GoldenCase {
        name: String,
        input: String,
        vocalized: String,
        plain: String,
        search: String,
    }

    #[test]
    fn matches_golden_norm_json_byte_for_byte() {
        let raw = include_str!("../tests/golden_norm.json");
        let cases: Vec<GoldenCase> = serde_json::from_str(raw).expect("valid golden_norm.json");
        assert!(!cases.is_empty());
        for c in cases {
            assert_eq!(
                normalize_vocalized(&c.input),
                c.vocalized,
                "vocalized mismatch in {}",
                c.name
            );
            assert_eq!(normalize_plain(&c.input), c.plain, "plain mismatch in {}", c.name);
            assert_eq!(
                normalize_search(&c.input),
                c.search,
                "search mismatch in {}",
                c.name
            );
        }
    }

    #[test]
    fn fuzz_property_2500_malformed_unicode_strings_never_panic() {
        // Deterministic LCG PRNG so CI is 100% reproducible with zero external crates.
        const ALPHABET: &[char] = &[
            'ا', 'أ', 'إ', 'آ', 'ء', 'ؤ', 'ئ', 'ة', 'ه', 'ى', 'ي', 'و', 'ب', 'ت', 'ل', 'م', 'ن',
            '\u{0640}', '\u{064B}', '\u{064C}', '\u{064D}', '\u{064E}', '\u{064F}', '\u{0650}',
            '\u{0651}', '\u{0652}', '\u{0670}', '\u{06A9}', '\u{06CC}', '\u{FB50}', '\u{FEFF}',
            '\u{200B}', '\u{200D}', '\u{200E}', '\u{200F}', '\u{202A}', '\u{202B}', '\u{202C}',
            '\u{2066}', '\u{2069}', '`', '«', '»', '﴿', '﴾', '"', ' ', '\n', '\r', '،', '؟', '!',
            'a', 'Z', '0', '/', ':', '📖', '🎉',
        ];
        let mut seed: u64 = 0x51A7_2027_CAFE_BABE;
        let mut next_u64 = || {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
            seed
        };

        for _ in 0..2500 {
            let len = (next_u64() % 120) as usize;
            let mut s = String::with_capacity(len * 3);
            for _ in 0..len {
                let idx = (next_u64() as usize) % ALPHABET.len();
                s.push(ALPHABET[idx]);
            }
            let v = normalize_vocalized(&s);
            let p = normalize_plain(&s);
            let q = normalize_search(&s);
            // Idempotency invariants
            assert_eq!(normalize_vocalized(&v), v);
            assert_eq!(normalize_plain(&p), p);
            assert_eq!(normalize_search(&q), q);
            // Plain text must never contain combining harakat
            assert!(!p.chars().any(is_haraka));
            // Protected span & offset invariants must never panic or go out of bounds
            let idx = crate::spans::OffsetIndex::new(&s);
            assert_eq!(idx.char_count(), s.chars().count());
            let ranges = crate::spans::find_protected_ranges(&s, true, true);
            for r in &ranges {
                assert!(r.start <= r.end && r.end <= s.len());
                assert!(s.is_char_boundary(r.start) && s.is_char_boundary(r.end));
                let _ = idx.span_from_bytes(r.start, r.end);
            }
        }
    }
}
