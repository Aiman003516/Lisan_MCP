//! Layer 4 Academy valency decisions & case-sensitive medial hamza before pronouns:
//! - `GR.VALENCY.HAYTHU_INNA`
//! - `GR.VALENCY.ATHARA_FI`
//! - `GR.VALENCY.AJABA_AN`
//! - `GR.VALENCY.TAKHARRAJA_FI`
//! - `GR.HAMZA.CASE_PRONOUN`

use std::collections::HashMap;

use crate::brain_a::TokenMorphTag;
use crate::db::LisanDb;
use crate::engine::Finding;
use crate::morph::{MorphAnalysis, MorphAnalyzer};
use crate::spans::OffsetIndex;

use super::{grammar_citation, strict_nom_sound_pl_or_dual, strip_wf_prefix, GrammarTok};

/// Check hamza-seat before attached pronouns (`رؤساؤكم`/`رؤساءكم`/`رؤسائكم`, `أبناؤنا`/`أبناءنا`/`أبنائنا`).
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
        chars.pop();
        chars.push(target_seat);
        let new_stem: String = chars.into_iter().collect();
        let candidate = format!("{new_stem}{enc}");

        let orig_an = morph.analyze(db, plain, 12);
        if orig_an
            .iter()
            .any(|a| a.pos == "noun" && a.case_tag.as_deref() == Some(expected_cas))
        {
            return None;
        }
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

/// Clean-room Damascus / Cairo Academy valency & syntax rules.
pub(crate) fn check_academy_valency(
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    i: usize,
    findings: &mut Vec<Finding>,
) -> bool {
    let prev = &tokens[i - 1];
    let curr = &tokens[i];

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
        return true;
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
            return true;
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
            return true;
        }
    }

    if curr.plain == "من"
        && matches!(
            strip_wf_prefix(&prev.plain),
            "تخرج" | "يتخرج" | "تخرجت" | "تخرجوا"
        )
        && tokens.iter().skip(i + 1).take(3).any(|nt| {
            let s = nt.plain.strip_prefix("ال").unwrap_or(&nt.plain);
            matches!(
                s,
                "جامعة" | "كلية" | "معهد" | "مدرسة" | "أكاديمية" | "جامعات" | "كليات"
                    | "معاهد" | "مدارس"
            )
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
        return true;
    }

    false
}

/// Case-sensitive medial hamza before attached pronouns (`رؤسائكم`/`رؤساءكم`/`رؤساؤكم`).
#[allow(clippy::too_many_arguments)]
pub(crate) fn check_hamza_case_pronoun(
    curr: &GrammarTok<'_>,
    idx: &OffsetIndex<'_>,
    is_prep: bool,
    is_inna: bool,
    brain_tag: Option<&TokenMorphTag>,
    db: &LisanDb,
    morph: &MorphAnalyzer,
    findings: &mut Vec<Finding>,
) -> bool {
    if curr.plain.chars().count() < 5
        || !(curr.plain.contains("اؤ") || curr.plain.contains("ائ") || curr.plain.contains("اء"))
    {
        return false;
    }
    let expected_opt: Option<(&str, f64, &str)> = if is_prep {
        Some(("g", 0.96, "explicit_prep"))
    } else if is_inna {
        Some(("a", 0.95, "explicit_inna"))
    } else {
        brain_tag.and_then(|t| {
            if t.pos == "noun" && matches!(t.cas.as_str(), "n" | "a" | "g") {
                Some((t.cas.as_str(), 0.86, "brain_a_case"))
            } else {
                None
            }
        })
    };
    let Some((exp_cas, conf, src_mode)) = expected_opt else {
        return false;
    };
    // Respect explicit author vocalization on the hamza seat when relying only on Brain A.
    let hamza_explicitly_vocalized = curr.raw.contains("ء\u{064e}")
        || curr.raw.contains("ء\u{064f}")
        || curr.raw.contains("ء\u{0650}")
        || curr.raw.contains("ؤ\u{064f}")
        || curr.raw.contains("ئ\u{0650}");
    if src_mode == "brain_a_case" && hamza_explicitly_vocalized {
        return false;
    }
    let Some((fix, cas_ar)) = hamza_case_pronoun_fix(&curr.plain, exp_cas, db, morph) else {
        return false;
    };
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
    true
}

/// Checks coordinated sound plural/dual agreement after a clear oblique (`...ين`) noun
/// preceded by a preposition or `إنّ` (e.g., `مع المهندسين والمخترعون` -> `والمخترعين`).
#[allow(clippy::too_many_arguments)]
pub(crate) fn check_coordinated_plural_case(
    text: &str,
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    i: usize,
    db: &LisanDb,
    morph: &MorphAnalyzer,
    cache: &mut HashMap<String, Vec<MorphAnalysis>>,
    findings: &mut Vec<Finding>,
) -> bool {
    if i < 2 {
        return false;
    }
    let curr = &tokens[i];
    let prev = &tokens[i - 1];
    let prev2 = &tokens[i - 2];
    if !curr.plain.starts_with('و') || curr.plain.chars().count() < 6 {
        return false;
    }
    if !(curr.plain.ends_with("ون") || curr.plain.ends_with("ان")) {
        return false;
    }
    // Require explicit preposition or `إنّ` before `prev` and `prev` ending in `ين`
    if !matches!(
        prev2.plain.as_str(),
        "في" | "من" | "إلى" | "على" | "عن" | "مع" | "بين" | "إن" | "أن" | "لكن" | "لعل" | "ليت"
    ) || !prev.plain.ends_with("ين")
        || !text[prev2.end..prev.start]
            .chars()
            .all(|c| c == ' ' || c == '\t')
    {
        return false;
    }
    let bare = &curr.plain['و'.len_utf8()..];
    let an_list = cache
        .entry(bare.to_string())
        .or_insert_with(|| morph.analyze(db, bare, 20));
    if let Some(suf) = strict_nom_sound_pl_or_dual(bare, an_list) {
        let stem = bare.strip_suffix(suf).unwrap();
        findings.push(Finding {
            span: idx.span_from_bytes(curr.start, curr.end),
            original: curr.raw.to_string(),
            suggestion: Some(format!("و{stem}ين")),
            rule_id: "GR.CONJ.COORD_PLURAL_CASE".to_string(),
            category: "grammar".to_string(),
            areta_tag: "XC".to_string(),
            arabigee_path: "Syntax > Coordination > SoundPluralDual".to_string(),
            level: "L2".to_string(),
            severity: "warning".to_string(),
            origin: "deterministic_grammar".to_string(),
            confidence: 0.92,
            rule_title_ar: "تبعية المعطوف لجمع المذكر السالم أو المثنى المجرور/المنصوب".to_string(),
            rule_explanation_ar: "المعطوف يتبع المعطوف عليه في الإعراب؛ وإذا كان المعطوف عليه مجرورًا أو منصوبًا بالياء وجب نصب أو جرّ المعطوف بالياء أيضًا.".to_string(),
            source_citation: grammar_citation("العطف على جمع المذكر السالم والمثنى"),
        });
        return true;
    }
    false
}
