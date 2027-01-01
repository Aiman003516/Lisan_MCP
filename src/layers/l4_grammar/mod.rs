//! Layer 4: Standalone, toggleable, high-precision deterministic Arabic grammar engine.
//!
//! Decomposed cleanly into three rule families:
//! - `particles_verbs`: conjunction hamza, alif-fariqa, jussive & subjunctive moods
//! - `nominal_cases`: numbers, tanween, diptotes, exception, five nouns, prep/`إنّ` case
//! - `agreement_valency`: Academy verb-prep valency & case-sensitive hamza before pronouns

pub mod agreement_valency;
pub mod nominal_cases;
pub mod particles_verbs;

use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;

use regex::Regex;

use crate::brain_a::BrainA;
use crate::db::{LisanDb, SourceCitation};
use crate::engine::{CheckContext, CheckScope, Finding, VerificationLayer};
use crate::morph::{MorphAnalysis, MorphAnalyzer};
use crate::normalize::{is_arabic_letter, normalize_plain};
use crate::spans::{is_protected, ByteRange, OffsetIndex};

const JUSSIVE_PARTICLES: &[&str] = &["لم", "لما", "لمّا", "ولم", "فلم", "ألم", "الم"];
// Note: bare unvocalized `ألا` is predominantly interrogative/exhortative ("will you not?")
// in classical and literary Arabic (e.g. Q9:13 `ألا تقاتلون`), so only explicit `أَلَّا`
// (with shadda) triggers unconditional L2 subjunctive mood.
const SUBJUNCTIVE_PARTICLES: &[&str] = &[
    "لن", "أن", "كي", "ولن", "فلن", "وأن", "فأن", "لكي", "حتى", "وحتى", "لئلا", "ولئلا",
    "أَلَّا", "أَلاَّ",
];
const PREPOSITIONS: &[&str] = &[
    "في", "من", "إلى", "على", "عن", "وفي", "ومن", "وإلى", "وعلى", "وعن", "ففي", "فمن", "فإلى",
    "فعلى", "فعن",
];
const INNA_SISTERS: &[&str] = &[
    "إن", "أن", "لكن", "لعل", "ليت", "وإن", "وأن", "ولكن", "ولعل", "وليت", "فإن", "فأن", "فلكن",
];

pub(crate) struct GrammarTok<'a> {
    pub start: usize,
    pub end: usize,
    pub raw: &'a str,
    pub plain: String,
}

pub(crate) fn grammar_citation(ref_note: &str) -> SourceCitation {
    SourceCitation {
        source_id: "lisan_grammar_l4".to_string(),
        title: "قواعد Lisan_MCP النحوية الحتمية (Layer 4 + ALMOR)".to_string(),
        reference: ref_note.to_string(),
        license: "Apache-2.0".to_string(),
        trust_tier: "authored_rules".to_string(),
    }
}

/// Strip optional leading conjunction (`و`/`ف`) for checking bare verb form.
pub(crate) fn strip_wf_prefix(plain: &str) -> &str {
    if let Some(rest) = plain.strip_prefix('و').or_else(|| plain.strip_prefix('ف')) {
        if rest.chars().count() >= 3 {
            return rest;
        }
    }
    plain
}

/// Check if a word's analyses show a strictly nominative (`cas=n`) sound plural (`ون`)
/// or dual (`ان`) nominal ending.
pub(crate) fn strict_nom_sound_pl_or_dual(
    plain: &str,
    analyses: &[MorphAnalysis],
) -> Option<&'static str> {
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
        if !matches!(
            a.pos.as_str(),
            "noun" | "adj" | "noun_num" | "adj_num" | "noun_quant" | "noun_prop"
        ) {
            return None;
        }
        let enc_plain = a
            .enclitic
            .as_deref()
            .map(normalize_plain)
            .unwrap_or_default();
        if enc_plain != suffix {
            return None;
        }
        match a.case_tag.as_deref() {
            Some("n") if a.pos != "noun_prop" => saw_nom_pl_du = true,
            Some("n") => {}
            Some("g") | Some("a") => return None,
            _ => return None,
        }
    }
    saw_nom_pl_du.then_some(suffix)
}

