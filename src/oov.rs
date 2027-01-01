//! Layer 2 Arabic OOV spellchecker, clitic backoff, fast single-edit/split suggester,
//! and zero-dependency `book_glossary.toml` loader.

use std::collections::HashSet;
use std::fs;
use std::path::Path;

use anyhow::{Context, Result};
use regex::Regex;

use crate::spans::fnv1a_64_str;

const PROCLITICS: &[&str] = &[
    "", "و", "ف", "ب", "ل", "ك", "س", "ال", "وال", "فال", "بال", "كال", "لل", "ولل", "فلل", "وبال",
    "فبال", "وكال", "فكال", "ول", "فل", "وب", "فب", "وك", "فك", "وس", "فس",
];

const ENCLITICS: &[&str] = &[
    "", "ا", "ه", "ها", "هم", "هن", "هما", "ك", "كم", "كن", "كما", "نا", "ي", "ني", "تم", "تما",
    "تن", "وا", "ون", "ين", "ان", "ات", "تان", "تين", "ة", "ت", "وه", "وها", "وهم", "وهن", "وهما",
    "وك", "وكم", "اته", "اتها", "اتهم", "اتهن", "اتهما", "اتك", "اتكم", "اتي", "اتنا",
];

const COMMON_SPLIT_FUNCS: &[&str] = &[
    "في", "من", "على", "إلى", "عن", "لا", "ما", "أن", "إن", "هذا", "هذه", "كل", "قد", "لم", "لن",
    "مع", "بعد", "قبل", "أو", "ثم", "هل", "حتى", "بين", "كما", "لما", "إذا", "لكن", "غير", "عند",
];

const FORBIDDEN_SPLIT_LEFT: &[&str] = &["ال", "ول", "فل", "بل", "كل", "مس", "مح", "تم", "يق", "يف"];

const INSERT_LETTERS: &[char] = &['ل', 'ا', 'ي', 'و', 'ت', 'ة', 'ن', 'م', 'ه', 'ر'];

#[inline]
pub fn contains_word(known: &HashSet<u64>, word: &str) -> bool {
    !word.is_empty() && known.contains(&fnv1a_64_str(word))
}

/// Deterministic morphological backoff check against ~400k+ attested Arabic plain forms.
/// Keeps hamzas, ta-marbuta, and alef-maqsura STRICT so real typos like `المغادرت`
/// and `السوأل` remain flagged.
pub fn is_attested(plain: &str, known: &HashSet<u64>) -> bool {
    if contains_word(known, plain) {
        return true;
    }
    for pre in PROCLITICS {
        let Some(after_pre) = plain.strip_prefix(pre) else {
            continue;
        };
        if after_pre.chars().count() < 2 {
            continue;
        }
        if contains_word(known, after_pre) {
            return true;
        }
        // Handle `لل` + stem -> `ال` + stem (e.g., `للمدرسة` -> `المدرسة`)
        if matches!(*pre, "لل" | "ولل" | "فلل") {
            let with_al = format!("ال{after_pre}");
            if contains_word(known, &with_al) {
                return true;
            }
        }
        for enc in ENCLITICS {
            if enc.is_empty() {
                continue;
            }
            let Some(stem) = after_pre.strip_suffix(enc) else {
                continue;
            };
            if stem.chars().count() < 2 {
                continue;
            }
            if contains_word(known, stem) {
                return true;
            }
            // Also try with `ال` when proclitic stripped `ال`/`لل`
            if !pre.is_empty() {
                let with_al = format!("ال{stem}");
                if contains_word(known, &with_al) {
                    return true;
                }
            }
            // `مدرستها` -> `مدرست` -> `مدرسة`
            if let Some(base) = stem.strip_suffix('ت') {
                let ta_marbuta = format!("{base}ة");
                if contains_word(known, &ta_marbuta) {
                    return true;
                }
            }
            // `إجابات` / `عاداتي` / `صفحاته` / `مناسباتها` -> stem + `ة` (or `ال` + stem + `ة`)
            if enc.starts_with("ات") {
                let ta_marbuta = format!("{stem}ة");
                if contains_word(known, &ta_marbuta) {
                    return true;
                }
                if !pre.is_empty() && contains_word(known, &format!("ال{ta_marbuta}")) {
                    return true;
                }
            }
            // `تمنوها` / `يقولوها` / `يفقدوهم` -> plural verb stem + `وا` / `ون`
            if enc.starts_with('و')
                && enc.chars().count() >= 2
                && (contains_word(known, &format!("{stem}وا"))
                    || contains_word(known, &format!("{stem}ون"))
                    || contains_word(known, &format!("{stem}ى"))
                    || contains_word(known, &format!("{stem}و")))
            {
                return true;
            }
            // `حاملًا` / `جميلًا` / `هدوءًا` / `سؤالًا` -> stripped accusative alef
            if *enc == "ا" && stem.chars().count() >= 2 {
                if contains_word(known, stem) {
                    return true;
                }
                if !pre.is_empty() && contains_word(known, &format!("ال{stem}")) {
                    return true;
                }
            }
            // `رماها` -> `رما` -> `رمى`
            if let Some(base) = stem.strip_suffix('ا') {
                let maqsura = format!("{base}ى");
                if contains_word(known, &maqsura) {
                    return true;
                }
            }
            // `خطؤه` / `أصدقائه` -> hamza seat before pronoun suffix (only exact pronoun endings)
            if matches!(
                *enc,
                "ه" | "ها" | "هم" | "هن" | "هما" | "ك" | "كم" | "كن" | "كما" | "نا" | "ي" | "ني"
            ) {
                if let Some(base) = stem.strip_suffix('ئ').or_else(|| stem.strip_suffix('ؤ')) {
                    let on_line = format!("{base}ء");
                    if contains_word(known, &on_line) {
                        return true;
                    }
                    if !pre.is_empty() && contains_word(known, &format!("ال{on_line}")) {
                        return true;
                    }
                }
                // `جهازك` vs `مسئوليه` (pl. genitive `ين` -> `ي`)
                if let Some(base) = stem.strip_suffix('ي') {
                    let pl_in = format!("{base}ين");
                    if contains_word(known, &pl_in) {
                        return true;
                    }
                }
            }
        }
    }
    false
}

