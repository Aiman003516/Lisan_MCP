//! Layer 1/2 proper-noun initial-hamza check (Wikidata CC0-1.0 + ALMOR guard)
//! and OOV spellchecking against attested `surface_forms`, `ALMOR`, Wikidata, and GeoNames.

use crate::db::SourceCitation;
use crate::engine::{CheckContext, Finding, TokenItem};
use crate::layers::l3_advisory::try_reclassify_dialect;
use crate::normalize::normalize_plain;
use crate::oov::{contains_word, is_attested, suggest_oov_fix};

/// Runs Wikidata-backed `OH.HAMZA.PROPER_NOUN` and returns `true` if the token was flagged.
pub fn check_wikidata_proper_noun(
    ctx: &CheckContext<'_>,
    tok: &TokenItem<'_>,
    out: &mut Vec<Finding>,
) -> bool {
    let plain = &tok.plain;
    if plain.chars().count() < 5
        || plain.starts_with(['أ', 'إ', 'آ'])
        || plain.starts_with("لا")
    {
        return false;
    }
    let Some(db) = ctx.db else {
        return false;
    };
    // Never touch a word that is ALREADY a verified canonical Wikidata entity itself
    // (blocks `باريس` -> `بإريس`, `فاطمة` -> `فأطمة`, `كاستر` -> `كإستر`).
    if db.is_attested_wikidata_entity(plain) {
        return false;
    }
    let Some(wd_fix) = db.suggest_wikidata_hamza_with_min(plain, 15) else {
        return false;
    };
    if normalize_plain(&wd_fix) == *plain {
        return false;
    }
    let an = ctx.morph.analyze(db, plain, 12);
    let only_prop_or_empty = an.is_empty() || an.iter().all(|a| a.pos == "noun_prop");
    if !only_prop_or_empty {
        return false;
    }
    out.push(Finding {
        span: ctx.idx.span_from_bytes(tok.start, tok.end),
        original: tok.raw.to_string(),
        suggestion: Some(wd_fix),
        rule_id: "OH.HAMZA.PROPER_NOUN".to_string(),
        category: "orthography".to_string(),
        areta_tag: "OH".to_string(),
        arabigee_path: "Orthography > Hamza > Initial > Qat > ProperNoun".to_string(),
        level: "L2".to_string(),
        severity: "warning".to_string(),
        origin: "wikidata_proper_noun".to_string(),
        confidence: 0.96,
        rule_title_ar: "همزة القطع في أسماء الأعلام والدول والمدن".to_string(),
        rule_explanation_ar: "تُكتب همزة القطع في أوائل أسماء الأعلام والدول والمدن الأعجمية والمصطلحات الموثقة (مثل: إبراهيم، ألمانيا، إيطاليا، الإسكندرية، إنستغرام) ولا تُحذف.".to_string(),
        source_citation: SourceCitation {
            source_id: "wikidata_ar+almor_guard".to_string(),
            title: "Wikidata Arabic KB (CC0-1.0) + ALMOR Safety Guard".to_string(),
            reference: "data/packs/pack_wikidata_ar.db#entities".to_string(),
            license: "CC0-1.0 / CC-BY-4.0".to_string(),
            trust_tier: "core_permissive_kb".to_string(),
        },
    });
    true
}

/// Runs Layer 2 OOV spellcheck, delegating strongly dialect-dominant words to L3 advisories.
pub fn check_oov_token(
    ctx: &CheckContext<'_>,
    tok: &TokenItem<'_>,
    out: &mut Vec<Finding>,
) {
    let plain = &tok.plain;
    if !ctx.opts.include_oov
        || ctx.known_forms.is_empty()
        || plain.chars().count() < 3
        || is_attested(plain, ctx.known_forms)
        || ctx.db.is_some_and(|db| ctx.morph.is_valid_word(db, plain))
        || ctx.db.is_some_and(|db| db.is_attested_wikidata_entity(plain))
        || ctx.db.is_some_and(|db| db.is_attested_geonames_entity(plain))
    {
        return;
    }

    // Never hide genuine missing-`ألف فارقة` MSA typos (`عاشو` -> `عاشوا`,
    // `اشترو` -> `اشتروا`) behind dialect frequency stats.
    let looks_like_missing_alif_fariqa = plain.chars().count() >= 4
        && plain.ends_with('و')
        && contains_word(ctx.known_forms, &format!("{plain}ا"));
    if !looks_like_missing_alif_fariqa && try_reclassify_dialect(ctx, tok, out) {
        return;
    }

    let wd_hamza = ctx.db.and_then(|db| db.suggest_wikidata_hamza(plain));
    let sug = wd_hamza.or_else(|| suggest_oov_fix(plain, ctx.known_forms));
    out.push(Finding {
        span: ctx.idx.span_from_bytes(tok.start, tok.end),
        original: tok.raw.to_string(),
        suggestion: sug,
        rule_id: "OOV.UNKNOWN_WORD".to_string(),
        category: "orthography".to_string(),
        areta_tag: "OT".to_string(),
        arabigee_path: "Orthography > OOV > LexiconCheck".to_string(),
        level: "L2".to_string(),
        severity: "warning".to_string(),
        origin: "lexicon_oov".to_string(),
        confidence: 0.7,
        rule_title_ar: "كلمة غير مُثبَتة في المعجم المحلي".to_string(),
        rule_explanation_ar: "لم ترد هذه الصيغة في قوائم الصيغ السطحية أو المعاجم المحلية المثبتة (بعد تجريد السوابق واللواحق الشائعة). قد تكون خطأً مطبعيّاً، أو اسم علم، أو لفظاً عاميّاً.".to_string(),
        source_citation: SourceCitation {
            source_id: "ayaspell_v3_5+camel_morph_msa_v1".to_string(),
            title: "Ayaspell (MPL-1.1) + CAMeL Morph MSA v1.0 (CC-BY-4.0)".to_string(),
            reference: "data/lisan_core.db#surface_forms+lexicon_entries".to_string(),
            license: "MPL-1.1 / CC-BY-4.0".to_string(),
            trust_tier: "primary_academic".to_string(),
        },
    });
}
