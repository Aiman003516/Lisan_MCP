//! Layer 3 advisory checks:
//! - Static style rules, punctuation, spacing, and detached conjunction waw (`L3StyleRulesLayer`)
//! - Dialect register reclassification helpers (`DIALECT.REGISTER_DETECTED`, `DIALECT.GULF_FORM`)
//! - Wave 2 `FastText PCA-128d INT8` contextual paronym advisory (`STYLE.PARONYM_CONTEXT`)
//! - Wave 2 `arwiki verb_prep PMI` secondary tie-breaker under Academy overrides (`GR.VALENCY.ARWIKI_PMI_ADVISORY`)

use std::sync::{Arc, OnceLock};

use regex::Regex;

use crate::db::SourceCitation;
use crate::engine::{CheckContext, CheckScope, Finding, TokenItem, VerificationLayer};
use crate::layers::l1_ortho::toml_runner::CompiledRules;
use crate::layers::make_finding;
use crate::normalize::is_arabic_letter;
use crate::spans::is_protected;

/// Reclassifies strongly dialect-dominant unattested words as L3 style advisories.
/// Returns `true` if handled as dialect (even when style advisories are muted).
pub fn try_reclassify_dialect(
    ctx: &CheckContext<'_>,
    tok: &TokenItem<'_>,
    out: &mut Vec<Finding>,
) -> bool {
    let Some(db) = ctx.db else {
        return false;
    };
    if let Some(da) = db.is_dialect_dominant(&tok.plain) {
        if ctx.enabled.l3_advisory && ctx.opts.include_style_advisories {
            out.push(Finding {
                span: ctx.idx.span_from_bytes(tok.start, tok.end),
                original: tok.raw.to_string(),
                suggestion: None,
                rule_id: "DIALECT.REGISTER_DETECTED".to_string(),
                category: "style".to_string(),
                areta_tag: "ST".to_string(),
                arabigee_path: "Style > Register > Dialect".to_string(),
                level: "L3".to_string(),
                severity: "style_advisory".to_string(),
                origin: "camel_freq_register".to_string(),
                confidence: 0.85,
                rule_title_ar: "لفظ عامي/محكي محتمل (وليس خطأً مطبعياً بالضرورة)".to_string(),
                rule_explanation_ar: format!(
                    "تغلب هذه الصيغة في النصوص المحكية مقارنة بالفصحى (نسبة log(DA/MSA) = {:.2}، تكرار محكي = {}، فصيح = {}). إن كانت مقصودة في حوار الشخصيات فاتركها، وإن كان النص فصيحاً فاستبدلها بمقابلها الفصيح.",
                    da.da_msa_ratio, da.c_da, da.c_msa
                ),
                source_citation: SourceCitation {
                    source_id: "camel_freq_sa".to_string(),
                    title: "CAMeL Lab MSA/CA/DA Frequency Lists (CC-BY-SA-4.0)".to_string(),
                    reference: "data/packs/pack_camel_freq_sa.db#freq".to_string(),
                    license: "CC-BY-SA-4.0".to_string(),
                    trust_tier: "sharealike_pack".to_string(),
                },
            });
        }
        return true;
    }
    if let Some(gm) = db.lookup_gulf_form(&tok.plain) {
        if ctx.enabled.l3_advisory && ctx.opts.include_style_advisories {
            out.push(Finding {
                span: ctx.idx.span_from_bytes(tok.start, tok.end),
                original: tok.raw.to_string(),
                suggestion: None,
                rule_id: "DIALECT.GULF_FORM".to_string(),
                category: "style".to_string(),
                areta_tag: "ST".to_string(),
                arabigee_path: "Style > Register > GulfDialect".to_string(),
                level: "L3".to_string(),
                severity: "style_advisory".to_string(),
                origin: "calima_glf_01".to_string(),
                confidence: 0.8,
                rule_title_ar: "صيغة موثّقة في اللهجة الخليجية".to_string(),
                rule_explanation_ar: format!(
                    "رُصدت هذه الصيغة في معجم اللهجة الخليجية ({}{}). مقبولة داخل الحوار الشعبي وتُراجع فقط إن كان السياق فصحى خالصة.",
                    gm.diac,
                    gm.gloss
                        .as_deref()
                        .map(|g| format!(" — {g}"))
                        .unwrap_or_default()
                ),
                source_citation: SourceCitation {
                    source_id: "calima_glf_01".to_string(),
                    title: "CALIMA-GLF-01 Gulf Arabic Cache (CC-BY-4.0)".to_string(),
                    reference: "data/packs/pack_gulf_dialect.db#gulf_forms".to_string(),
                    license: "CC-BY-4.0".to_string(),
                    trust_tier: "core_permissive".to_string(),
                },
            });
        }
        return true;
    }
    false
}

