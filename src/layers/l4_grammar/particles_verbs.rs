//! Layer 4 verb mood, conjunction hamza, and alif-fariqa rules:
//! - `GR.CONJ.IMMA_HAMZA`
//! - `GR.ALIF_FARIQA.MISSING_PLURAL`
//! - `GR.JUSSIVE.AFAL_KHAMSA` / `GR.JUSSIVE.DEFECTIVE` / `GR.JUSSIVE.AMBIGUOUS_2FS` / `GR.JUSSIVE.LA_NAHIYA`
//! - `GR.SUBJUNCTIVE.AFAL_KHAMSA`

use std::collections::HashMap;

use crate::db::LisanDb;
use crate::engine::Finding;
use crate::morph::{MorphAnalysis, MorphAnalyzer};
use crate::normalize::normalize_plain;
use crate::spans::OffsetIndex;

use super::{grammar_citation, strip_wf_prefix, GrammarTok};

/// Check if an analysis represents a present-tense imperfect verb (`asp=i`).
fn is_imperfect_verb(a: &MorphAnalysis) -> bool {
    a.pos == "verb" && a.aspect.as_deref() == Some("i")
}

/// Check whether an imperfect verb analysis has a defective (weak) 3rd radical (`و` or `ي`)
/// and ends on a plain stem vowel letter (`ي`/`و`/`ى`) that drops in the jussive mood.
fn defective_jussive_fix(plain: &str, analyses: &[MorphAnalysis]) -> Option<String> {
    let last = plain.chars().last()?;
    if !matches!(last, 'ي' | 'و' | 'ى') || plain.chars().count() < 3 {
        return None;
    }
    if plain.ends_with("وا") || plain.ends_with("ني") {
        return None;
    }
    let mut is_weak_imp = false;
    let mut saw_2fs_ya = false;
    let mut haraka = "";
    for a in analyses {
        if !is_imperfect_verb(a) {
            if matches!(a.pos.as_str(), "prep" | "func") {
                return None;
            }
            continue;
        }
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
/// jussive or subjunctive particle.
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
        let enc_plain = a
            .enclitic
            .as_deref()
            .map(normalize_plain)
            .unwrap_or_default();
        if enc_plain == expected_enc
            && (a.mood.as_deref() == Some("i") || enc_plain == "ون" || enc_plain == "ان")
        {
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

/// Sentence-initial-capable check: `اما ... أو ...` -> `إما`.
pub(crate) fn check_imma_hamza(
    text: &str,
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    findings: &mut Vec<Finding>,
) {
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
}

/// Rule 4g: `لم`/`لن`/`أن`/`قد`/`لقد`/`حتى` + plural verb missing `ألف فارقة` (`يذهبو` -> `يذهبوا`).
pub(crate) fn check_missing_alif_fariqa(
    prev: &GrammarTok<'_>,
    curr: &GrammarTok<'_>,
    idx: &OffsetIndex<'_>,
    db: &LisanDb,
    morph: &MorphAnalyzer,
    cache: &mut HashMap<String, Vec<MorphAnalysis>>,
    findings: &mut Vec<Finding>,
) -> bool {
    if !(matches!(
        prev.plain.as_str(),
        "لم" | "لن" | "أن" | "كي" | "حتى" | "قد" | "لقد" | "ولم" | "ولن" | "وأن" | "وقد"
    )) || !curr.plain.ends_with('و')
        || curr.plain.chars().count() < 4
    {
        return false;
    }
    let with_alef = format!("{}ا", curr.plain);
    let orig_an = cache
        .entry(curr.plain.clone())
        .or_insert_with(|| morph.analyze(db, &curr.plain, 8));
    if orig_an.is_empty() {
        let alt_an = morph.analyze(db, &with_alef, 10);
        if alt_an.iter().any(|a| {
            a.pos == "verb"
                && a.enclitic
                    .as_deref()
                    .map(normalize_plain)
                    .is_some_and(|e| e == "وا" || e == "ا")
        }) {
            findings.push(Finding {
                span: idx.span_from_bytes(curr.start, curr.end),
                original: curr.raw.to_string(),
                suggestion: Some(with_alef),
                rule_id: "GR.ALIF_FARIQA.MISSING_PLURAL".to_string(),
                category: "grammar".to_string(),
                areta_tag: "OW".to_string(),
                arabigee_path: "Orthography > Waw > MissingAlifFariqa".to_string(),
                level: "L2".to_string(),
                severity: "warning".to_string(),
                origin: "deterministic_grammar".to_string(),
                confidence: 0.96,
                rule_title_ar: "إثبات الألف الفارقة بعد واو الجماعة".to_string(),
                rule_explanation_ar: "تُزاد الألف الفارقة بعد واو الجماعة في الأفعال الماضية والمضارعة المنصوبة والمجزومة (مثل: لم يذهبوا، لن يرجعوا، قد فعلوا).".to_string(),
                source_citation: grammar_citation("الألف الفارقة بعد واو الجماعة"),
            });
            return true;
        }
    }
    false
}

/// Rules 1, 2, & 3: jussive (`لم`/`لما`/`لا الناهية`) and subjunctive (`لن`/`أن`/`كي`...) verb moods.
#[allow(clippy::too_many_arguments)]
pub(crate) fn check_verb_moods(
    text: &str,
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    i: usize,
    is_jussive: bool,
    is_la_nahiya: bool,
    is_subj: bool,
    analyses: &[MorphAnalysis],
    findings: &mut Vec<Finding>,
) -> bool {
    let curr = &tokens[i];
    if is_jussive {
        if let Some(fix) = afal_khamsa_drop_noon_fix(&curr.plain, analyses) {
            let prev_tok = &tokens[i - 1];
            let has_vocative_ya = tokens[i.saturating_sub(6)..(i - 1)]
                .iter()
                .any(|t| t.plain == "يا" || t.plain == "فلم");
            if prev_tok.plain == "لم" && has_vocative_ya && curr.plain.starts_with('ت') {
                return false;
            }
            if prev_tok.plain == "فلم" && curr.plain.starts_with('ت') {
                return false;
            }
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
            return true;
        }
        if let Some(fix) = defective_jussive_fix(&curr.plain, analyses) {
            // Skip rare double-weak (لفيف مقرون) classical verb `يعي` (`وَلَمْ يَعْيَ`, Q46:33).
            if curr.plain == "يعي" && curr.raw.ends_with('ي') {
                return false;
            }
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
                        "يا" | "أنك" | "وأنك" | "لأنك" | "إنك" | "تستحقين" | "تقولين"
                            | "تسمعين" | "تشاهدين" | "تفعلين"
                    )
                {
                    has_2fs_clue = true;
                }
                if abs_j > i
                    && matches!(
                        tok.plain.as_str(),
                        "هي" | "قصتها" | "حكايتها" | "المشكلة" | "الرحلة" | "الفكرة"
                            | "الأزمة" | "الحياة" | "المباراة" | "العلاقة"
                    )
                {
                    has_3fs_clue = true;
                }
            }
            let core = strip_wf_prefix(&curr.plain);
            let is_t_ya_ambig = core.starts_with('ت') && curr.plain.ends_with('ي');
            if is_t_ya_ambig && has_2fs_clue && !has_3fs_clue {
                return true;
            }
            let (rid, lvl, sev, conf, title, expl) = if is_t_ya_ambig && !has_3fs_clue {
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
            return true;
        }
    } else if is_la_nahiya {
        let prev2 = (i >= 2).then(|| tokens[i - 2].plain.as_str());
        let after_interrog = matches!(
            prev2,
            Some("لماذا" | "هل" | "كيف" | "متى" | "أين" | "ماذا" | "أو")
        );
        let has_qmark_soon = text[curr.end..]
            .chars()
            .take(60)
            .any(|c| c == '؟' || c == '?');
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
                return true;
            }
        }
    }

    if is_subj && (curr.plain.ends_with("ون") || curr.plain.ends_with("ان")) {
        // Guard against feminine plural `نون النسوة` homograph `أن يعفون` (Q2:237)
        // and classical/Quranic elided 1sg `ياء المتكلم` (`أن يحضرونِ`, `أن يكذبونِ`, `حتى تؤتونِ`).
        let win_lo = i.saturating_sub(10);
        let has_fem_pl_ctx = tokens[win_lo..i].iter().any(|t| {
            t.plain.ends_with("هن")
                || matches!(
                    t.plain.as_str(),
                    "النساء" | "نساء" | "النسوة" | "المطلقات" | "طلقتموهن"
                )
        });
        if curr.plain == "يعفون" && has_fem_pl_ctx {
            return false;
        }
        let prev_is_an = tokens[i - 1].plain == "أن";
        let prev2 = (i >= 2).then(|| tokens[i - 2].plain.as_str());
        if prev_is_an
            && matches!(prev2, Some("رب" | "ربي" | "لولا" | "أخاف"))
            && matches!(
                curr.plain.as_str(),
                "يحضرون" | "يكذبون" | "تفندون" | "تؤتون"
            )
        {
            return false;
        }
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
            return true;
        }
    }

    false
}

