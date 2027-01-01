//! Layer 4: Standalone, toggleable, high-precision deterministic Arabic grammar engine.
//!
//! Powered directly by Layer 3's `MorphAnalyzer` (`ALMOR`) so rules never confuse
//! verbs with nouns or nominative sound plurals with singular `-ون`/`-ان` words.
//!
//! Can be toggled off anytime via `CheckOptions { include_grammar: false, .. }`
//! without affecting Layers 0–3. All findings emit at level `L2` (`warning`) with
//! explicit Arabic explanations and academic citations.

use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;

use regex::Regex;

use crate::brain_a::BrainA;
use crate::db::{LisanDb, SourceCitation};
use crate::morph::{MorphAnalysis, MorphAnalyzer};
use crate::normalize::{is_arabic_letter, normalize_plain};
use crate::rules::Finding;
use crate::spans::{is_protected, ByteRange, OffsetIndex};

const JUSSIVE_PARTICLES: &[&str] = &["لم", "لما", "لمّا", "ولم", "فلم", "ألم", "الم"];
const SUBJUNCTIVE_PARTICLES: &[&str] = &["لن", "أن", "كي", "ولن", "فلن", "وأن", "فأن", "لكي"];
const PREPOSITIONS: &[&str] = &[
    "في", "من", "إلى", "على", "عن", "وفي", "ومن", "وإلى", "وعلى", "وعن", "ففي", "فمن", "فإلى",
    "فعلى", "فعن",
];
const INNA_SISTERS: &[&str] = &[
    "إن", "أن", "لكن", "لعل", "ليت", "وإن", "وأن", "ولكن", "ولعل", "وليت", "فإن", "فأن", "فلكن",
];
const NUM_3_TO_10: &[&str] = &[
    "ثلاثة", "ثلاث", "أربعة", "أربع", "خمسة", "خمس", "ستة", "ست", "سبعة", "سبع", "ثمانية",
    "ثماني", "ثمان", "تسعة", "تسع", "عشرة", "عشر",
];
const NUM_TENS_20_TO_90: &[&str] = &[
    "عشرون", "عشرين", "ثلاثون", "ثلاثين", "أربعون", "أربعين", "خمسون", "خمسين", "ستون", "ستين",
    "سبعون", "سبعين", "ثمانون", "ثمانين", "تسعون", "تسعين",
];
const NUM_HUNDREDS_THOUSANDS: &[&str] = &[
    "مئة", "مائة", "مئتا", "مئتي", "مائتا", "مائتي", "ثلاثمئة", "أربعمئة", "خمسمئة", "ستمئة",
    "سبعمئة", "ثمانمئة", "تسعمئة", "ألف", "ألفا", "ألفي", "آلاف", "مليون", "مليار",
];
const KANA_PRED_TRIGGERS: &[&str] = &[
    "أكن", "تكن", "يكن", "نكن", "أكون", "تكون", "يكون", "نكون", "كان", "كانت", "ليس", "ليست",
    "أليس", "لست", "صار", "صارت", "أصبح", "أصبحت", "يبدو", "تبدو", "ظل", "تظل", "أظل",
];
const NO_TANWEEN_SKIP: &[&str] = &[
    "غير", "مثل", "بعض", "كل", "سوى", "نفس", "مجرد", "أكثر", "أقل", "أكبر", "أصغر", "أفضل",
    "أجمل", "أسوأ", "أقوى", "أضعف", "أول", "آخر", "أبعد", "أقرب", "أهم", "أصعب", "أسهل",
    "أطول", "أقصر", "أسرع", "أبطأ", "أوضح", "أعمق", "أصدق", "أخطر", "أغلب", "أبيض", "أسود",
    "أحمر", "أخضر", "أزرق", "أصفر", "أكرم", "أعظم", "أحسن", "أشبه", "أحق", "أولى", "أعلى",
    "أدنى", "أمام", "خلف", "فوق", "تحت", "بين", "عند", "دون", "بدون", "بعد", "قبل", "مع", "حول", "ضد",
    "نحو", "داخل", "خارج", "وسط", "طوال", "أثناء", "خلال", "منذ", "حتى", "إلا", "لكن", "هناك",
    "هنا", "ذلك", "هذا", "هذه", "تلك", "هؤلاء", "أولئك", "أنا", "أنت", "هو", "هي", "نحن",
    "أنتم", "هم", "هن", "شيء", "أحد", "واحد", "اثنين", "ثلاث", "أربع", "خمس", "ست", "سبع",
    "ثمان", "تسع", "عشر",
];

fn grammar_citation(ref_note: &str) -> SourceCitation {
    SourceCitation {
        source_id: "lisan_grammar_l4".to_string(),
        title: "قواعد Lisan_MCP النحوية الحتمية (Layer 4 + ALMOR)".to_string(),
        reference: ref_note.to_string(),
        license: "Apache-2.0".to_string(),
        trust_tier: "authored_rules".to_string(),
    }
}

/// Strip optional leading conjunction (`و`/`ف`) for checking bare verb form.
fn strip_wf_prefix(plain: &str) -> &str {
    if let Some(rest) = plain.strip_prefix('و').or_else(|| plain.strip_prefix('ف')) {
        if rest.chars().count() >= 3 {
            return rest;
        }
    }
    plain
}

/// Check if an analysis represents a present-tense imperfect verb (`asp=i`).
fn is_imperfect_verb(a: &MorphAnalysis) -> bool {
    a.pos == "verb" && a.aspect.as_deref() == Some("i")
}

/// Check if a word's analyses show a strictly nominative (`cas=n`) sound plural (`ون`)
/// or dual (`ان`) nominal ending — rejecting verbs, proper nouns, or any word with a
/// genitive/accusative/caseless reading (e.g., `إنسان`, `مكان`, `مجنون`, `سكون`, `عثمان`).
fn strict_nom_sound_pl_or_dual(plain: &str, analyses: &[MorphAnalysis]) -> Option<&'static str> {
    if analyses.is_empty() {
        return None;
    }
    let suffix = if plain.ends_with("ون") && plain.chars().count() >= 5 {
        "ون"
    } else if plain.ends_with("ان") && plain.chars().count() >= 5 {
        "ان"
    } else {
        return None;
    };

    let mut saw_nom_pl_du = false;
    for a in analyses {
        // Any verb, proper noun, function word, or non-nominative reading disqualifies.
        if !matches!(a.pos.as_str(), "noun" | "adj" | "noun_num" | "adj_num" | "noun_quant") {
            return None;
        }
        // Reject when the suffix is part of the uninflected stem (e.g. `مجنون`, `إنسان`, `قانون`, `عنوان`, `ميدان`).
        let enc_plain = a.enclitic.as_deref().map(normalize_plain).unwrap_or_default();
        if enc_plain != suffix {
            return None;
        }
        match a.case_tag.as_deref() {
            Some("n") => saw_nom_pl_du = true,
            Some("g") | Some("a") => return None,
            _ => return None,
        }
    }
    saw_nom_pl_du.then_some(suffix)
}