/// Static style rules + punctuation/spacing/waw checks (executed before L4 grammar).
pub struct L3StyleRulesLayer {
    compiled: Arc<CompiledRules>,
}

impl L3StyleRulesLayer {
    pub fn new(compiled: Arc<CompiledRules>) -> Self {
        Self { compiled }
    }
}

impl VerificationLayer for L3StyleRulesLayer {
    fn id(&self) -> &'static str {
        "l3_style_rules"
    }

    fn level(&self) -> &'static str {
        "L1/L3"
    }

    fn is_enabled(&self, ctx: &CheckContext<'_>) -> bool {
        ctx.enabled.l1_ortho && matches!(ctx.scope, CheckScope::Style | CheckScope::All)
    }

    fn run(&self, ctx: &CheckContext<'_>, out: &mut Vec<Finding>) {
        self.compiled.run_style_rules(ctx, out);
        check_punctuation_and_waw(&self.compiled, ctx, out);
    }
}

/// Contextual statistical advisories (FastText paronyms + arwiki verb-prep PMI).
pub struct L3AdvisoryLayer;

impl VerificationLayer for L3AdvisoryLayer {
    fn id(&self) -> &'static str {
        "l3_advisory"
    }

    fn level(&self) -> &'static str {
        "L3"
    }

    fn is_enabled(&self, ctx: &CheckContext<'_>) -> bool {
        ctx.enabled.l3_advisory
            && ctx.opts.include_style_advisories
            && matches!(ctx.scope, CheckScope::Style | CheckScope::All)
            && (ctx.fasttext.is_enabled() || ctx.db.is_some_and(|d| d.has_arwiki_pack()))
    }

    fn run(&self, ctx: &CheckContext<'_>, out: &mut Vec<Finding>) {
        let style_toks = ctx.tokens;
        if ctx.fasttext.is_enabled() {
            let plains: Vec<&str> = style_toks.iter().map(|t| t.plain.as_str()).collect();
            for (idx_t, tok) in style_toks.iter().enumerate() {
                let win_lo = idx_t.saturating_sub(4);
                let win_hi = (idx_t + 5).min(plains.len());
                let win_ctx = &plains[win_lo..win_hi];
                if let Some(adv) = ctx.fasttext.check_paronym(&tok.plain, win_ctx) {
                    // Fuse optional Layer 5 corroborating signals (`arwiki bigrams` + `ConceptNet`)
                    let mut corroborations: Vec<String> = Vec::new();
                    let mut boost = 0.0f64;
                    if let Some(db) = ctx.db {
                        if db.has_arwiki_pack() {
                            if idx_t > 0 {
                                let prev_p = &style_toks[idx_t - 1].plain;
                                let bg_alt = db.query_arwiki_bigram(prev_p, &adv.suggested);
                                let bg_orig = db.query_arwiki_bigram(prev_p, &tok.plain);
                                if let Some(ba) = bg_alt {
                                    if ba.count >= 40
                                        && bg_orig.as_ref().is_none_or(|bo| ba.count > bo.count * 3)
                                    {
                                        corroborations.push(format!(
                                            "arwiki bigram «{prev_p} {}» (تكرار={}، PMI={:.2})",
                                            adv.suggested, ba.count, ba.pmi
                                        ));
                                        boost += 0.06;
                                    }
                                }
                            }
                            if let Some(nt) = style_toks.get(idx_t + 1) {
                                let bg_alt = db.query_arwiki_bigram(&adv.suggested, &nt.plain);
                                let bg_orig = db.query_arwiki_bigram(&tok.plain, &nt.plain);
                                if let Some(ba) = bg_alt {
                                    if ba.count >= 40
                                        && bg_orig.as_ref().is_none_or(|bo| ba.count > bo.count * 3)
                                    {
                                        corroborations.push(format!(
                                            "arwiki bigram «{} {}» (تكرار={}، PMI={:.2})",
                                            adv.suggested, nt.plain, ba.count, ba.pmi
                                        ));
                                        boost += 0.06;
                                    }
                                }
                            }
                        }
                        if db.has_conceptnet_pack() {
                            let rels = db.query_conceptnet_relations(&adv.suggested, 15);
                            if rels.iter().any(|r| win_ctx.contains(&r.term.as_str())) {
                                corroborations.push("تطابق دلالي في ConceptNet".to_string());
                                boost += 0.05;
                            }
                        }
                    }
                    let extra_note = if corroborations.is_empty() {
                        String::new()
                    } else {
                        format!(" [تأكيد إضافي: {}]", corroborations.join(" + "))
                    };
                    out.push(Finding {
                        span: ctx.idx.span_from_bytes(tok.start, tok.end),
                        original: tok.raw.to_string(),
                        suggestion: Some(adv.suggested.clone()),
                        rule_id: "STYLE.PARONYM_CONTEXT".to_string(),
                        category: "style".to_string(),
                        areta_tag: "SW".to_string(),
                        arabigee_path: "Style > Lexical > ParonymContext".to_string(),
                        level: "L3".to_string(),
                        severity: "style_advisory".to_string(),
                        origin: if corroborations.is_empty() {
                            "fasttext_pca128_int8".to_string()
                        } else {
                            "fasttext+arwiki+conceptnet".to_string()
                        },
                        confidence: (0.78 + boost).min(0.91),
                        rule_title_ar: "اشتباه محتمل بين لفظين متقاربين في الرسم".to_string(),
                        rule_explanation_ar: format!(
                            "{} — يشير السياق المحيط بقوة أكبر إلى ({}) مقارنة بـ ({}) (تشابه={:.3} مقابل {:.3}).{extra_note} يُراجع يدوياً.",
                            adv.note_ar, adv.suggested, tok.plain, adv.alt_sim, adv.orig_sim
                        ),
                        source_citation: SourceCitation {
                            source_id: if corroborations.is_empty() {
                                "fasttext_ar_150k_128d_int8".to_string()
                            } else {
                                "fasttext_ar_150k_128d_int8+arwiki_pmi_sa".to_string()
                            },
                            title: "FastText cc.ar.300 PCA-128d INT8 + Layer 5 Fusion (CC-BY-SA)".to_string(),
                            reference: "data/models/fasttext_w2/fasttext_ar_150k_128d_int8.bin".to_string(),
                            license: "CC-BY-SA-3.0 / CC-BY-SA-4.0".to_string(),
                            trust_tier: "sharealike_pack".to_string(),
                        },
                    });
                } else if let Some(db) = ctx.db {
                    // Fallback: strong `arwiki` bigram signal for paronym pairs even if FastText margin was tight
                    if db.has_arwiki_pack() {
                        if let Some((alt, note_ar)) =
                            crate::fasttext::FastText::paronym_candidate(&tok.plain)
                        {
                            if let Some(nt) = style_toks.get(idx_t + 1) {
                                if let Some(ba) = db.query_arwiki_bigram(alt, &nt.plain) {
                                    if ba.count >= 80
                                        && ba.pmi >= 3.5
                                        && db.query_arwiki_bigram(&tok.plain, &nt.plain).is_none()
                                    {
                                        out.push(Finding {
                                            span: ctx.idx.span_from_bytes(tok.start, tok.end),
                                            original: tok.raw.to_string(),
                                            suggestion: Some(alt.to_string()),
                                            rule_id: "STYLE.ARWIKI_BIGRAM_ADVISORY".to_string(),
                                            category: "style".to_string(),
                                            areta_tag: "SW".to_string(),
                                            arabigee_path: "Style > Collocation > ArwikiBigram".to_string(),
                                            level: "L3".to_string(),
                                            severity: "style_advisory".to_string(),
                                            origin: "arwiki_bigram_sa".to_string(),
                                            confidence: 0.76,
                                            rule_title_ar: "تنبيه تلازم لفظي شاذ (إحصائي من ويكيبيديا العربية)".to_string(),
                                            rule_explanation_ar: format!(
                                                "{note_ar} — التركيب ({alt} {}) شائع جداً (تكرار={}، PMI={:.2}) بينما ({} {}) غير مسجّل. يُراجع حسب المعنى.",
                                                nt.plain, ba.count, ba.pmi, tok.plain, nt.plain
                                            ),
                                            source_citation: SourceCitation {
                                                source_id: "arwiki_pmi_titles_sa".to_string(),
                                                title: "Arabic Wikipedia Bigram Collocations (CC-BY-SA-4.0)".to_string(),
                                                reference: "data/packs/pack_arwiki_pmi_sa.db#bigrams".to_string(),
                                                license: "CC-BY-SA-4.0".to_string(),
                                                trust_tier: "sharealike_pack".to_string(),
                                            },
                                        });
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        if let Some(db) = ctx.db {
            if db.has_arwiki_pack() && ctx.morph.is_enabled() {
                const ACADEMY_OVERRIDDEN: &[&str] = &[
                    "أثر", "يؤثر", "تؤثر", "أثرت", "أثروا", "أجاب", "يجيب", "تجيب", "أجابوا",
                    "تخرج", "يتخرج", "تخرجت", "تخرجوا",
                ];
                for idx_t in 1..style_toks.len() {
                    let prev = &style_toks[idx_t - 1];
                    let curr = &style_toks[idx_t];
                    if !matches!(curr.plain.as_str(), "في" | "من" | "على" | "عن" | "إلى") {
                        continue;
                    }
                    if !ctx.text[prev.end..curr.start]
                        .chars()
                        .all(|c| c == ' ' || c == '\t')
                    {
                        continue;
                    }
                    if ACADEMY_OVERRIDDEN.contains(&prev.plain.as_str()) {
                        continue;
                    }
                    let van = ctx.morph.analyze(db, &prev.plain, 6);
                    if van.is_empty() || !van.iter().all(|a| a.pos == "verb") {
                        continue;
                    }
                    let top = db.top_arwiki_verb_preps(&prev.plain, 2);
                    if let Some(best) = top.first() {
                        if best.prep != curr.plain && best.count >= 120 && best.pmi >= 3.0 {
                            let obs = db.query_arwiki_verb_prep(&prev.plain, &curr.plain);
                            let obs_weak =
                                obs.as_ref().is_none_or(|o| o.pmi <= -0.5 && o.count < 25);
                            if obs_weak {
                                out.push(Finding {
                                    span: ctx.idx.span_from_bytes(curr.start, curr.end),
                                    original: curr.raw.to_string(),
                                    suggestion: Some(best.prep.clone()),
                                    rule_id: "GR.VALENCY.ARWIKI_PMI_ADVISORY".to_string(),
                                    category: "grammar".to_string(),
                                    areta_tag: "XP".to_string(),
                                    arabigee_path: "Syntax > Valency > StatisticalPMI".to_string(),
                                    level: "L3".to_string(),
                                    severity: "style_advisory".to_string(),
                                    origin: "arwiki_pmi_sa".to_string(),
                                    confidence: 0.72,
                                    rule_title_ar: "تنبيه تعدية فعل بحرف جر (إحصائي من ويكيبيديا العربية)".to_string(),
                                    rule_explanation_ar: format!(
                                        "غالب استعمال الفعل ({}) في العربية الفصحى المعاصرة يتعدّى بحرف الجر ({}) (تكرار={}، PMI={:.2})، بينما ({}) نادر أو ضعيف الارتباط به. يُراجع حسب المعنى المقصود.",
                                        prev.plain, best.prep, best.count, best.pmi, curr.plain
                                    ),
                                    source_citation: SourceCitation {
                                        source_id: "arwiki_pmi_titles_sa".to_string(),
                                        title: "Arabic Wikipedia Verb-Prep PMI (CC-BY-SA-4.0)".to_string(),
                                        reference: "data/packs/pack_arwiki_pmi_sa.db#verb_prep".to_string(),
                                        license: "CC-BY-SA-4.0".to_string(),
                                        trust_tier: "sharealike_pack".to_string(),
                                    },
                                });
                            }
                        }
                    }
                }
            }
        }
    }
}

fn check_punctuation_and_waw(
    compiled: &CompiledRules,
    ctx: &CheckContext<'_>,
    findings: &mut Vec<Finding>,
) {
    let text = ctx.text;
    let idx = ctx.idx;
    let protected = ctx.protected;

    // 1) ASCII , ; ? adjacent to Arabic characters
    if let Some(rule) = compiled.rules_by_id.get("PC.SCRIPT_MISMATCH") {
        for (b_idx, ch) in text.char_indices() {
            let replacement = match ch {
                ',' => "،",
                ';' => "؛",
                '?' => "؟",
                _ => continue,
            };
            let end = b_idx + ch.len_utf8();
            if is_protected(protected, b_idx, end) {
                continue;
            }
            let prev_ar = text[..b_idx]
                .chars()
                .rev()
                .find(|c| !c.is_whitespace())
                .is_some_and(is_arabic_letter);
            let next_digit = text[end..].chars().next().is_some_and(|c| c.is_ascii_digit());
            let prev_digit = text[..b_idx]
                .chars()
                .next_back()
                .is_some_and(|c| c.is_ascii_digit());
            if prev_ar && !(ch == ',' && prev_digit && next_digit) {
                findings.push(make_finding(
                    rule,
                    idx.span_from_bytes(b_idx, end),
                    ch.to_string(),
                    Some(replacement.to_string()),
                    0.99,
                ));
            }
        }
    }

    // 2) Space before Arabic/common punctuation
    static RE_SPACE_PUNCT: OnceLock<Regex> = OnceLock::new();
    let re_sp = RE_SPACE_PUNCT.get_or_init(|| Regex::new(r"[ \t]+([،؛:.؟!])").unwrap());
    if let Some(rule) = compiled.rules_by_id.get("PC.SPACE_BEFORE_PUNCT") {
        for caps in re_sp.captures_iter(text) {
            let whole = caps.get(0).unwrap();
            let punct = caps.get(1).unwrap();
            if is_protected(protected, whole.start(), whole.end()) {
                continue;
            }
            let prev_ar = text[..whole.start()]
                .chars()
                .next_back()
                .is_some_and(|c| is_arabic_letter(c) || c == '»' || c == ')');
            if prev_ar {
                findings.push(make_finding(
                    rule,
                    idx.span_from_bytes(whole.start(), whole.end()),
                    whole.as_str().to_string(),
                    Some(punct.as_str().to_string()),
                    0.99,
                ));
            }
        }
    }

    // 3) Duplicate Arabic comma / semicolon
    static RE_DUP_PUNCT: OnceLock<Regex> = OnceLock::new();
    let re_dup = RE_DUP_PUNCT.get_or_init(|| Regex::new(r"(،{2,}|؛{2,})").unwrap());
    if let Some(rule) = compiled.rules_by_id.get("PC.DUPLICATE_MARK") {
        for m in re_dup.find_iter(text) {
            if is_protected(protected, m.start(), m.end()) {
                continue;
            }
            let first = m.as_str().chars().next().unwrap().to_string();
            findings.push(make_finding(
                rule,
                idx.span_from_bytes(m.start(), m.end()),
                m.as_str().to_string(),
                Some(first),
                0.95,
            ));
        }
    }

    // 4) Detached conjunction waw followed by Arabic word (preserving harakat; skip Latin like `و API`)
    static RE_WAW: OnceLock<Regex> = OnceLock::new();
    let re_waw = RE_WAW.get_or_init(|| {
        Regex::new(r"(?:^|[\s،؛:.!؟«])(و[ \t]+([\u{0621}-\u{064A}][\u{0621}-\u{065F}\u{0670}]*))")
            .unwrap()
    });
    if let Some(rule) = compiled.rules_by_id.get("SP.WAW.DETACHED") {
        for caps in re_waw.captures_iter(text) {
            let whole = caps.get(1).unwrap();
            let next_word = caps.get(2).unwrap().as_str();
            if is_protected(protected, whole.start(), whole.end()) {
                continue;
            }
            findings.push(make_finding(
                rule,
                idx.span_from_bytes(whole.start(), whole.end()),
                whole.as_str().to_string(),
                Some(format!("و{next_word}")),
                0.99,
            ));
        }
    }
}