/// Checks `لام التعليل / لام الجحود` (`ليكونون` -> `ليكونوا`) and coordinated
/// subjunctive/jussive `أفعال خمسة` (`لن يدرسوا ويتواصلون` -> `ويتواصلوا`).
#[allow(clippy::too_many_arguments)]
pub(crate) fn check_lam_talil_or_coord_mood(
    text: &str,
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    i: usize,
    db: &LisanDb,
    morph: &MorphAnalyzer,
    cache: &mut HashMap<String, Vec<MorphAnalysis>>,
    findings: &mut Vec<Finding>,
) -> bool {
    let curr = &tokens[i];
    if curr.plain.chars().count() >= 6
        && (curr.plain.ends_with("ون") || curr.plain.ends_with("ان"))
        && (curr.plain.starts_with("لي")
            || curr.plain.starts_with("لت")
            || curr.plain.starts_with("ولي")
            || curr.plain.starts_with("ولت")
            || curr.plain.starts_with("فلي")
            || curr.plain.starts_with("فلت"))
    {
        let an_list = cache
            .entry(curr.plain.clone())
            .or_insert_with(|| morph.analyze(db, &curr.plain, 12));
        let all_lam_imp = !an_list.is_empty()
            && an_list.iter().all(|a| {
                a.pos == "verb"
                    && a.aspect.as_deref() == Some("i")
                    && a.proclitic
                        .as_deref()
                        .map(normalize_plain)
                        .is_some_and(|p| p.contains('ل'))
            });
        let has_inna_before = tokens[i.saturating_sub(4)..i].iter().any(|t| {
            matches!(
                t.plain.as_str(),
                "إن" | "إنهم" | "إنكم" | "إنك" | "إنه" | "إنها" | "إننا" | "وإن" | "فإن" | "والله" | "لئن"
            )
        });
        if all_lam_imp && !has_inna_before {
            let expected_enc = if curr.plain.ends_with("ون") { "ون" } else { "ان" };
            let matches_enc = an_list.iter().any(|a| {
                a.enclitic
                    .as_deref()
                    .map(normalize_plain)
                    .is_some_and(|e| e == expected_enc)
            });
            if matches_enc {
                let fix = if let Some(b) = curr.plain.strip_suffix("ون") {
                    format!("{b}وا")
                } else {
                    format!("{}ا", curr.plain.strip_suffix("ان").unwrap())
                };
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(fix),
                    rule_id: "GR.SUBJUNCTIVE.LAM_TALIL".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XM".to_string(),
                    arabigee_path: "Syntax > VerbMood > Subjunctive > LamTalil".to_string(),
                    level: "L3".to_string(),
                    severity: "style_advisory".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.84,
                    rule_title_ar: "نصب الأفعال الخمسة بعد لام التعليل أو الجحود بحذف النون".to_string(),
                    rule_explanation_ar: "إذا كانت اللام للتعليل أو الجحود فالفعل المضارع من الأفعال الخمسة بعدها منصوب بحذف النون (مثل: ليكونوا، ليذهبوا). أما إن كانت لام الابتداء/التوكيد (إنّهم ليعلمون) فثبوت النون صحيح.".to_string(),
                    source_citation: grammar_citation("نصب الفعل المضارع بعد لام التعليل ولام الجحود"),
                });
                return true;
            }
        }
    }

    if curr.plain.chars().count() >= 6
        && (curr.plain.starts_with("وي")
            || curr.plain.starts_with("وت")
            || curr.plain.starts_with("في")
            || curr.plain.starts_with("فت"))
        && (curr.plain.ends_with("ون") || curr.plain.ends_with("ان"))
    {
        let win_lo = i.saturating_sub(4);
        let mut saw_mood_verb = false;
        for j in (win_lo..i).rev() {
            let gap = &text[tokens[j].end..tokens[j + 1].start];
            if gap.contains(['.', '،', '؛', '؟', '!', '\n']) {
                break;
            }
            if j >= 1
                && matches!(
                    tokens[j - 1].plain.as_str(),
                    "لم" | "لن" | "أن" | "كي" | "لكي" | "حتى" | "لئلا" | "ولم" | "ولن" | "وأن"
                )
                && (tokens[j].plain.ends_with("وا") || tokens[j].plain.ends_with("ا"))
            {
                saw_mood_verb = true;
                break;
            }
        }
        if saw_mood_verb {
            let bare = &curr.plain[curr.plain.chars().next().unwrap().len_utf8()..];
            let an_list = cache
                .entry(bare.to_string())
                .or_insert_with(|| morph.analyze(db, bare, 12));
            if let Some(base_fix) = afal_khamsa_drop_noon_fix(bare, an_list) {
                let prefix = curr.plain.chars().next().unwrap();
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(format!("{prefix}{base_fix}")),
                    rule_id: "GR.SUBJUNCTIVE.COORD_AFAL_KHAMSA".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XM".to_string(),
                    arabigee_path: "Syntax > VerbMood > Coordinated > FiveVerbs".to_string(),
                    level: "L2".to_string(),
                    severity: "warning".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.90,
                    rule_title_ar: "عطف فعل من الأفعال الخمسة على منصوب أو مجزوم".to_string(),
                    rule_explanation_ar: "الفعل المعطوف على فعل مضارع منصوب أو مجزوم يتبعه في الإعراب، فيُحذف نونه إن كان من الأفعال الخمسة (مثل: لم يذهبوا ويستمعوا، لن يتأخروا ويتواصلوا).".to_string(),
                    source_citation: grammar_citation("العطف على الفعل المضارع المنصوب والمجزوم"),
                });
                return true;
            }
        }
    }
    false
}

