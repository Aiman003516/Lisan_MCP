//! Layer 4 nominal case, number agreement, tanween, diptote, and exception rules:
//! - `GR.NUM.ALF_PLURAL` / `GR.NUM.TAMYIZ_11_99` / `GR.NUM.3_10_GENITIVE` / `GR.NUM.HUNDRED_THOUSAND_GENITIVE`
//! - `GR.TANWEEN.KANA_LAYSA` / `GR.DIPTOTE.TANWEEN_ERROR` / `GR.EXCEPTION.ILLA_PLURAL_ACC`
//! - `GR.FIVE_NOUNS.CASE` / `GR.PREP.PLURAL_DUAL_CASE` / `GR.PREP.MISSING_HAMZA_NOUN` / `GR.INNA.PLURAL_CASE`

use std::collections::{HashMap, HashSet};

use crate::db::LisanDb;
use crate::engine::Finding;
use crate::morph::{MorphAnalysis, MorphAnalyzer};
use crate::normalize::normalize_plain;
use crate::spans::OffsetIndex;

use super::{grammar_citation, strict_nom_sound_pl_or_dual, strip_wf_prefix, GrammarTok};

const NEGATION_PARTICLES: &[&str] = &[
    "لم", "لا", "ما", "ليس", "ليست", "لن", "هل", "ولم", "ولا", "وما", "وليس", "ولن", "فلم", "فلا",
    "من", "ومن", "فمن", "إن", "وإن", "فإن",
];
const UNMISTAKABLE_DIPTOTES: &[&str] = &[
    "مساجد", "مصابيح", "مدارس", "مصانع", "مفاتيح", "عصافير", "مخاطر", "ظواهر", "مناهج",
    "مبادئ", "مشاعر", "موارد", "معابد", "كنائس", "حدائق", "رسائل", "وثائق", "جرائد",
    "شوارع", "مناطق", "مواقف", "منازل", "مقاعد", "ملابس", "وسائل", "جوانب", "معالم",
    "دواجن", "مصادر", "عناصر", "مراحل", "عوامل", "نتائج", "قوانين", "تقارير", "تفاصيل",
    "معايير", "مشاريع", "أساليب", "تقاليد", "قواعد", "فوائد", "عواقب", "مناهج", "مصاعب",
    "أفضل", "أكبر", "أصغر", "أكثر", "أقل", "أجمل", "أطول", "أقصر", "أهم", "أسوأ",
    "أعظم", "أعلى", "أدنى", "صحراء", "بيضاء", "سوداء", "حمراء", "خضراء", "زرقاء",
    "صفراء", "أخضر", "أحمر", "أبيض", "أسود", "أزرق", "أصفر", "علماء", "فقراء",
    "أغنياء", "شعراء", "وزراء", "أصدقاء", "رؤساء", "أطباء", "خبراء", "سفراء", "أمراء",
    "حكماء", "شهداء", "عظماء",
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

/// Runs rules 4, 4b, 4c, 4d, 4e, and 4f for token `i`. Returns `true` if a finding fired.
#[allow(clippy::too_many_arguments)]
pub(crate) fn check_number_tanween_diptote_exception(
    text: &str,
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    i: usize,
    db: &LisanDb,
    morph: &MorphAnalyzer,
    glossary_plain: &HashSet<String>,
    cache: &mut HashMap<String, Vec<MorphAnalysis>>,
    findings: &mut Vec<Finding>,
) -> bool {
    let prev = &tokens[i - 1];
    let curr = &tokens[i];

    // Rule 4: `3–10` + `ألف` -> `آلاف`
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
        return true;
    }

    // Rule 4b: `20..90` (or `11..19`) + singular indefinite consonant-ending noun missing `ـًا`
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
        let has_tanween_fath = curr.raw.contains('\u{064b}');
        let already_acc_alef = matches!(last_c, 'ا' | 'ة' | 'ى' | 'ء' | 'ي');
        if !has_tanween_fath && !already_acc_alef && !curr.plain.starts_with("ال") {
            let an_list = cache
                .entry(curr.plain.clone())
                .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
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
                return true;
            }
        }
    }

    // Rule 4c: `مئة/مائة/ألف/مليون/مليار` (or standalone `3–10`) + noun with erroneous `ـًا`
    if !prev_is_11_99
        && (NUM_HUNDREDS_THOUSANDS.contains(&prev.plain.as_str())
            || NUM_3_TO_10.contains(&prev.plain.as_str()))
        && (curr.raw.contains('\u{064b}')
            || (curr.plain.ends_with('ا') && curr.raw.ends_with('\u{064b}')))
        && curr.plain.chars().count() >= 3
        && !curr.plain.starts_with("ال")
    {
        let an_list = cache
            .entry(curr.plain.clone())
            .or_insert_with(|| morph.analyze(db, &curr.plain, 12));
        if an_list
            .iter()
            .any(|a| matches!(a.pos.as_str(), "noun" | "adj"))
        {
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
                return true;
            }
        }
    }

    // Rule 4d: Missing accusative tanween `ـًا` on indefinite predicate of `كان/ليس/يبدو/صار/أصبح`
    if curr.plain.chars().count() >= 3
        && !curr.raw.contains(['\u{064b}', '\u{064c}', '\u{064d}'])
        && !curr.plain.starts_with("ال")
        && !NO_TANWEEN_SKIP.contains(&curr.plain.as_str())
        && !glossary_plain.contains(&curr.plain)
    {
        let last_c = curr.plain.chars().last().unwrap_or(' ');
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
                "هذا" | "هذه" | "ذلك" | "تلك" | "الأمر" | "الموضوع" | "الشيء" | "الشخص"
                    | "الوقت" | "المكان" | "الجو" | "الطريق" | "البيت" | "الحال" | "الوضع"
                    | "القرار" | "السؤال" | "الجواب" | "هو" | "هي" | "أنا" | "أنت" | "نحن"
                    | "هم" | "كل"
            )
            && text[tokens[i - 2].end..prev.start]
                .chars()
                .all(|c| c == ' ' || c == '\t');
        let next_blocks_tanween = tokens.get(i + 1).is_some_and(|nt| {
            let gap = &text[curr.end..nt.start];
            if !gap.chars().all(|c| c == ' ' || c == '\t') {
                return false;
            }
            nt.plain.starts_with("ال")
                || (!nt.plain.starts_with('ل')
                    && !nt.plain.starts_with('ب')
                    && !matches!(
                        nt.plain.as_str(),
                        "جدًا" | "جدا" | "في" | "من" | "على" | "عن" | "إلى" | "مع" | "أن" | "إن"
                            | "أو" | "و" | "بل" | "لكن" | "حتى" | "إذا" | "عندما" | "حين"
                            | "لأن" | "فقط" | "تمامًا" | "حقًا" | "فعلًا" | "قليلًا" | "كثيرًا"
                            | "دائمًا" | "أبدًا" | "أيضًا" | "كما" | "الذي" | "التي"
                    ))
        });
        if allow_end && (prev_is_kana || prev2_is_kana) && !next_blocks_tanween {
            let an_list = cache
                .entry(curr.plain.clone())
                .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
            let has_blocking_proclitic = an_list.iter().any(|a| {
                a.proclitic
                    .as_deref()
                    .is_some_and(|p| p.contains(['ب', 'ل', 'ك', 'أ']))
            });
            let is_pure_sg_indef = !has_blocking_proclitic
                && !an_list.is_empty()
                && an_list.iter().all(|a| {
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
                return true;
            }
        }
    }

    // Rule 4e: Explicit tanween OR bare accusative alef (`وسائلا`, `أخضرا`, `معالما`) on unmistakable diptotes (`الممنوع من الصرف`)
    let dip_core = strip_wf_prefix(&curr.plain);
    let dip_stem_alef = if !curr.raw.contains(['\u{064b}', '\u{064c}', '\u{064d}'])
        && dip_core.ends_with('ا')
        && dip_core.chars().count() >= 5
    {
        dip_core.strip_suffix('ا')
    } else {
        None
    };
    let is_bare_alef_diptote = dip_stem_alef.is_some_and(|s| UNMISTAKABLE_DIPTOTES.contains(&s));
    let is_tanween_diptote = curr.raw.contains(['\u{064b}', '\u{064c}', '\u{064d}'])
        && !dip_core.starts_with("ال")
        && UNMISTAKABLE_DIPTOTES.contains(&dip_core);
    if is_tanween_diptote || is_bare_alef_diptote {
        let fixed = if is_bare_alef_diptote {
            let trimmed = curr.raw.trim_end_matches(['ا', '\u{064b}']);
            format!("{trimmed}\u{064e}")
        } else {
            let haraka = if curr.raw.contains('\u{064c}') {
                "\u{064f}"
            } else {
                "\u{064e}"
            };
            let base = curr
                .raw
                .trim_end_matches(['\u{064b}', '\u{064c}', '\u{064d}', 'ا']);
            format!("{base}{haraka}")
        };
        findings.push(Finding {
            span: idx.span_from_bytes(curr.start, curr.end),
            original: curr.raw.to_string(),
            suggestion: Some(fixed),
            rule_id: "GR.DIPTOTE.TANWEEN_ERROR".to_string(),
            category: "grammar".to_string(),
            areta_tag: "XC".to_string(),
            arabigee_path: "Syntax > Case > Diptote > ErroneousTanween".to_string(),
            level: "L2".to_string(),
            severity: "warning".to_string(),
            origin: "deterministic_grammar".to_string(),
            confidence: 0.96,
            rule_title_ar: "عدم تنوين الممنوع من الصرف".to_string(),
            rule_explanation_ar: format!(
                "الكلمة ({}) ممنوعة من الصرف (صيغة منتهى الجموع أو أفعل التفضيل أو الألوان أو فعلاء أو فُعلاء)، فلا تُنوَّن ولا تلحقها ألف تنوين النصب.",
                dip_stem_alef.unwrap_or(dip_core)
            ),
            source_citation: grammar_citation("الممنوع من الصرف — منع التنوين والجرّ بالفتحة"),
        });
        return true;
    }

    // Rule 4e2: `التوكيد المعنوي` (`كلاهما` / `كلتاهما` <-> `كليهما` / `كلتيهما`) agreeing with preceding dual noun
    if matches!(
        curr.plain.as_str(),
        "كلاهما" | "كلتاهما" | "كليهما" | "كلتيهما"
    ) && prev.plain.chars().count() >= 5
    {
        let prev_is_obl_du = prev.plain.ends_with("ين") && !prev.plain.ends_with("ون");
        let prev_is_nom_du = prev.plain.ends_with("ان");
        let prev_an = cache
            .entry(prev.plain.clone())
            .or_insert_with(|| morph.analyze(db, &prev.plain, 12));
        let is_dual_noun = prev_an
            .iter()
            .any(|a| matches!(a.pos.as_str(), "noun" | "adj") && a.number_cat.as_deref() == Some("d"));
        if is_dual_noun {
            let fix_opt = match (curr.plain.as_str(), prev_is_obl_du, prev_is_nom_du) {
                ("كلاهما", true, false) => Some("كليهما"),
                ("كلتاهما", true, false) => Some("كلتيهما"),
                ("كليهما", false, true) => Some("كلاهما"),
                ("كلتيهما", false, true) => Some("كلتاهما"),
                _ => None,
            };
            if let Some(fix) = fix_opt {
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(fix.to_string()),
                    rule_id: "GR.TAWKID.KILA_CASE".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XC".to_string(),
                    arabigee_path: "Syntax > Emphasis > KilaAgreement".to_string(),
                    level: "L2".to_string(),
                    severity: "warning".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.94,
                    rule_title_ar: "مطابقة التوكيد المعنوي (كلاهما/كليهما) لإعراب المؤكَّد".to_string(),
                    rule_explanation_ar: format!(
                        "يتبع التوكيد المعنوي (كلا/كلتا) ما قبله في الإعراب؛ والصواب هنا ({fix}) لا ({}).",
                        curr.raw
                    ),
                    source_citation: grammar_citation("التوكيد المعنوي — إعراب كلا وكلتا الملحق بالمثنى"),
                });
                return true;
            }
        }
    }

    // Rule 4e3: `كان وأخواتها` + definite nominative subject + sound plural/dual predicate (`كان المهندسون حاضرون` -> `حاضرين`)
    if i >= 2
        && matches!(
            tokens[i - 2].plain.as_str(),
            "كان" | "كانت" | "أصبح" | "أصبحت" | "صار" | "صارت" | "ظل" | "ظلت" | "ليس" | "ليست" | "أمسى" | "بات"
        )
        && prev.plain.starts_with("ال")
        && !curr.plain.starts_with("ال")
        && curr.plain.chars().count() >= 5
        && text[tokens[i - 2].end..prev.start].chars().all(|c| c == ' ' || c == '\t')
    {
        let an_list = cache
            .entry(curr.plain.clone())
            .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
        if let Some(suf) = strict_nom_sound_pl_or_dual(&curr.plain, an_list) {
            let base = curr.plain.strip_suffix(suf).unwrap();
            findings.push(Finding {
                span: idx.span_from_bytes(curr.start, curr.end),
                original: curr.raw.to_string(),
                suggestion: Some(format!("{base}ين")),
                rule_id: "GR.KANA.PLURAL_DUAL_PRED".to_string(),
                category: "grammar".to_string(),
                areta_tag: "XC".to_string(),
                arabigee_path: "Syntax > Case > KanaPredicate > SoundPluralDual".to_string(),
                level: "L2".to_string(),
                severity: "warning".to_string(),
                origin: "deterministic_grammar".to_string(),
                confidence: 0.93,
                rule_title_ar: "نصب خبر (كان) وأخواتها بالياء في الجمع المذكر والمثنى".to_string(),
                rule_explanation_ar: "خبر (كان وأخواتها) منصوب دائمًا، وعلامة نصبه الياء في جمع المذكر السالم والمثنى (مثل: كان المهندسون حاضرين).".to_string(),
                source_citation: grammar_citation("نواسخ الجملة الاسمية — نصب خبر كان بالياء"),
            });
            return true;
        }
    }

    // Rule 4f: Affirmative exception (`إلا`) + strictly nominative sound plural/dual (`ون`/`ان` -> `ين`)
    if prev.plain == "إلا" && curr.plain.chars().count() >= 5 {
        let win_lo = i.saturating_sub(9);
        let has_neg = tokens[win_lo..(i - 1)]
            .iter()
            .any(|t| NEGATION_PARTICLES.contains(&t.plain.as_str()));
        if !has_neg {
            let an_list = cache
                .entry(curr.plain.clone())
                .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
            if let Some(suf) = strict_nom_sound_pl_or_dual(&curr.plain, an_list) {
                let base = curr.plain.strip_suffix(suf).unwrap();
                findings.push(Finding {
                    span: idx.span_from_bytes(curr.start, curr.end),
                    original: curr.raw.to_string(),
                    suggestion: Some(format!("{base}ين")),
                    rule_id: "GR.EXCEPTION.ILLA_PLURAL_ACC".to_string(),
                    category: "grammar".to_string(),
                    areta_tag: "XC".to_string(),
                    arabigee_path: "Syntax > Exception > IllaAccusative".to_string(),
                    level: "L2".to_string(),
                    severity: "warning".to_string(),
                    origin: "deterministic_grammar".to_string(),
                    confidence: 0.94,
                    rule_title_ar: "نصب المستثنى بـ (إلا) في الكلام التام المثبت".to_string(),
                    rule_explanation_ar: "المستثنى بـ (إلا) في الجملة التامة المثبتة واجب النصب، وعلامة نصبه الياء في جمع المذكر السالم والمثنى (مثل: حضر المهندسون إلا المشرفين).".to_string(),
                    source_citation: grammar_citation("الاستثناء بـ (إلا) — واجب النصب في التام المثبت"),
                });
                return true;
            }
        }
    }

    false
}