/// Check whether an imperfect verb analysis has a defective (weak) 3rd radical (`و` or `ي`)
/// and ends on a plain stem vowel letter (`ي`/`و`/`ى`) that drops in the jussive mood.
///
/// NOTE: After `لم` / `لمّا`, a noun is grammatically impossible in Arabic, so rare
/// secondary noun homographs (e.g., `أَقَضِّي` next to verb `أَقْضِي`) do NOT suppress
/// verb checking. Meanwhile genuine `ياء المخاطبة` (`suf = ِي`, e.g. `تكوني`) and
/// `نون الوقاية` (`...ني`, e.g. `تريني`, `ترني`) remain strictly rejected.
fn defective_jussive_fix(plain: &str, analyses: &[MorphAnalysis]) -> Option<String> {
    let last = plain.chars().last()?;
    if !matches!(last, 'ي' | 'و' | 'ى') || plain.chars().count() < 3 {
        return None;
    }
    // Never touch plural `...وا` or 1sg object pronoun `...ني`
    if plain.ends_with("وا") || plain.ends_with("ني") {
        return None;
    }
    let mut is_weak_imp = false;
    let mut saw_2fs_ya = false;
    let mut haraka = "";
    for a in analyses {
        if !is_imperfect_verb(a) {
            // Only skip if it's a real function word / preposition — `لم` never precedes a noun.
            if matches!(a.pos.as_str(), "prep" | "func") {
                return None;
            }
            continue;
        }
        // Distinguish TRUE 2fs `ياء المخاطبة` (`suf = ِي` with kasra, e.g. `تَكُونِي`)
        // from passive jussive bare endings (`suf = َيْ` with fatha+sukun, e.g. `تُنْتَهَيْ`).
        let enc_raw = a.enclitic.as_deref().unwrap_or("");
        let enc_plain = normalize_plain(enc_raw);
        if enc_plain == "ني" || enc_plain == "وني" {
            return None;
        }
        if enc_raw == "\u{0650}ي" || enc_raw == "\u{0650}\u{064a}\u{0652}" {
            saw_2fs_ya = true;
            continue;
        }
        if let Some(root) = a.root_spaced.as_deref() {
            let last_rad = root.split_whitespace().last();
            match last_rad {
                Some("ي") if last == 'ي' => {
                    is_weak_imp = true;
                    haraka = "\u{0650}"; // kasra: يقضي -> يقضِ
                }
                Some("و") if last == 'و' => {
                    is_weak_imp = true;
                    haraka = "\u{064f}"; // damma: يدعو -> يدعُ
                }
                Some("ي") | Some("و") | Some("أ") if last == 'ى' => {
                    is_weak_imp = true;
                    haraka = "\u{064e}"; // fatha: يرى/ينسى -> يرَ/ينسَ
                }
                _ => {}
            }
        }
    }
    if saw_2fs_ya && !is_weak_imp {
        return None;
    }
    if !is_weak_imp {
        return None;
    }
    let mut chars: Vec<char> = plain.chars().collect();
    chars.pop();
    let stem: String = chars.into_iter().collect();
    Some(format!("{stem}{haraka}"))
}

/// Check whether an imperfect verb belongs to الأفعال الخمسة (`ون`/`ان`) un-deleted after a
/// jussive or subjunctive particle. Requires ALMOR's actual suffix (`enclitic`) to match
/// `ون` or `ان` so radical-final `-ون` verbs like `يتعاون` (root `ع و ن`) are NEVER flagged.
fn afal_khamsa_drop_noon_fix(plain: &str, analyses: &[MorphAnalysis]) -> Option<String> {
    if analyses.is_empty() || plain.chars().count() < 5 {
        return None;
    }
    let expected_enc = if plain.ends_with("ون") {
        "ون"
    } else if plain.ends_with("ان") {
        "ان"
    } else {
        return None;
    };
    let mut has_verb_ind = false;
    for a in analyses {
        if !is_imperfect_verb(a) {
            if matches!(a.pos.as_str(), "noun" | "adj" | "noun_prop") {
                return None;
            }
            continue;
        }
        let enc_plain = a.enclitic.as_deref().map(normalize_plain).unwrap_or_default();
        if enc_plain == expected_enc && (a.mood.as_deref() == Some("i") || enc_plain == "ون" || enc_plain == "ان") {
            has_verb_ind = true;
        }
    }
    if !has_verb_ind {
        return None;
    }
    let core = strip_wf_prefix(plain);
    if !(core.starts_with('ي') || core.starts_with('ت')) {
        return None;
    }
    if let Some(base) = plain.strip_suffix("ون") {
        Some(format!("{base}وا"))
    } else {
        plain.strip_suffix("ان").map(|base| format!("{base}ا"))
    }
}

/// Check hamza-seat before attached pronouns (`رؤساؤكم`/`رؤساءكم`/`رؤسائكم`, `أبناؤنا`/`أبناءنا`/`أبنائنا`).
/// Returns `(swapped_candidate, expected_cas_label_ar)` ONLY when swapping the hamza seat
/// produces a valid `ALMOR` noun matching `expected_cas` (`"n"`->`ؤ`, `"a"`->`ء`, `"g"`->`ئ`),
/// while the original word does NOT carry `expected_cas`.
fn hamza_case_pronoun_fix(
    plain: &str,
    expected_cas: &str,
    db: &LisanDb,
    morph: &MorphAnalyzer,
) -> Option<(String, &'static str)> {
    const PRON_ENCS: &[&str] = &["هما", "كما", "كم", "كن", "هم", "هن", "ها", "نا", "ك", "ه"];
    let (target_seat, cas_ar) = match expected_cas {
        "n" => ('ؤ', "مرفوع (فتُكتب الهمزة على واو)"),
        "a" => ('ء', "منصوب (فتُكتب الهمزة على السطر)"),
        "g" => ('ئ', "مجرور (فتُكتب الهمزة على نبرة)"),
        _ => return None,
    };

    for enc in PRON_ENCS {
        let Some(stem) = plain.strip_suffix(enc) else {
            continue;
        };
        let mut chars: Vec<char> = stem.chars().collect();
        if chars.len() < 4 {
            continue;
        }
        let last_ch = *chars.last()?;
        let prev_ch = chars[chars.len() - 2];
        if prev_ch != 'ا' || !matches!(last_ch, 'ؤ' | 'ئ' | 'ء') || last_ch == target_seat {
            continue;
        }
        // Build corrected form with the expected hamza seat
        chars.pop();
        chars.push(target_seat);
        let new_stem: String = chars.into_iter().collect();
        let candidate = format!("{new_stem}{enc}");

        // Reject if original already allows the expected case in ALMOR
        let orig_an = morph.analyze(db, plain, 12);
        if orig_an
            .iter()
            .any(|a| a.pos == "noun" && a.case_tag.as_deref() == Some(expected_cas))
        {
            return None;
        }
        // Require the candidate to be a genuine ALMOR noun WITH `case_tag == expected_cas`
        let cand_an = morph.analyze(db, &candidate, 12);
        if cand_an
            .iter()
            .any(|a| a.pos == "noun" && a.case_tag.as_deref() == Some(expected_cas))
        {
            return Some((candidate, cas_ar));
        }
        return None;
    }
    None
}