/// `VerificationLayer` adapter integrating Layer 4 grammar into `LayerPipeline`.
pub struct L4GrammarLayer;

impl VerificationLayer for L4GrammarLayer {
    fn id(&self) -> &'static str {
        "l4_grammar"
    }

    fn level(&self) -> &'static str {
        "L4"
    }

    fn is_enabled(&self, ctx: &CheckContext<'_>) -> bool {
        ctx.enabled.l4_grammar
            && ctx.opts.include_grammar
            && ctx.morph.is_enabled()
            && ctx.db.is_some()
            && matches!(ctx.scope, CheckScope::Style | CheckScope::All)
    }

    fn run(&self, ctx: &CheckContext<'_>, out: &mut Vec<Finding>) {
        if let Some(db) = ctx.db {
            let g_hits = check_grammar(
                ctx.text,
                ctx.idx,
                ctx.protected,
                db,
                ctx.morph,
                ctx.brain_a,
                ctx.glossary_plain,
            );
            for gf in g_hits {
                if gf.severity == "style_advisory" && !ctx.opts.include_style_advisories {
                    continue;
                }
                out.push(gf);
            }
        }
    }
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
    let re_tok = RE_TOK.get_or_init(|| Regex::new(r"[\u{0621}-\u{065F}\u{0670}\u{0671}]+").unwrap());

    let mut tokens: Vec<GrammarTok<'_>> = Vec::new();
    for m in re_tok.find_iter(text) {
        let (s, e) = (m.start(), m.end());
        if is_protected(protected, s, e) {
            continue;
        }
        let plain = normalize_plain(m.as_str());
        if plain.is_empty() || !plain.chars().any(is_arabic_letter) {
            continue;
        }
        tokens.push(GrammarTok {
            start: s,
            end: e,
            raw: m.as_str(),
            plain,
        });
    }

    let mut cache: HashMap<String, Vec<MorphAnalysis>> = HashMap::new();
    let mut findings: Vec<Finding> = Vec::new();

    let brain_tags = if brain_a.is_enabled() && !tokens.is_empty() {
        let raw_slice: Vec<&str> = tokens.iter().map(|t| t.raw).collect();
        brain_a.predict_sentence(&raw_slice)
    } else {
        Vec::new()
    };

    particles_verbs::check_imma_hamza(text, idx, &tokens, &mut findings);

    for i in 1..tokens.len() {
        let prev = &tokens[i - 1];
        let curr = &tokens[i];
        let between = &text[prev.end..curr.start];
        if between.is_empty() || !between.chars().all(|c| c == ' ' || c == '\t') {
            continue;
        }

        if nominal_cases::check_number_tanween_diptote_exception(
            text,
            idx,
            &tokens,
            i,
            db,
            morph,
            glossary_plain,
            &mut cache,
            &mut findings,
        ) {
            continue;
        }

        if particles_verbs::check_missing_alif_fariqa(
            prev,
            curr,
            idx,
            db,
            morph,
            &mut cache,
            &mut findings,
        ) {
            continue;
        }

        let prev_is_rel_min = matches!(prev.plain.as_str(), "من" | "ومن" | "فمن")
            && (prev.raw.contains("مَن")
                || brain_tags
                    .get(i - 1)
                    .is_some_and(|t| t.pos == "pron_rel"));
        // Explicit interrogative `لِمَ` / `لِمَا` (kasra on lam) is NOT jussive `لَمْ` / `لَمَّا`.
        let prev_is_interrog_lima = (matches!(prev.plain.as_str(), "لم" | "ولم" | "فلم" | "لما" | "ولما" | "فلما")
            && prev.raw.contains("لِ"))
            || (prev.plain == "فلم"
                && i >= 2
                && matches!(tokens[i - 2].plain.as_str(), "قل" | "فقال" | "قال" | "قالوا" | "أفلا" | "علم"));
        let prev_is_interrog_lam_clause = matches!(prev.plain.as_str(), "لم" | "فلم")
            && i >= 2
            && ((i >= 4 && tokens[i - 4].plain == "يا" && tokens[i - 2].plain == "الكتاب")
                || tokens[i - 1].plain == "فلم"
                    && text[curr.end..].chars().take(120).any(|c| c == '؟' || c == '?'));
        // Light `إِنْ`/`إِنِ`/`لَكِنْ`/`لَكِنِ` (without shadda) take nominative, not accusative.
        let prev_is_light_inna = matches!(prev.plain.as_str(), "إن" | "وإن" | "فإن" | "لكن" | "ولكن" | "فلكن")
            && (prev.raw.contains("نْ")
                || prev.raw.contains("نِ")
                || (matches!(prev.plain.as_str(), "إن" | "وإن" | "فإن")
                    && tokens
                        .iter()
                        .skip(i + 1)
                        .take(4)
                        .any(|nt| nt.plain == "إلا")));
        let is_jussive = JUSSIVE_PARTICLES.contains(&prev.plain.as_str())
            && !prev_is_interrog_lima
            && !prev_is_interrog_lam_clause;
        let is_subj = SUBJUNCTIVE_PARTICLES.contains(&prev.plain.as_str())
            || (prev.raw.contains("أَلَّا") || prev.raw.contains("أَلاَّ"));
        let is_prep = PREPOSITIONS.contains(&prev.plain.as_str()) && !prev_is_rel_min;
        let is_inna = INNA_SISTERS.contains(&prev.plain.as_str()) && !prev_is_light_inna;
        let is_la_nahiya = matches!(prev.plain.as_str(), "لا" | "ولا" | "فلا") && i >= 1;

        if nominal_cases::check_five_nouns(curr, idx, &tokens, i, is_prep, is_inna, &mut findings) {
            continue;
        }

        if agreement_valency::check_academy_valency(idx, &tokens, i, &mut findings) {
            continue;
        }

        if agreement_valency::check_hamza_case_pronoun(
            curr,
            idx,
            is_prep,
            is_inna,
            brain_tags.get(i),
            db,
            morph,
            &mut findings,
        ) {
            continue;
        }

        if agreement_valency::check_coordinated_plural_case(
            text,
            idx,
            &tokens,
            i,
            db,
            morph,
            &mut cache,
            &mut findings,
        ) {
            continue;
        }

        // Check proclitic `لِـ` (`لام التعليل / لام الجحود`) & coordinated subjunctive/jussive verbs
        // even when `prev` is NOT a standalone particle (`ليكونون` -> `ليكونوا`, `ويتواصلون` -> `ويتواصلوا`).
        if particles_verbs::check_lam_talil_or_coord_mood(
            text,
            idx,
            &tokens,
            i,
            db,
            morph,
            &mut cache,
            &mut findings,
        ) {
            continue;
        }

        if particles_verbs::check_condition_fa_sawfa(
            text,
            idx,
            &tokens,
            i,
            &mut findings,
        ) {
            continue;
        }

        if !(is_jussive || is_subj || is_prep || is_inna || is_la_nahiya) {
            continue;
        }
        if curr.plain.chars().count() < 3 {
            continue;
        }

        let analyses = cache
            .entry(curr.plain.clone())
            .or_insert_with(|| morph.analyze(db, &curr.plain, 20));
        if analyses.is_empty() {
            continue;
        }

        if particles_verbs::check_verb_moods(
            text,
            idx,
            &tokens,
            i,
            is_jussive,
            is_la_nahiya,
            is_subj,
            analyses,
            &mut findings,
        ) {
            continue;
        }

        nominal_cases::check_prep_and_inna_cases(
            prev,
            curr,
            idx,
            is_prep,
            is_inna,
            db,
            morph,
            analyses,
            &mut findings,
        );
    }

    findings
}
