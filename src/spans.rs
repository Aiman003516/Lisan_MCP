//! Protected Span Guard and exact Unicode scalar (`char`) / UTF-16 / line-col offset tracker.
//!
//! Guarantees ZERO modifications inside:
//! - Markdown fenced code blocks (``` ... ```)
//! - Inline code (` ... `)
//! - URLs (`http://`, `https://`, `www.`)
//! - Email addresses
//! - Quranic ornate parentheses (﴿ ... ﴾)
//! - Classical poetry hemistich lines (delimited by `***`, `•••`, or `۞`)
//! - Direct quotations (« ... » and " ... ") when `protect_quotes` is enabled

use regex::Regex;
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use std::collections::HashSet;
use std::sync::OnceLock;

use crate::normalize::{is_arabic_letter, normalize_plain, normalize_search};

pub const FNV_OFFSET: u64 = 0xcbf29ce484222325;
pub const FNV_PRIME: u64 = 0x100000001b3;

/// Canonical FNV-1a 64-bit hash (bit-for-bit parity with `pipeline/build_quran_ngrams.py`).
pub fn fnv1a_64_bytes(data: &[u8]) -> u64 {
    let mut h = FNV_OFFSET;
    for &b in data {
        h ^= b as u64;
        h = h.wrapping_mul(FNV_PRIME);
    }
    h
}

pub fn fnv1a_64_tokens(tokens: &[String]) -> u64 {
    let joined = tokens.join(" ");
    fnv1a_64_bytes(joined.as_bytes())
}

pub fn fnv1a_64_str(s: &str) -> u64 {
    fnv1a_64_bytes(s.as_bytes())
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema, PartialEq, Eq)]
pub struct TextSpan {
    pub start_char: usize,
    pub end_char: usize,
    pub start_utf16: usize,
    pub end_utf16: usize,
    pub line: usize,
    pub col: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema, PartialEq, Eq)]
pub struct ProtectedSpan {
    pub span: TextSpan,
    pub kind: String,
    pub text: String,
    pub reason: String,
}

#[derive(Debug, Clone)]
pub struct ByteRange {
    pub start: usize,
    pub end: usize,
    pub kind: &'static str,
    pub reason: &'static str,
}

/// Maps byte offsets in a UTF-8 string (including CRLF line endings) to exact
/// Unicode scalar (`char`), UTF-16 code unit, and 1-based `(line, col)` coordinates.
pub struct OffsetIndex<'a> {
    text: &'a str,
    // Parallel arrays indexed by char position (length = chars.len() + 1)
    byte_offsets: Vec<usize>,
    utf16_offsets: Vec<usize>,
    line_starts_char: Vec<usize>,
}

impl<'a> OffsetIndex<'a> {
    pub fn new(text: &'a str) -> Self {
        let mut byte_offsets = Vec::with_capacity(text.len() + 1);
        let mut utf16_offsets = Vec::with_capacity(text.len() + 1);
        let mut line_starts_char = vec![0usize];

        let mut u16_pos = 0usize;
        let bytes = text.as_bytes();

        for (char_pos, (b_idx, ch)) in text.char_indices().enumerate() {
            byte_offsets.push(b_idx);
            utf16_offsets.push(u16_pos);
            u16_pos += ch.len_utf16();

            if ch == '\n' {
                line_starts_char.push(char_pos + 1);
            } else if ch == '\r' {
                // Standalone CR counts as newline; CRLF counts on the '\n'.
                if bytes.get(b_idx + 1).copied() != Some(b'\n') {
                    line_starts_char.push(char_pos + 1);
                }
            }
        }
        byte_offsets.push(text.len());
        utf16_offsets.push(u16_pos);

        Self {
            text,
            byte_offsets,
            utf16_offsets,
            line_starts_char,
        }
    }

    pub fn char_count(&self) -> usize {
        self.byte_offsets.len().saturating_sub(1)
    }

    pub fn byte_to_char(&self, byte_idx: usize) -> usize {
        match self.byte_offsets.binary_search(&byte_idx) {
            Ok(i) => i,
            Err(i) => i.saturating_sub(1),
        }
    }