/// Rule 6b: Unambiguous Five Nouns (`ذو/ذا/ذي`, `أبو/أبا`, `أخو/أخا`) after explicit prep or `إنّ`.
pub(crate) fn check_five_nouns(
    curr: &GrammarTok<'_>,
    idx: &OffsetIndex<'_>,
    tokens: &[GrammarTok<'_>],
    i: usize,
    is_prep: bool,
    is_inna: bool,
    findings: &mut Vec<Finding>,
) -> bool {
    // Guard against interrogative `مَن ذَا الَّذِي` ("who is it that..."), e.g. Q2:245/255.
    let prev = &tokens[i - 1];
    let next_is_rel = tokens
        .get(i + 1)
        .is_some_and(|nt| matches!(nt.plain.as_str(), "الذي" | "التي" | "الذين"));
    if matches!(prev.plain.as_str(), "من" | "ومن" | "فمن")
        && curr.plain == "ذا"
        && (next_is_rel || prev.raw.contains("مَن"))
    {
        return false;
    }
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
        return true;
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
        return true;
    }
    false
}

/// Rules 5 & 6: Preposition & `إنّ` sisters + strictly nominative sound plural/dual (`ون`/`ان` -> `ين`),
/// plus contextual missing-hamza noun check after explicit prepositions (`عن اهلك` -> `عن أهلك`).
#[allow(clippy::too_many_arguments)]
pub(crate) fn check_prep_and_inna_cases(
    prev: &GrammarTok<'_>,
    curr: &GrammarTok<'_>,
    idx: &OffsetIndex<'_>,
    is_prep: bool,
    is_inna: bool,
    db: &LisanDb,
    morph: &MorphAnalyzer,
    analyses: &[MorphAnalysis],
    findings: &mut Vec<Finding>,
) {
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
            return;
        }
        if matches!(
            prev.plain.as_str(),
            "في" | "إلى" | "على" | "عن" | "وفي" | "وإلى" | "وعلى" | "وعن" | "ففي" | "فإلى"
                | "فعلى" | "فعن"
        ) {
            if let Some(rest) = curr.plain.strip_prefix('ا') {
                if !curr.plain.starts_with("ال") && analyses.iter().all(|a| a.pos == "verb") {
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
                        return;
                    }
                }
            }
        }
    }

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