fn confusable_replacements(ch: char) -> &'static [char] {
    match ch {
        'ت' => &['ة', 'ه'],
        'ة' => &['ت', 'ه'],
        'ه' => &['ة', 'ت'],
        'ا' => &['أ', 'إ', 'آ'],
        'أ' => &['ؤ', 'ا', 'إ', 'آ', 'ئ'],
        'إ' => &['ا', 'أ', 'آ', 'ئ', 'ؤ'],
        'آ' => &['ا', 'أ', 'إ'],
        'ؤ' => &['ئ', 'ء', 'و', 'أ'],
        'ئ' => &['ؤ', 'ء', 'ي', 'أ'],
        'ء' => &['ئ', 'ؤ', 'أ'],
        'ى' => &['ي', 'ا'],
        'ي' => &['ى'],
        'ض' => &['ظ'],
        'ظ' => &['ض'],
        _ => &[],
    }
}

/// Fast ranked suggestion for a single OOV Arabic word using O(1) hash probes:
/// 1) Confusable single-char substitution (`المغادرت` -> `المغادرة`, `السوأل` -> `السؤال`)
/// 2) Merged-word split (`نتحدثفي` -> `نتحدث في`)
/// 3) Adjacent transposition
/// 4) Single-char deletion (`ايوم` -> `يوم` if not matched earlier)
/// 5) Single-char insertion of a common letter (`ايوم` -> `اليوم`)
pub fn suggest_oov_fix(plain: &str, known: &HashSet<u64>) -> Option<String> {
    let chars: Vec<char> = plain.chars().collect();
    if chars.len() < 3 {
        return None;
    }

    // 1) Confusable substitution: prefer exact dictionary match FIRST (`السوأل` -> `السؤال`)
    //    before falling back to clitic-backoff match (`is_attested`).
    let mut backoff_confusable: Option<String> = None;
    for i in 0..chars.len() {
        for &rep in confusable_replacements(chars[i]) {
            let mut cand = String::with_capacity(plain.len() + 2);
            for (j, &c) in chars.iter().enumerate() {
                cand.push(if j == i { rep } else { c });
            }
            if contains_word(known, &cand) {
                return Some(cand);
            }
            if backoff_confusable.is_none() && is_attested(&cand, known) {
                backoff_confusable = Some(cand);
            }
        }
    }
    if backoff_confusable.is_some() {
        return backoff_confusable;
    }

    // 2) Merged 2-word split (strict exact word lookup to avoid bogus splits like `حام لا`)
    let mut fallback_split: Option<String> = None;
    for i in 2..chars.len().saturating_sub(1) {
        let left: String = chars[..i].iter().collect();
        let right: String = chars[i..].iter().collect();
        if left.chars().count() < 2 || right.chars().count() < 2 {
            continue;
        }
        if FORBIDDEN_SPLIT_LEFT.contains(&left.as_str()) {
            continue;
        }
        // Prevent bogus splits inside definite words (`المجرود` -> `الم جرود`, `الأبصال` -> `الأب صال`, `الفايبر` -> `الف ايبر`).
        if left.starts_with("ال") && left.chars().count() <= 4 {
            continue;
        }
        let left_ok = contains_word(known, &left);
        let right_ok = contains_word(known, &right);
        if left_ok && right_ok {
            let combined = format!("{left} {right}");
            if COMMON_SPLIT_FUNCS.contains(&right.as_str())
                || (COMMON_SPLIT_FUNCS.contains(&left.as_str()) && right.chars().count() >= 3)
            {
                return Some(combined);
            }
            if fallback_split.is_none() && left.chars().count() >= 3 && right.chars().count() >= 3
            {
                fallback_split = Some(combined);
            }
        }
    }
    if fallback_split.is_some() {
        return fallback_split;
    }

    // 3) Adjacent transposition
    for i in 0..chars.len() - 1 {
        if chars[i] == chars[i + 1] {
            continue;
        }
        let mut swapped = chars.clone();
        swapped.swap(i, i + 1);
        let cand: String = swapped.into_iter().collect();
        if is_attested(&cand, known) {
            return Some(cand);
        }
    }

    // 4) Single-char insertion of a common letter (e.g. `ايوم` -> `اليوم`)
    for i in 0..=chars.len() {
        for &ins in INSERT_LETTERS {
            let mut cand = String::with_capacity(plain.len() + 2);
            for &c in &chars[..i] {
                cand.push(c);
            }
            cand.push(ins);
            for &c in &chars[i..] {
                cand.push(c);
            }
            if contains_word(known, &cand) {
                return Some(cand);
            }
        }
    }

    // 5) Single-char deletion (require len >= 4)
    if chars.len() >= 4 {
        for i in 0..chars.len() {
            let mut cand = String::with_capacity(plain.len());
            for (j, &c) in chars.iter().enumerate() {
                if j != i {
                    cand.push(c);
                }
            }
            if contains_word(known, &cand) {
                return Some(cand);
            }
        }
    }

    None
}