/// Run all standalone Layer 4 deterministic grammar rules over `text`.
/// Never emits inside `protected` spans.
pub fn check_grammar(
    text: &str,
    idx: &OffsetIndex<'_>,
    protected: &[ByteRange],
    db: &LisanDb,
    morph: &MorphAnalyzer,
    brain_a: &BrainA,
    glossary_plain: &HashSet<String>,
) -> Vec<Finding> {
    if !morph.is_enabled() {
        return Vec::new();
    }

    static RE_TOK: OnceLock<Regex> = OnceLock::new();
    let re_tok = RE_TOK.get_or_init(|| {
        Regex::new(r"[\u{0621}-\u{065F}\u{0670}\u{0671}]+").unwrap()
    });

    // Collect non-protected tokens in order (break adjacency across punctuation/newlines/protected spans).
    struct Tok<'a> {
        start: usize,
        end: usize,
        raw: &'a str,
        plain: String,
    }
    let mut tokens: Vec<Tok<'_>> = Vec::new();
    for m in re_tok.find_iter(text) {
        let (s, e) = (m.start(), m.end());
        if is_protected(protected, s, e) {
            continue;
        }
        let plain = normalize_plain(m.as_str());
        if plain.is_empty() || !plain.chars().any(is_arabic_letter) {
            continue;
        }
        tokens.push(Tok {
            start: s,
            end: e,
            raw: m.as_str(),
            plain,
        });
    }

    let mut cache: HashMap<String, Vec<MorphAnalysis>> = HashMap::new();
    let mut findings: Vec<Finding> = Vec::new();

    // Run Brain A v2 statistical Viterbi tagger once over the token stream (pure Rust, ~few ms!)
    let brain_tags = if brain_a.is_enabled() && !tokens.is_empty() {
        let raw_slice: Vec<&str> = tokens.iter().map(|t| t.raw).collect();
        brain_a.predict_sentence(&raw_slice)
    } else {
        Vec::new()
    };

    // Sentence-initial-capable rule: `اما ... أو ...` -> `إما`
    for i in 0..tokens.len() {
        let tok = &tokens[i];
        if tok.plain != "اما" || tok.raw.contains(['أ', 'إ', 'آ']) {
            continue;
        }
        let max_j = (i + 16).min(tokens.len());
        let mut saw_aw = false;
        for j in (i + 1)..max_j {
            let gap = &text[tokens[j - 1].end..tokens[j].start];
            if gap.contains(['.', '؟', '?', '!', '\n']) {
                break;
            }
            if tokens[j].plain == "أو" || tokens[j].raw == "أو" {
                saw_aw = true;
                break;
            }
        }
        if saw_aw {
            findings.push(Finding {
                span: idx.span_from_bytes(tok.start, tok.end),
                original: tok.raw.to_string(),
                suggestion: Some("إما".to_string()),
                rule_id: "GR.CONJ.IMMA_HAMZA".to_string(),
                category: "grammar".to_string(),
                areta_tag: "OH".to_string(),
                arabigee_path: "Orthography > Hamza > Initial > Qat > Particle".to_string(),
                level: "L2".to_string(),
                severity: "warning".to_string(),
                origin: "deterministic_grammar".to_string(),
                confidence: 0.92,
                rule_title_ar: "همزة القطع المكسورة في حرف التفصيل (إمّا)".to_string(),
                rule_explanation_ar: "تُكتب (إمّا) بهمزة قطع أسفل الألف عندما تقترن بـ (أو) للتخيير أو التفصيل (مثل: إما أن تنجح أو تحاول من جديد).".to_string(),
                source_citation: grammar_citation("همزة القطع في الحروف — إمّا التفصيلية"),
            });
        }
    }

    for i in 1..tokens.len() {
        let prev = &tokens[i - 1];
        let curr = &tokens[i];
        // Require pure horizontal whitespace between prev and curr (no comma/period/newline boundary).
        let between = &text[prev.end..curr.start];
        if between.is_empty() || !between.chars().all(|c| c == ' ' || c == '\t') {
            continue;
        }

        // Rule 4: `3–10` + `ألف` -> `آلاف` (e.g. `تسعة ألف` -> `تسعة آلاف`)
        if curr.plain == "ألف" && NUM_3_TO_10.contains(&prev.plain.as_str()) {
            findings.push(Finding {
                span: idx.span_from_bytes(curr.start, curr.end),
                original: curr.raw.to_string(),
                suggestion: Some("آلاف".to_string()),
                rule_id: "GR.NUM.ALF_PLURAL".to_string(),
                category: "grammar".to_string(),
                areta_tag: "XN".to_string(),
                arabigee_path: "Syntax > Numbers > AlfPlural".to_string(),
                level: "L2".to_string(),
                severity: "warning".to_string(),
                origin: "deterministic_grammar".to_string(),
                confidence: 0.96,
                rule_title_ar: "جمع تمييز الألوف بعد الأعداد (3–10)".to_string(),
                rule_explanation_ar: "تُجمع كلمة (ألف) بعد الأعداد من ثلاثة إلى عشرة على (آلاف) مجرورة بالإضافة (مثل: تسعة آلاف، خمسة آلاف)، لا (تسعة ألف).".to_string(),
                source_citation: grammar_citation("قواعد العدد والمعدود — تمييز الأعداد المفردة (3–10)"),
            });
            continue;
        }

        // Rule 4b: `20..90` (or `11..19` ending in `عشر`/`عشرة`) + singular indefinite consonant-ending noun missing `ـًا`
        let prev_is_11_99 = NUM_TENS_20_TO_90.contains(&prev.plain.as_str())
            || (matches!(prev.plain.as_str(), "عشر" | "عشرة")
                && i >= 2
                && matches!(
                    strip_wf_prefix(&tokens[i - 2].plain),
                    "أحد" | "احد" | "إحدى" | "احدى" | "اثنا" | "اثني" | "اثنتا" | "اثنتي"
                        | "ثلاثة" | "ثلاث" | "أربعة" | "أربع" | "خمسة" | "خمس"
                        | "ستة" | "ست" | "سبعة" | "سبع" | "ثمانية" | "ثماني" | "تسعة" | "تسع"
                ));
        if prev_is_11_99 && curr.plain.chars().count() >= 3 {
            let last_c = curr.plain.chars().last().unwrap_or(' ');
            // Only flag when missing explicit accusative tanween AND ends on a consonant that visibly adds `ًا`
            let has_tanween_fath = curr.raw.contains('\u{064b}');
            let already_acc_alef = matches!(last_c, 'ا' | 'ة' | 'ى' | 'ء' | 'ي');
            if !has_tanween_fath && !already_acc_alef && !curr.plain.starts_with("ال") {
                let an_list = cache
                    .entry(curr.plain.clone())
                    .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
                // Require strictly singular indefinite nominal (never verb/prop_noun/plural/function word).
                let is_sg_indef_noun = !an_list.is_empty()
                    && an_list.iter().all(|a| {
                        matches!(a.pos.as_str(), "noun" | "adj")
                            && a.number_cat.as_deref() == Some("s")
                    })
                    && an_list.iter().any(|a| a.state.as_deref() == Some("i"));
                if is_sg_indef_noun {
                    findings.push(Finding {
                        span: idx.span_from_bytes(curr.start, curr.end),
                        original: curr.raw.to_string(),
                        suggestion: Some(format!("{}ًا", curr.raw)),
                        rule_id: "GR.NUM.TAMYIZ_11_99".to_string(),
                        category: "grammar".to_string(),
                        areta_tag: "XN".to_string(),
                        arabigee_path: "Syntax > Numbers > Tamyiz11_99".to_string(),
                        level: "L2".to_string(),
                        severity: "warning".to_string(),
                        origin: "deterministic_grammar".to_string(),
                        confidence: 0.90,
                        rule_title_ar: "تنوين تمييز الأعداد من 11 إلى 99".to_string(),
                        rule_explanation_ar: "الاسم المفرد الواقع بعد الأعداد من (11) إلى (99) يُعرب تمييزاً مفرداً منصوباً، فتُزاد له ألف التنوين إذا انتهى بحرف صحيح (مثل: خمسون تلميذًا، عشرون يومًا).".to_string(),
                        source_citation: grammar_citation("تمييز الأعداد المركبة والعقود (11–99)"),
                    });
                    continue;
                }
            }
        }

        // Rule 4c: `مئة/مائة/ألف/مليون/مليار` (or standalone `3–10`, NEVER compound `11–19`!) + noun with erroneous `ـًا`
        // (e.g. `مائة جزءًا` -> `مائة جزءٍ`, `ألف كتابًا` -> `ألف كتابٍ`; skips `خمسة عشر عامًا`, `أحد عشر ولدًا`, `إحدى عشرة بجعةً`).
        if !prev_is_11_99
            && (NUM_HUNDREDS_THOUSANDS.contains(&prev.plain.as_str())
                || NUM_3_TO_10.contains(&prev.plain.as_str()))
            && (curr.raw.contains('\u{064b}') || (curr.plain.ends_with('ا') && curr.raw.ends_with('\u{064b}')))
            && curr.plain.chars().count() >= 3
            && !curr.plain.starts_with("ال")
        {
            let an_list = cache
                .entry(curr.plain.clone())
                .or_insert_with(|| morph.analyze(db, &curr.plain, 12));
            let is_noun_adj = an_list.iter().any(|a| matches!(a.pos.as_str(), "noun" | "adj"));
            if is_noun_adj {
                let is_3_10 = NUM_3_TO_10.contains(&prev.plain.as_str());
                let stripped = curr
                    .raw
                    .trim_end_matches('\u{064b}')
                    .trim_end_matches('ا')
                    .trim_end_matches('\u{064b}');
                if stripped.chars().count() >= 2 {
                    findings.push(Finding {
                        span: idx.span_from_bytes(curr.start, curr.end),
                        original: curr.raw.to_string(),
                        suggestion: Some(format!("{stripped}\u{064d}")),
                        rule_id: if is_3_10 {
                            "GR.NUM.3_10_GENITIVE".to_string()
                        } else {
                            "GR.NUM.HUNDRED_THOUSAND_GENITIVE".to_string()
                        },
                        category: "grammar".to_string(),
                        areta_tag: "XN".to_string(),
                        arabigee_path: "Syntax > Numbers > GenitiveIdafa".to_string(),
                        level: "L2".to_string(),
                        severity: "warning".to_string(),
                        origin: "deterministic_grammar".to_string(),
                        confidence: 0.94,
                        rule_title_ar: if is_3_10 {
                            "جرّ تمييز الأعداد (3–10) بالإضافة".to_string()
                        } else {
                            "جرّ تمييز المئة والألف ومضاعفاتهما بالإضافة".to_string()
                        },
                        rule_explanation_ar: if is_3_10 {
                            "المعدود بعد الأعداد (3–10) يكون جمعًا مجرورًا بالإضافة بتنوين كسر لا منصوبًا بألف تنوين.".to_string()
                        } else {
                            "المعدود بعد (مئة/مائة/ألف/مليون) يكون مفردًا مجرورًا بالإضافة (مثل: مئة جزءٍ، ألف كتابٍ) لا منصوبًا بألف تنوين.".to_string()
                        },
                        source_citation: grammar_citation("تمييز العدد والمعدود — المجرور بالإضافة"),
                    });
                    continue;
                }
            }
        }

        // Rule 4d: Missing accusative tanween `ـًا` on indefinite predicate of `كان/أكن/ليس/أليس/يبدو/صار/أصبح`
        // (e.g. `لم أكن مستعد لمواجهتها` -> `مستعدًا`, `كان الأمر طبيعي جدًا` -> `طبيعيًا`, `أليس هذا ظلم؟` -> `ظلمًا`).
        // Guards strictly against iḍāfa (skips if followed by a noun/ال-noun), elatives/diptotes, and verbs/pronouns.
        if curr.plain.chars().count() >= 3
            && !curr.raw.contains(['\u{064b}', '\u{064c}', '\u{064d}'])
            && !curr.plain.starts_with("ال")
            && !NO_TANWEEN_SKIP.contains(&curr.plain.as_str())
            && !glossary_plain.contains(&curr.plain)
        {
            let last_c = curr.plain.chars().last().unwrap_or(' ');
            // Keep `ي` only for common nisba adjectives (`مثالي`/`طبيعي` -> `مثاليًا`/`طبيعيًا`)
            let is_nisba_ya = matches!(
                curr.plain.as_str(),
                "مثالي" | "طبيعي" | "حقيقي" | "منطقي" | "شخصي" | "أساسي" | "ضروري" | "عادي"
                    | "رسمي" | "عملي" | "علمي" | "أدبي" | "نفسي" | "داخلي" | "خارجي" | "غبي"
                    | "ذكي" | "قوي" | "جدي" | "كلي" | "جزئي" | "سلبي" | "إيجابي"
            );
            let allow_end = !matches!(last_c, 'ا' | 'ة' | 'ى' | 'ء' | 'ه')
                && !(last_c == 'ي' && !is_nisba_ya);
            let prev_is_kana = KANA_PRED_TRIGGERS.contains(&prev.plain.as_str());
            let prev2_is_kana = i >= 2
                && KANA_PRED_TRIGGERS.contains(&tokens[i - 2].plain.as_str())
                && matches!(
                    prev.plain.as_str(),
                    "هذا" | "هذه" | "ذلك" | "تلك" | "الأمر" | "الموضوع" | "الشيء" | "الشخص" | "الوقت" | "المكان" | "الجو" | "الطريق" | "البيت" | "الحال" | "الوضع" | "القرار" | "السؤال" | "الجواب" | "هو" | "هي" | "أنا" | "أنت" | "نحن" | "هم" | "كل"
                )
                && text[tokens[i - 2].end..prev.start].chars().all(|c| c == ' ' || c == '\t');
            let next_blocks_tanween = tokens.get(i + 1).is_some_and(|nt| {
                let gap = &text[curr.end..nt.start];
                if !gap.chars().all(|c| c == ' ' || c == '\t') {
                    return false;
                }
                // Next word starting with `ال` or being a bare noun likely makes `curr` mudāf (`كان مجرد صورة`, `كان صاحب كتاب`)
                nt.plain.starts_with("ال")
                    || (!nt.plain.starts_with('ل')
                        && !nt.plain.starts_with('ب')
                        && !matches!(
                            nt.plain.as_str(),
                            "جدًا" | "جدا" | "في" | "من" | "على" | "عن" | "إلى" | "مع" | "أن" | "إن" | "أو" | "و" | "بل" | "لكن" | "حتى" | "إذا" | "عندما" | "حين" | "لأن" | "فقط" | "تمامًا" | "حقًا" | "فعلًا" | "قليلًا" | "كثيرًا" | "دائمًا" | "أبدًا" | "أيضًا" | "كما" | "الذي" | "التي"
                        ))
            });
            if allow_end && (prev_is_kana || prev2_is_kana) && !next_blocks_tanween {
                let an_list = cache
                    .entry(curr.plain.clone())
                    .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
                // Reject prepositional/interrogative proclitics (`بسبب` -> `بِ`, `أحلم` -> `أَ`)
                let has_blocking_proclitic = an_list.iter().any(|a| {
                    a.proclitic
                        .as_deref()
                        .is_some_and(|p| p.contains(['ب', 'ل', 'ك', 'أ']))
                });
                let is_pure_sg_indef = !has_blocking_proclitic
                    && !an_list.is_empty()
                    && an_list.iter().all(|a| {
                        // On curated nisba adjectives (`مثالي`, `طبيعي`), ignore secondary
                        // construct possessive/dual enclitic readings (`مِثَالِي`, `مِثَالَيَّ`, `طبيعِي`).
                        if is_nisba_ya
                            && a.state.as_deref() == Some("c")
                            && a.enclitic.as_deref().is_some_and(|e| {
                                let ep = normalize_plain(e);
                                matches!(ep.as_str(), "ي" | "يّ" | "يا")
                            })
                        {
                            return true;
                        }
                        matches!(a.pos.as_str(), "noun" | "adj")
                            && a.number_cat.as_deref() == Some("s")
                    })
                    && an_list
                        .iter()
                        .any(|a| matches!(a.pos.as_str(), "noun" | "adj") && a.state.as_deref() == Some("i"));
                if is_pure_sg_indef {
                    findings.push(Finding {
                        span: idx.span_from_bytes(curr.start, curr.end),
                        original: curr.raw.to_string(),
                        suggestion: Some(format!("{}ًا", curr.raw)),
                        rule_id: "GR.TANWEEN.KANA_LAYSA".to_string(),
                        category: "grammar".to_string(),
                        areta_tag: "XC".to_string(),
                        arabigee_path: "Syntax > Case > KanaPredicateTanween".to_string(),
                        level: "L3".to_string(),
                        severity: "style_advisory".to_string(),
                        origin: "deterministic_grammar".to_string(),
                        confidence: 0.85,
                        rule_title_ar: "تنوين نصب خبر (كان/ليس/يبدو/صار) النكرة".to_string(),
                        rule_explanation_ar: "خبر (كان وأخواتها / ليس / يبدو / صار / أصبح) النكرة المفرد منصوب، فتُزاد له ألف تنوين النصب (مثل: مستعدًا، طبيعيًا، مثاليًا، ظلمًا).".to_string(),
                        source_citation: grammar_citation("نواسخ الجملة الاسمية — نصب خبر كان وأخواتها"),
                    });
                    continue;
                }
            }
        }

        // Lazy ALMOR analysis only when `prev` is a known grammatical trigger OR `curr` is a hamza-pronoun noun / valency phrase.
        let prev_is_rel_min = matches!(prev.plain.as_str(), "من" | "ومن" | "فمن")
            && brain_tags
                .get(i - 1)
                .is_some_and(|t| t.pos == "pron_rel");
        let is_jussive = JUSSIVE_PARTICLES.contains(&prev.plain.as_str());
        let is_subj = SUBJUNCTIVE_PARTICLES.contains(&prev.plain.as_str());
        let is_prep = PREPOSITIONS.contains(&prev.plain.as_str()) && !prev_is_rel_min;
        let is_inna = INNA_SISTERS.contains(&prev.plain.as_str());
        let is_la_nahiya = matches!(prev.plain.as_str(), "لا" | "ولا" | "فلا") && i >= 1;

        // Rule 6b: Unambiguous Five Nouns (`ذو/ذا/ذي`, `أبو/أبا`, `أخو/أخا`) after explicit prep or `إنّ`
        if is_prep && matches!(curr.plain.as_str(), "ذو" | "ذا") {
            findings.push(Finding {
                span: idx.span_from_bytes(curr.start, curr.end),
                original: curr.raw.to_string(),
                suggestion: Some("ذي".to_string()),
                rule_id: "GR.FIVE_NOUNS.CASE".to_string(),
                category: "grammar".to_string(),
                areta_tag: "XC".to_string(),
                arabigee_path: "Syntax > Case > FiveNouns".to_string(),
                level: "L2".to_string(),
                severity: "warning".to_string(),
                origin: "deterministic_grammar".to_string(),
                confidence: 0.94,
                rule_title_ar: "جرّ الأسماء الخمسة بالياء بعد حرف الجر".to_string(),
                rule_explanation_ar: "تُجرّ الأسماء الخمسة بالياء بعد حروف الجر: (ذي) لا (ذو/ذا).".to_string(),
                source_citation: grammar_citation("إعراب الأسماء الخمسة — الجر بالياء"),
            });
            continue;
        }
        if is_inna && matches!(curr.plain.as_str(), "ذو" | "ذي" | "أبو" | "أخو") {
            let fix = match curr.plain.as_str() {
                "ذو" | "ذي" => "ذا",
                "أبو" => "أبا",
                _ => "أخا",
            };
            findings.push(Finding {
                span: idx.span_from_bytes(curr.start, curr.end),
                original: curr.raw.to_string(),
                suggestion: Some(fix.to_string()),
                rule_id: "GR.FIVE_NOUNS.CASE".to_string(),
                category: "grammar".to_string(),
                areta_tag: "XC".to_string(),
                arabigee_path: "Syntax > Case > FiveNouns".to_string(),
                level: "L2".to_string(),
                severity: "warning".to_string(),
                origin: "deterministic_grammar".to_string(),
                confidence: 0.94,
                rule_title_ar: "نصب اسم (إنّ) من الأسماء الخمسة بالألف".to_string(),
                rule_explanation_ar: format!(
                    "الأسماء الخمسة تُنصب بالألف إذا وقعت اسمًا لـ (إنّ) وأخواتها: الصواب ({fix}) لا ({}).",
                    curr.raw
                ),
                source_citation: grammar_citation("إعراب الأسماء الخمسة — النصب بالألف"),
            });
            continue;
        }

        // Clean-room Damascus / Cairo Academy valency & syntax rules (explicit decision citations!)
        if matches!(prev.plain.as_str(), "حيث" | "وحيث" | "فحيث") && curr.plain == "أن" {
            findings.push(Finding {
                span: idx.span_from_bytes(curr.start, curr.end),
                original: curr.raw.to_string(),
                suggestion: Some("إن".to_string()),
                rule_id: "GR.VALENCY.HAYTHU_INNA".to_string(),
                category: "grammar".to_string(),
                areta_tag: "OH".to_string(),
                arabigee_path: "Syntax > Particles > HaythuInna".to_string(),
                level: "L2".to_string(),
                severity: "warning".to_string(),
                origin: "deterministic_grammar".to_string(),
                confidence: 0.96,
                rule_title_ar: "كسر همزة (إنّ) بعد (حيثُ)".to_string(),
                rule_explanation_ar: "تُكسر همزة (إنّ) وجوبًا بعد الظرف (حيثُ) لأنها تضاف إلى جملة، فالصواب (حيث إنّ) لا (حيث أنّ).".to_string(),
                source_citation: grammar_citation("Damascus-Decisions-P2-Item33 (قرار مجمع اللغة العربية بدمشق)"),
            });
            continue;
        }
        if curr.plain == "على" {
            let p_core = strip_wf_prefix(&prev.plain);
            if matches!(p_core, "أثر" | "يؤثر" | "تؤثر" | "أثرت" | "أثروا" | "تأثير") {
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some("في".to_string()),
                    rule_id: "GR.VALENCY.ATHARA_FI".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XP".to_string(),
                    arabigee_path: "Syntax > Valency > VerbPrep".to_string(),
                    level: "L3".to_string(),
                    severity: "style_advisory".to_string(),
                    origin: "academy_valency".to_string(),
                    confidence: 0.82,
                    rule_title_ar: "الأفصح تعدية (أثّر) بـ (في) لا (على)".to_string(),
                    rule_explanation_ar: "الأفصح في الفصحى أن يُقال (أثّر في الأمر) لا (أثّر على الأمر)؛ وإن كان (على) شائعًا معاصرًا.".to_string(),
                    source_citation: grammar_citation("قرارات المجامع اللغوية — تعدّي الفعل (أثّر)"),
                });
                continue;
            }
            if matches!(p_core, "أجاب" | "يجيب" | "تجيب" | "أجبت" | "أجابت" | "أجابوا") {
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some("عن".to_string()),
                    rule_id: "GR.VALENCY.AJABA_AN".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XP".to_string(),
                    arabigee_path: "Syntax > Valency > VerbPrep".to_string(),
                    level: "L3".to_string(),
                    severity: "style_advisory".to_string(),
                    origin: "academy_valency".to_string(),
                    confidence: 0.78,
                    rule_title_ar: "الأفصح: (أجاب عن) مع جواز (أجاب على)".to_string(),
                    rule_explanation_ar: "أجاز مجمع دمشق القولين، غير أن الأفصح تعدية (أجاب) بـ (عن): (أجاب عن السؤال).".to_string(),
                    source_citation: grammar_citation("Damascus-Decisions-P2-Item2 (قرار مجمع اللغة العربية بدمشق)"),
                });
                continue;
            }
        }
        if curr.plain == "من"
            && matches!(strip_wf_prefix(&prev.plain), "تخرج" | "يتخرج" | "تخرجت" | "تخرجوا")
            && tokens
                .iter()
                .skip(i + 1)
                .take(3)
                .any(|nt| {
                    let s = nt.plain.strip_prefix("ال").unwrap_or(&nt.plain);
                    matches!(s, "جامعة" | "كلية" | "معهد" | "مدرسة" | "أكاديمية" | "جامعات" | "كليات" | "معاهد" | "مدارس")
                })
        {
            findings.push(Finding {
                span: idx.span_from_bytes(curr.start, curr.end),
                original: curr.raw.to_string(),
                suggestion: Some("في".to_string()),
                rule_id: "GR.VALENCY.TAKHARRAJA_FI".to_string(),
                category: "grammar".to_string(),
                areta_tag: "XP".to_string(),
                arabigee_path: "Syntax > Valency > VerbPrep".to_string(),
                level: "L3".to_string(),
                severity: "style_advisory".to_string(),
                origin: "academy_valency".to_string(),
                confidence: 0.78,
                rule_title_ar: "الأفصح: (تخرّج في) مع جواز (تخرّج من)".to_string(),
                rule_explanation_ar: "أقرّ مجمع دمشق جواز (تخرّج من الجامعة)، لكن الأفصح والأقرب للسماع (تخرّج في الجامعة).".to_string(),
                source_citation: grammar_citation("Damascus-Decisions-P2-Item190 (قرار مجمع اللغة العربية بدمشق)"),
            });
            continue;
        }

        // Case-sensitive medial hamza before attached pronouns (`رؤسائكم`/`رؤساءكم`/`رؤساؤكم`, `أبناؤنا`/`أبناءنا`/`أبنائنا`)
        if curr.plain.chars().count() >= 5
            && (curr.plain.contains("اؤ") || curr.plain.contains("ائ") || curr.plain.contains("اء"))
        {
            let expected_opt: Option<(&str, f64, &str)> = if is_prep {
                Some(("g", 0.96, "explicit_prep"))
            } else if is_inna {
                Some(("a", 0.95, "explicit_inna"))
            } else {
                brain_tags.get(i).and_then(|t| {
                    if t.pos == "noun" && matches!(t.cas.as_str(), "n" | "a" | "g") {
                        Some((t.cas.as_str(), 0.86, "brain_a_case"))
                    } else {
                        None
                    }
                })
            };
            if let Some((exp_cas, conf, src_mode)) = expected_opt {
                // Respect explicit author vocalization on the hamza seat when relying only on Brain A (`عَرَّفَ أَبْناءَها`).
                let hamza_explicitly_vocalized = curr.raw.contains("ء\u{064e}")
                    || curr.raw.contains("ء\u{064f}")
                    || curr.raw.contains("ء\u{0650}")
                    || curr.raw.contains("ؤ\u{064f}")
                    || curr.raw.contains("ئ\u{0650}");
                if src_mode == "brain_a_case" && hamza_explicitly_vocalized {
                    continue;
                }
                if let Some((fix, cas_ar)) = hamza_case_pronoun_fix(&curr.plain, exp_cas, db, morph) {
                    let (lvl, sev) = if src_mode == "brain_a_case" {
                        ("L3", "style_advisory")
                    } else {
                        ("L2", "warning")
                    };
                    findings.push(Finding {
                        span: idx.span_from_bytes(curr.start, curr.end),
                        original: curr.raw.to_string(),
                        suggestion: Some(fix.clone()),
                        rule_id: "GR.HAMZA.CASE_PRONOUN".to_string(),
                        category: "grammar".to_string(),
                        areta_tag: "OH".to_string(),
                        arabigee_path: "Orthography > Hamza > Medial > CaseInflectedPronoun".to_string(),
                        level: lvl.to_string(),
                        severity: sev.to_string(),
                        origin: src_mode.to_string(),
                        confidence: conf,
                        rule_title_ar: "رسم الهمزة المتوسطة حسب الإعراب قبل الضمير المتصل".to_string(),
                        rule_explanation_ar: format!(
                            "الموقع الإعرابي للكلمة هنا {cas_ar}، والصواب كتابة ({fix}) بدلاً من ({}).",
                            curr.raw
                        ),
                        source_citation: grammar_citation("Cairo-Academy-Hamza-1947 (مجمع القاهرة: الضمير جزء من الكلمة في الهمزة المتوسطة)"),
                    });
                    continue;
                }
            }
        }

        if !(is_jussive || is_subj || is_prep || is_inna || is_la_nahiya) {
            continue;
        }
        // Skip very short tokens that cannot carry defective verb endings or hamza nouns.
        if curr.plain.chars().count() < 3 {
            continue;
        }

        let analyses = cache
            .entry(curr.plain.clone())
            .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
        if analyses.is_empty() {
            continue;
        }

        // Rules 1 & 2: Jussive mood (`لم / لما / لا` الناهية on 2nd-person `ت...ون`)
        if is_jussive {
            if let Some(fix) = afal_khamsa_drop_noon_fix(&curr.plain, analyses) {
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(fix),
                    rule_id: "GR.JUSSIVE.AFAL_KHAMSA".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XM".to_string(),
                    arabigee_path: "Syntax > VerbMood > Jussive > FiveVerbs".to_string(),
                    level: "L2".to_string(),
                    severity: "warning".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.95,
                    rule_title_ar: "جزم الأفعال الخمسة بحذف النون".to_string(),
                    rule_explanation_ar: "الفعل المضارع من الأفعال الخمسة يُجزم بعد (لم / لمّا) بحذف النون (مثل: لم يذهبوا، لا: لم يذهبون).".to_string(),
                    source_citation: grammar_citation("جزم الفعل المضارع من الأفعال الخمسة — حذف النون"),
                });
                continue;
            }
            if let Some(fix) = defective_jussive_fix(&curr.plain, analyses) {
                // Clause-level addressee vs 3rd-person feminine subject resolver:
                // Scan the current sentence window (up to 10 tokens before & 5 tokens after)
                // so authors who don't know grammar rules get a clear verdict instead of a shrug!
                let win_start = i.saturating_sub(10);
                let win_end = (i + 6).min(tokens.len());
                let next_tok = tokens.get(i + 1);
                let mut has_2fs_clue = false;
                let mut has_3fs_clue = next_tok.is_some_and(|nt| {
                    nt.plain.ends_with('ة')
                        || nt.plain.ends_with("تها")
                        || nt.plain.ends_with("ته")
                        || nt.plain.ends_with("يتها")
                });
                for (j, tok) in tokens[win_start..win_end].iter().enumerate() {
                    let abs_j = win_start + j;
                    if abs_j == i {
                        continue;
                    }
                    if tok.raw.contains("أنتِ")
                        || tok.raw.ends_with("كِ")
                        || matches!(
                            tok.plain.as_str(),
                            "يا" | "أنك" | "وأنك" | "لأنك" | "إنك" | "تستحقين" | "تقولين" | "تسمعين" | "تشاهدين" | "تفعلين"
                        )
                    {
                        has_2fs_clue = true;
                    }
                    if abs_j > i
                        && matches!(
                            tok.plain.as_str(),
                            "هي" | "قصتها" | "حكايتها" | "المشكلة" | "الرحلة" | "الفكرة" | "الأزمة" | "الحياة" | "المباراة" | "العلاقة"
                        )
                    {
                        has_3fs_clue = true;
                    }
                }
                let core = strip_wf_prefix(&curr.plain);
                let is_t_ya_ambig = core.starts_with('ت') && curr.plain.ends_with('ي');
                if is_t_ya_ambig && has_2fs_clue && !has_3fs_clue {
                    continue;
                }
                let (rid, lvl, sev, conf, title, expl) =
                    if is_t_ya_ambig && !has_3fs_clue {
                        (
                            "GR.JUSSIVE.AMBIGUOUS_2FS",
                            "L3",
                            "style_advisory",
                            0.75,
                            "تأكّد من المقصود بعد (لم): «أنتِ» أم «هي»؟",
                            "إن كان الكلام موجّهاً لأنثى («أنتِ لم تنتهي») فالرسم صحيح تماماً. وإن كان عن شيء أو شخص غائب («المشكلة لم تنتهِ») فالصواب حذف الياء ووضع كسرة تحت الحرف الأخير.",
                        )
                    } else {
                        (
                            "GR.JUSSIVE.DEFECTIVE",
                            "L2",
                            "warning",
                            0.94,
                            "حذف حرف العلة من الفعل المعتل بعد (لم)",
                            "بعد (لم / لمّا) يُحذف حرف العلة من آخر الفعل المضارع المعتل وتوضع حركة بدلاً منه (مثل: لم أقضِ بدلاً من لم أقضي، لم تنتهِ بدلاً من لم تنتهي، لم يدعُ بدلاً من لم يدعو).",
                        )
                    };
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(fix),
                    rule_id: rid.to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XM".to_string(),
                    arabigee_path: "Syntax > VerbMood > Jussive > Defective".to_string(),
                    level: lvl.to_string(),
                    severity: sev.to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: conf,
                    rule_title_ar: title.to_string(),
                    rule_explanation_ar: expl.to_string(),
                    source_citation: grammar_citation("جزم الفعل المضارع المعتل الآخر — حذف حرف العلة"),
                });
                continue;
            }
        } else if is_la_nahiya {
            // Restrict `لا` to 2nd-person `ت...ون`/`ت...ان` and skip interrogative contexts (`لماذا لا تفترضان`, `لا تحتاجون...؟`).
            let prev2 = (i >= 2).then(|| tokens[i - 2].plain.as_str());
            let after_interrog = matches!(prev2, Some("لماذا" | "هل" | "كيف" | "متى" | "أين" | "ماذا" | "أو"));
            let has_qmark_soon = text[curr.end..].chars().take(60).any(|c| c == '؟' || c == '?');
            let core = strip_wf_prefix(&curr.plain);
            if core.starts_with('ت') && !after_interrog && !has_qmark_soon {
                if let Some(fix) = afal_khamsa_drop_noon_fix(&curr.plain, analyses) {
                    findings.push(Finding {
                        span: idx.span_from_bytes(curr.start, curr.end),
                        original: curr.raw.to_string(),
                        suggestion: Some(fix),
                        rule_id: "GR.JUSSIVE.LA_NAHIYA".to_string(),
                        category: "grammar".to_string(),
                        areta_tag: "XM".to_string(),
                        arabigee_path: "Syntax > VerbMood > Jussive > LaNahiya".to_string(),
                        level: "L3".to_string(),
                        severity: "style_advisory".to_string(),
                        origin: "deterministic_grammar".to_string(),
                        confidence: 0.80,
                        rule_title_ar: "تنبيه: جزم الفعل بعد (لا) الناهية بحذف النون".to_string(),
                        rule_explanation_ar: "إذا كانت (لا) هنا ناهيةً فالفعل المضارع بعدها مجزوم بحذف النون (مثل: لا تؤخروا). أما إن كانت نافيةً خبريةً فثبوت النون صحيح — يُراجع بالسياق.".to_string(),
                        source_citation: grammar_citation("الفرق بين لا الناهية الجازمة ولا النافية"),
                    });
                    continue;
                }
            }
        }

        // Rule 3: Subjunctive mood (`لن / أن / كي` + `ت/ي...ون` -> `وا`)
        if is_subj && curr.plain.ends_with("ون") {
            if let Some(fix) = afal_khamsa_drop_noon_fix(&curr.plain, analyses) {
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(fix),
                    rule_id: "GR.SUBJUNCTIVE.AFAL_KHAMSA".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XM".to_string(),
                    arabigee_path: "Syntax > VerbMood > Subjunctive > FiveVerbs".to_string(),
                    level: "L2".to_string(),
                    severity: "warning".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.94,
                    rule_title_ar: "نصب الأفعال الخمسة بحذف النون".to_string(),
                    rule_explanation_ar: "الفعل المضارع من الأفعال الخمسة يُنصب بعد (لن / أن / كي) بحذف النون (مثل: لن يذهبوا، أن تفعلوا، ليكونوا).".to_string(),
                    source_citation: grammar_citation("نصب الفعل المضارع من الأفعال الخمسة — حذف النون"),
                });
                continue;
            }
        }

        // Rule 5: Preposition + strictly nominative sound plural/dual (`ون`/`ان` -> `ين`)
        // plus contextual hamza-omission noun check (e.g. `عن اهلك` -> `عن أهلك`).
        if is_prep {
            if let Some(suf) = strict_nom_sound_pl_or_dual(&curr.plain, analyses) {
                let base = curr.plain.strip_suffix(suf).unwrap();
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(format!("{base}ين")),
                    rule_id: "GR.PREP.PLURAL_DUAL_CASE".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XC".to_string(),
                    arabigee_path: "Syntax > Case > Genitive > SoundPluralDual".to_string(),
                    level: "L2".to_string(),
                    severity: "warning".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.95,
                    rule_title_ar: "جرّ جمع المذكر السالم والمثنى بالياء بعد حرف الجر".to_string(),
                    rule_explanation_ar: "يُجرّ جمع المذكر السالم وملحقاته وألفاظ العقود والمثنى بالياء بعد حروف الجر (مثل: في المسلمين، من عشرين، على الطالبين).".to_string(),
                    source_citation: grammar_citation("علامات الجر الفرعية — الياء في الجمع المذكر والمثنى"),
                });
                continue;
            }
            if matches!(
                prev.plain.as_str(),
                "في" | "إلى" | "على" | "عن" | "وفي" | "وإلى" | "وعلى" | "وعن" | "ففي" | "فإلى" | "فعلى" | "فعن"
            ) {
                if let Some(rest) = curr.plain.strip_prefix('ا') {
                    if !curr.plain.starts_with("ال")
                        && analyses.iter().all(|a| a.pos == "verb")
                    {
                        let mut restored: Option<String> = None;
                        for hamza in ['أ', 'إ'] {
                            let cand = format!("{hamza}{rest}");
                            let cand_an = morph.analyze(db, &cand, 10);
                            if cand_an.iter().any(|a| a.pos == "noun") {
                                restored = Some(cand);
                                break;
                            }
                        }
                        if let Some(fix) = restored {
                            findings.push(Finding {
                                span: idx.span_from_bytes(curr.start, curr.end),
                                original: curr.raw.to_string(),
                                suggestion: Some(fix.clone()),
                                rule_id: "GR.PREP.MISSING_HAMZA_NOUN".to_string(),
                                category: "grammar".to_string(),
                                areta_tag: "OH".to_string(),
                                arabigee_path: "Syntax > Preposition > MissingHamzaNoun".to_string(),
                                level: "L2".to_string(),
                                severity: "warning".to_string(),
                                origin: "deterministic_grammar".to_string(),
                                confidence: 0.95,
                                rule_title_ar: "همزة قطع مفقودة في اسم بعد حرف الجر".to_string(),
                                rule_explanation_ar: format!(
                                    "حرف الجر ({}) لا يليه فعل في العربية بل اسم؛ والصيغة ({}) بلا همزة تُقرأ كفعل فقط، بينما باستعادة الهمزة تصبح اسمًا صحيحًا ({}).",
                                    prev.plain, curr.raw, fix
                                ),
                                source_citation: grammar_citation("اختصاص حروف الجر بالأسماء + همزة القطع"),
                            });
                            continue;
                        }
                    }
                }
            }
        }

        // Rule 6: `إنّ` and sisters + strictly nominative sound plural/dual (`ون`/`ان` -> `ين`)
        if is_inna {
            if let Some(suf) = strict_nom_sound_pl_or_dual(&curr.plain, analyses) {
                let base = curr.plain.strip_suffix(suf).unwrap();
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(format!("{base}ين")),
                    rule_id: "GR.INNA.PLURAL_CASE".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XC".to_string(),
                    arabigee_path: "Syntax > Case > Inna > SoundPluralDual".to_string(),
                    level: "L2".to_string(),
                    severity: "warning".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.93,
                    rule_title_ar: "نصب اسم (إنّ) وأخواتها بالياء في الجمع والمثنى".to_string(),
                    rule_explanation_ar: "اسم (إنّ / أنّ / لكنّ / لعلّ / ليت) منصوب، وعلامة نصبه الياء في جمع المذكر السالم والمثنى (مثل: إنّ المؤمنين، لكنّ الطالبين).".to_string(),
                    source_citation: grammar_citation("نواسخ الجملة الاسمية — إنّ وأخواتها"),
                });
            }
        }
    }

    findings
}