    pub fn span_from_bytes(&self, start_byte: usize, end_byte: usize) -> TextSpan {
        let start_char = self.byte_to_char(start_byte);
        let end_char = self.byte_to_char(end_byte);
        let line_idx = match self.line_starts_char.binary_search(&start_char) {
            Ok(i) => i,
            Err(i) => i.saturating_sub(1),
        };
        let col = start_char - self.line_starts_char[line_idx] + 1;
        TextSpan {
            start_char,
            end_char,
            start_utf16: self.utf16_offsets[start_char],
            end_utf16: self.utf16_offsets[end_char],
            line: line_idx + 1,
            col,
        }
    }

    pub fn slice(&self, start_byte: usize, end_byte: usize) -> &'a str {
        &self.text[start_byte..end_byte]
    }
}

pub fn find_protected_ranges(
    text: &str,
    protect_quotes: bool,
    protect_quran_and_poetry: bool,
) -> Vec<ByteRange> {
    static RE_FENCE: OnceLock<Regex> = OnceLock::new();
    static RE_INLINE_CODE: OnceLock<Regex> = OnceLock::new();
    static RE_URL: OnceLock<Regex> = OnceLock::new();
    static RE_EMAIL: OnceLock<Regex> = OnceLock::new();
    static RE_QURAN_BRACKETS: OnceLock<Regex> = OnceLock::new();
    static RE_GUILLEMETS: OnceLock<Regex> = OnceLock::new();
    static RE_DBL_QUOTES: OnceLock<Regex> = OnceLock::new();
    static RE_POETRY_LINE: OnceLock<Regex> = OnceLock::new();

    let mut raw: Vec<ByteRange> = Vec::new();

    let fence = RE_FENCE.get_or_init(|| Regex::new(r"(?s)```.*?```").unwrap());
    for m in fence.find_iter(text) {
        raw.push(ByteRange {
            start: m.start(),
            end: m.end(),
            kind: "code_fence",
            reason: "Fenced code block protected from Arabic verification.",
        });
    }

    let inline_code = RE_INLINE_CODE.get_or_init(|| Regex::new(r"`[^`\r\n]+`").unwrap());
    for m in inline_code.find_iter(text) {
        raw.push(ByteRange {
            start: m.start(),
            end: m.end(),
            kind: "inline_code",
            reason: "Inline code span protected from Arabic verification.",
        });
    }

    let url = RE_URL.get_or_init(|| Regex::new(r"https?://\S+|www\.\S+").unwrap());
    for m in url.find_iter(text) {
        raw.push(ByteRange {
            start: m.start(),
            end: m.end(),
            kind: "url",
            reason: "URL protected from punctuation and spelling edits.",
        });
    }

    let email = RE_EMAIL
        .get_or_init(|| Regex::new(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}").unwrap());
    for m in email.find_iter(text) {
        raw.push(ByteRange {
            start: m.start(),
            end: m.end(),
            kind: "email",
            reason: "Email address protected from editing.",
        });
    }

    if protect_quran_and_poetry {
        // Handle both U+FD3F..U+FD3E (RTL ornate) and U+FD3E..U+FD3F (reversed) cleanly.
        let quran = RE_QURAN_BRACKETS
            .get_or_init(|| Regex::new(r"(?s)(?:\u{FD3F}[^\u{FD3E}]*\u{FD3E}|\u{FD3E}[^\u{FD3F}]*\u{FD3F})").unwrap());
        for m in quran.find_iter(text) {
            raw.push(ByteRange {
                start: m.start(),
                end: m.end(),
                kind: "quoted_quranic_uthmani",
                reason: "Quranic verse inside ornate brackets protected from orthography changes.",
            });
        }

        let poetry = RE_POETRY_LINE
            .get_or_init(|| Regex::new(r"(?m)^[^\r\n]*(?:\*{3}|•{3}|۞)[^\r\n]*$").unwrap());
        for m in poetry.find_iter(text) {
            raw.push(ByteRange {
                start: m.start(),
                end: m.end(),
                kind: "poetry",
                reason: "Poetic hemistich line protected from modern orthography edits.",
            });
        }
    }

    if protect_quotes {
        let guil = RE_GUILLEMETS.get_or_init(|| Regex::new(r"(?s)«[^»]*»").unwrap());
        for m in guil.find_iter(text) {
            raw.push(ByteRange {
                start: m.start(),
                end: m.end(),
                kind: "direct_quote",
                reason: "Direct quotation shielded from automated alteration.",
            });
        }

        let dbl = RE_DBL_QUOTES.get_or_init(|| Regex::new("\"[^\"\\r\\n]+\"").unwrap());
        for m in dbl.find_iter(text) {
            raw.push(ByteRange {
                start: m.start(),
                end: m.end(),
                kind: "direct_quote",
                reason: "Direct quotation shielded from automated alteration.",
            });
        }

        // Arabic novel dialogue lines starting with em-dash (—) or en-dash (–).
        static RE_DIALOGUE_DASH: OnceLock<Regex> = OnceLock::new();
        let dash = RE_DIALOGUE_DASH
            .get_or_init(|| Regex::new(r"(?m)^[ \t]*[—–][ \t]+[^\r\n]+$").unwrap());
        for m in dash.find_iter(text) {
            raw.push(ByteRange {
                start: m.start(),
                end: m.end(),
                kind: "dialogue_dash",
                reason: "Dash-prefixed dialogue line shielded from automated alteration.",
            });
        }
    }

    merge_ranges(raw)
}

/// Detect unbracketed Quranic quotes via precomputed MAQAM FNV-1a 64-bit n-gram hashes.
/// Checks strict-plain 4-grams (Uthmani) and search-folded 5-grams (Uthmani & Imla'i).
pub fn find_unbracketed_quran_ranges(
    text: &str,
    quran_n4: &HashSet<u64>,
    quran_n5: &HashSet<u64>,
) -> Vec<ByteRange> {
    if quran_n4.is_empty() && quran_n5.is_empty() {
        return Vec::new();
    }
    static RE_Q_TOK: OnceLock<Regex> = OnceLock::new();
    let re_tok = RE_Q_TOK.get_or_init(|| {
        Regex::new(r"[\u{0621}-\u{065F}\u{0670}\u{0671}\u{06D6}-\u{06ED}]+").unwrap()
    });

    let mut toks: Vec<(usize, usize, String, String)> = Vec::new();
    for m in re_tok.find_iter(text) {
        let plain = normalize_plain(m.as_str());
        if plain.is_empty() || !plain.chars().any(is_arabic_letter) {
            continue;
        }
        let search = normalize_search(&plain);
        toks.push((m.start(), m.end(), plain, search));
    }

    let mut hits: Vec<ByteRange> = Vec::new();
    if !quran_n5.is_empty() && toks.len() >= 5 {
        let mut win: Vec<String> = Vec::with_capacity(5);
        for i in 0..=toks.len() - 5 {
            win.clear();
            for t in &toks[i..i + 5] {
                win.push(t.3.clone());
            }
            if quran_n5.contains(&fnv1a_64_tokens(&win)) {
                hits.push(ByteRange {
                    start: toks[i].0,
                    end: toks[i + 4].1,
                    kind: "unbracketed_quranic",
                    reason: "Matched unbracketed Quranic 5-gram from MAQAM corpus (zero-edit shield).",
                });
            }
        }
    }
    if !quran_n4.is_empty() && toks.len() >= 4 {
        let mut win: Vec<String> = Vec::with_capacity(4);
        for i in 0..=toks.len() - 4 {
            win.clear();
            for t in &toks[i..i + 4] {
                win.push(t.2.clone());
            }
            if quran_n4.contains(&fnv1a_64_tokens(&win)) {
                hits.push(ByteRange {
                    start: toks[i].0,
                    end: toks[i + 3].1,
                    kind: "unbracketed_quranic",
                    reason: "Matched unbracketed Quranic Uthmani 4-gram from MAQAM corpus (zero-edit shield).",
                });
            }
        }
    }

    merge_ranges(hits)
}

pub fn merge_ranges(mut raw: Vec<ByteRange>) -> Vec<ByteRange> {
    if raw.is_empty() {
        return raw;
    }
    // Sort by start offset, preferring longer spans when starts tie, then merge overlaps.
    raw.sort_by(|a, b| a.start.cmp(&b.start).then_with(|| b.end.cmp(&a.end)));
    let mut merged: Vec<ByteRange> = Vec::with_capacity(raw.len());
    for r in raw {
        if let Some(last) = merged.last_mut() {
            if r.start < last.end {
                if r.end > last.end && r.kind == last.kind {
                    last.end = r.end;
                }
                continue;
            }
        }
        merged.push(r);
    }
    merged
}

pub fn is_protected(ranges: &[ByteRange], start: usize, end: usize) -> bool {
    ranges
        .iter()
        .any(|r| start < r.end && end > r.start)
}

pub fn materialize_protected_spans(idx: &OffsetIndex<'_>, ranges: &[ByteRange]) -> Vec<ProtectedSpan> {
    ranges
        .iter()
        .map(|r| ProtectedSpan {
            span: idx.span_from_bytes(r.start, r.end),
            kind: r.kind.to_string(),
            text: idx.slice(r.start, r.end).to_string(),
            reason: r.reason.to_string(),
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn protects_quran_quotes_code_urls_and_poetry() {
        let sample = "اقرأ ﴿وَقُلْ رَبِّ زِدْنِي عِلْمًا﴾ و «الصلوة» و `اذا` و https://example.com\r\nصدر البيت *** عجز البيت";
        let ranges = find_protected_ranges(sample, true, true);
        let kinds: Vec<&str> = ranges.iter().map(|r| r.kind).collect();
        assert!(kinds.contains(&"quoted_quranic_uthmani"));
        assert!(kinds.contains(&"direct_quote"));
        assert!(kinds.contains(&"inline_code"));
        assert!(kinds.contains(&"url"));
        assert!(kinds.contains(&"poetry"));

        // Verify CRLF line/col accuracy on the poetry line (line 2, col 1).
        let idx = OffsetIndex::new(sample);
        let poetry = ranges.iter().find(|r| r.kind == "poetry").unwrap();
        let span = idx.span_from_bytes(poetry.start, poetry.end);
        assert_eq!(span.line, 2);
        assert_eq!(span.col, 1);
    }

    #[test]
    fn tracks_utf16_surrogates_accurately() {
        // Emoji U+1F4D6 takes 1 Rust char but 2 UTF-16 code units.
        let text = "📖 الى";
        let idx = OffsetIndex::new(text);
        let start_b = text.find("الى").unwrap();
        let end_b = start_b + "الى".len();
        let span = idx.span_from_bytes(start_b, end_b);
        assert_eq!(span.start_char, 2);
        assert_eq!(span.end_char, 5);
        assert_eq!(span.start_utf16, 3);
        assert_eq!(span.end_utf16, 6);
    }

    #[test]
    fn adversarial_bidi_kashida_stacked_diacritics_and_large_input() {
        // Hidden BiDi + zero-width marks + stacked harakat + kashida must never panic or corrupt offsets.
        let tricky = "\u{FEFF}\u{202B}ذهب\u{200E} \u{200F}إلى\u{200B} الــمــدرســه\u{200D} \u{064E}\u{064F}\u{0650}\u{0651} \u{2066}`الى`\u{2069} و https://example.com/الى";
        let ranges = find_protected_ranges(tricky, true, true);
        let idx = OffsetIndex::new(tricky);
        let code_start = tricky.find("`الى`").unwrap();
        assert!(is_protected(&ranges, code_start + 1, code_start + 1 + "الى".len()));
        assert!(!is_protected(&ranges, tricky.find("الــمــدرســه").unwrap(), tricky.find("الــمــدرســه").unwrap() + "الــمــدرســه".len()));
        assert_eq!(idx.char_count(), tricky.chars().count());

        // Huge 60KB+ paragraph with mixed quotes and code must finish quickly with zero panics.
        let chunk = "قال الكاتب: «هذا نص عربي سليم» مع `code_span` ورابط https://example.org/test.\n";
        let huge = chunk.repeat(600);
        assert!(huge.len() > 60_000);
        let big_ranges = find_protected_ranges(&huge, true, true);
        assert!(big_ranges.len() >= 1800);
    }
}