/// Zero-dependency loader for `book_glossary.toml` (extracts all quoted strings in
/// `proper_names`, `terms`, and `dialect_allowed` arrays, ignoring `#` comments).
pub fn load_glossary_toml(path: &Path) -> Result<Vec<String>> {
    let raw = fs::read_to_string(path)
        .with_context(|| format!("Failed to read glossary TOML at {}", path.display()))?;
    let stripped: String = raw
        .lines()
        .map(|l| {
            let mut in_q = false;
            let mut out = String::new();
            for ch in l.chars() {
                if ch == '"' {
                    in_q = !in_q;
                }
                if ch == '#' && !in_q {
                    break;
                }
                out.push(ch);
            }
            out
        })
        .collect::<Vec<_>>()
        .join("\n");

    let re = Regex::new("\"([^\"\\r\\n]+)\"").unwrap();
    let mut words = Vec::new();
    for caps in re.captures_iter(&stripped) {
        let w = caps[1].trim();
        if !w.is_empty() {
            words.push(w.to_string());
        }
    }
    Ok(words)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn avoids_bogus_al_prefix_splits_while_keeping_real_splits() {
        let mut known = HashSet::new();
        for w in ["الم", "جرود", "الف", "ايبر", "الأب", "صال", "ما", "سبق", "نتحدث", "في"] {
            known.insert(fnv1a_64_str(w));
        }
        assert_eq!(suggest_oov_fix("المجرود", &known), None);
        assert_eq!(suggest_oov_fix("الفايبر", &known), None);
        assert_eq!(suggest_oov_fix("الأبصال", &known), None);
        assert_eq!(suggest_oov_fix("ماسبق", &known).as_deref(), Some("ما سبق"));
        assert_eq!(suggest_oov_fix("نتحدثفي", &known).as_deref(), Some("نتحدث في"));
    }
}