/// Checks unambiguous conditional `جواب الشرط` requiring `فـ` before `سوف` (`من يذاكر سوف ينجح` -> `فسوف`).
pub(crate) fn check_condition_fa_sawfa(
    text: &str,
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    i: usize,
    findings: &mut Vec<Finding>,
) -> bool {
    let curr = &tokens[i];
    if curr.plain != "سوف" {
        return false;
    }
    let prev = &tokens[i - 1];
    if matches!(prev.plain.as_str(), "ف" | "و") {
        return false;
    }
    let win_lo = i.saturating_sub(6);
    let mut saw_cond = false;
    for j in (win_lo..(i - 1)).rev() {
        let gap = &text[tokens[j].end..tokens[j + 1].start];
        if gap.contains(['.', '،', '؛', '؟', '!', '\n']) {
            break;
        }
        if matches!(
            tokens[j].plain.as_str(),
            "متى" | "أينما" | "مهما" | "أيان" | "حيثما"
        ) || (tokens[j].plain == "من"
            && tokens[j + 1].plain.starts_with('ي')
            && !tokens[j + 1].plain.ends_with("ون"))
        {
            saw_cond = true;
            break;
        }
    }
    if saw_cond {
        findings.push(Finding {
            span: idx.span_from_bytes(curr.start, curr.end),
            original: curr.raw.to_string(),
            suggestion: Some("فسوف".to_string()),
            rule_id: "GR.CONDITION.FA_SAWFA".to_string(),
            category: "grammar".to_string(),
            areta_tag: "XM".to_string(),
            arabigee_path: "Syntax > Condition > FaSawfa".to_string(),
            level: "L2".to_string(),
            severity: "warning".to_string(),
            origin: "deterministic_grammar".to_string(),
            confidence: 0.92,
            rule_title_ar: "اقتران جواب الشرط بالفاء مع (سوف)".to_string(),
            rule_explanation_ar: "يجب اقتران جواب الشرط بالفاء إذا كان مسبوقًا بالتسويف (سوف / سـ)، مثل: من يجتهد فسوف ينجح، لا: من يجتهد سوف ينجح.".to_string(),
            source_citation: grammar_citation("اقتران جواب الشرط بالفاء (بالتسويف)"),
        });
        return true;
    }
    false
}
