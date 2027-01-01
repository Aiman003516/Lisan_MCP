//! Modular verification layers (`L1 -> L7`) wired into `LayerPipeline`.

pub mod l1_ortho;
pub mod l2_consistency;
pub mod l3_advisory;
pub mod l4_grammar;
pub mod l5_lexicon;
pub mod l6_diacritize;
pub mod l7_rag;

use std::sync::Arc;

use crate::brain_a::BrainA;
use crate::db::{LisanDb, RuleRecord};
use crate::engine::{EnabledLayers, Finding, LayerPipeline};
use crate::fasttext::FastText;
use crate::morph::MorphAnalyzer;
use crate::spans::TextSpan;

use l1_ortho::toml_runner::CompiledRules;
use l1_ortho::L1OrthoLayer;
use l2_consistency::L2ConsistencyLayer;
use l3_advisory::{L3AdvisoryLayer, L3StyleRulesLayer};
use l4_grammar::L4GrammarLayer;

pub(crate) fn make_finding(
    rule: &RuleRecord,
    span: TextSpan,
    original: String,
    suggestion: Option<String>,
    confidence: f64,
) -> Finding {
    Finding {
        span,
        original,
        suggestion,
        rule_id: rule.rule_id.clone(),
        category: rule.category.clone(),
        areta_tag: rule.areta_tag.clone(),
        arabigee_path: rule.arabigee_path.clone(),
        level: rule.level.clone(),
        severity: rule.severity.clone(),
        origin: "deterministic_rule".to_string(),
        confidence,
        rule_title_ar: rule.rule_title_ar.clone(),
        rule_explanation_ar: rule.rule_explanation_ar.clone(),
        source_citation: rule.source_citation.clone(),
    }
}

/// Builds the default `L1 -> L4` verification pipeline preserving exact execution order:
/// 1. `l1_ortho` (`Spelling`: Unicode hygiene, exact-map ortho, Wikidata proper nouns, OOV)
/// 2. `l3_style_rules` (`Style`: static style rules, dup word, regex rules, punctuation & waw)
/// 3. `l4_grammar` (`Style`: deterministic `GR.*` rules powered by ALMOR + Brain A)
/// 4. `l3_advisory` (`Style`: FastText paronyms + arwiki verb-prep PMI)
/// 5. `l2_consistency` (`Style`: document/novel `CONS.*` consistency checks)
pub fn build_default_pipeline(
    rules: Vec<RuleRecord>,
    db: Option<Arc<LisanDb>>,
    morph: Arc<MorphAnalyzer>,
    brain_a: Arc<BrainA>,
    fasttext: Arc<FastText>,
    default_glossary: Vec<String>,
) -> LayerPipeline {
    let rule_count = rules.len();
    let compiled = CompiledRules::compile(rules);
    let known_right_forms = compiled.known_right_forms();

    LayerPipeline::new(
        db,
        morph,
        brain_a,
        fasttext,
        default_glossary,
        rule_count,
        known_right_forms,
    )
    .with_enabled_layers(EnabledLayers::default())
    .register(L1OrthoLayer::new(Arc::clone(&compiled)))
    .register(L3StyleRulesLayer::new(Arc::clone(&compiled)))
    .register(L4GrammarLayer)
    .register(L3AdvisoryLayer)
    .register(L2ConsistencyLayer::new(compiled))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::engine::CheckOptions;
    use std::path::Path;

    fn test_pipeline() -> LayerPipeline {
        let db_path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("data")
            .join("lisan_core.db");
        let db = LisanDb::open_readonly(&db_path).expect("run python -m pipeline.build_db first");
        let rules = db.load_rules().expect("load rules");
        build_default_pipeline(
            rules,
            None,
            Arc::new(MorphAnalyzer::empty()),
            Arc::new(BrainA::empty()),
            Arc::new(FastText::empty()),
            Vec::new(),
        )
    }

    #[test]
    fn catches_orthography_and_shields_protected_spans() {
        let engine = test_pipeline();
        let text = "ذهب الى المدرسه بسبب إستخدام `الى` و ﴿الصلوة﴾ و «اذا».";
        let report = engine.check_spelling(text, &CheckOptions::default());
        let originals: Vec<&str> = report.findings.iter().map(|f| f.original.as_str()).collect();
        assert!(originals.contains(&"الى"));
        assert!(originals.contains(&"المدرسه"));
        assert!(originals.contains(&"إستخدام"));
        // Protected tokens must NEVER appear in findings.
        assert!(!originals.contains(&"الصلوة"));
        assert!(!originals.contains(&"اذا"));
        assert_eq!(
            report
                .findings
                .iter()
                .filter(|f| f.original == "الى")
                .count(),
            1
        );
    }

    #[test]
    fn catches_style_punctuation_waw_and_consistency() {
        let engine = test_pipeline();
        let text =
            "كيف حالك? الخبز و الحليب و API. مسؤول عن المشروع ومسئول عن الجودة. إبراهيم و ابراهيم.";
        let report = engine.check_style(text, &CheckOptions::default());
        let ids: Vec<&str> = report.findings.iter().map(|f| f.rule_id.as_str()).collect();
        assert!(ids.contains(&"PC.SCRIPT_MISMATCH"));
        assert!(ids.contains(&"SP.WAW.DETACHED"));
        assert!(ids.contains(&"CONS.HAMZA_DOUBLET_MIX"));
        assert!(ids.contains(&"CONS.NAME_HAMZA_DRIFT"));
        // `مسؤولية` / `مسئولية` MUST trigger consistency only, NEVER hard spelling error.
        let dbl = engine.check_spelling(
            "تحمّل مسؤولية كبيرة ومسئولية أخلاقية.",
            &CheckOptions::default(),
        );
        assert!(!dbl.findings.iter().any(|f| f.original == "مسئولية"));
        let dbl_st = engine.check_style(
            "تحمّل مسؤولية كبيرة ومسئولية أخلاقية.",
            &CheckOptions::default(),
        );
        assert!(dbl_st
            .findings
            .iter()
            .any(|f| f.rule_id == "CONS.HAMZA_DOUBLET_MIX"));
        // `و API` must NOT be flagged!
        assert!(!report
            .findings
            .iter()
            .any(|f| f.rule_id == "SP.WAW.DETACHED" && f.original.contains("API")));
    }

    #[test]
    fn respects_novel_glossary_whitelist() {
        let engine = test_pipeline();
        let opts = CheckOptions {
            glossary: vec!["المدرسه".to_string()],
            ..Default::default()
        };
        let report = engine.check_spelling("ذهب إلى المدرسه", &opts);
        assert!(report.findings.is_empty());
    }

    #[test]
    fn catches_common_errors_and_skips_valid_negatives() {
        let engine = test_pipeline();
        let r1 = engine.check_style("سوف لن يحضر انشاء الله", &CheckOptions::default());
        let ids: Vec<&str> = r1.findings.iter().map(|f| f.rule_id.as_str()).collect();
        assert!(ids.contains(&"XT.SAWFA_LAN"));
        assert!(ids.contains(&"MG.INSHAA_ALLAH"));

        let r2 = engine.check_style("حقوق الغير مصانة، إنشاء مبنى جديد.", &CheckOptions::default());
        assert!(r2.findings.is_empty());
    }

    #[test]
    fn layer_pipeline_can_toggle_individual_layers() {
        let base = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("data")
            .join("lisan_core.db");
        let db = LisanDb::open_readonly(&base).expect("db");
        let rules = db.load_rules().expect("rules");
        let toggled = build_default_pipeline(
            rules,
            None,
            Arc::new(MorphAnalyzer::empty()),
            Arc::new(BrainA::empty()),
            Arc::new(FastText::empty()),
            Vec::new(),
        )
        .with_enabled_layers(EnabledLayers {
            l1_ortho: false,
            l2_consistency: false,
            ..Default::default()
        });
        assert!(toggled.layer_ids().contains(&"l1_ortho"));
        assert!(toggled.layer_ids().contains(&"l4_grammar"));
        let sp = toggled.check_spelling("ذهب الى المدرسه", &CheckOptions::default());
        assert!(sp.findings.is_empty());
        let st = toggled.check_style("مسؤول ومسئول", &CheckOptions::default());
        assert!(st.findings.is_empty());
    }

    #[test]
    fn compound_numbers_and_vocalized_hamza_do_not_false_positive() {
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("data");
        let core = base.join("lisan_core.db");
        let wd = base.join("packs").join("pack_wikidata_ar.db");
        if !core.exists() {
            return;
        }
        let packs: Vec<(&str, &Path)> = if wd.exists() {
            vec![("wikidata", &wd)]
        } else {
            vec![]
        };
        let db = Arc::new(LisanDb::open_readonly_with_packs(&core, &packs).unwrap());
        let morph = Arc::new(db.load_morph_analyzer().unwrap());
        let has_morph = morph.is_enabled();
        let rules = db.load_rules().unwrap();
        let engine = build_default_pipeline(
            rules,
            Some(Arc::clone(&db)),
            morph,
            Arc::new(BrainA::empty()),
            Arc::new(FastText::empty()),
            vec![],
        );

        // Compound numbers 11–19 MUST take accusative singular, NEVER GR.NUM.3_10_GENITIVE!
        let neg = engine.check_style(
            "عمره خمسة عشر عامًا، وكان له أحد عشر ولدًا، وإحدى عشرة بجعةً.",
            &CheckOptions::default(),
        );
        assert!(!neg
            .findings
            .iter()
            .any(|f| f.rule_id == "GR.NUM.3_10_GENITIVE"));

        // Standalone 100/3-10 with erroneous accusative tanween MUST still fire when ALMOR tables are loaded!
        if has_morph {
            let pos = engine.check_style("جعل رحمته مائة جُزءًا.", &CheckOptions::default());
            assert!(pos
                .findings
                .iter()
                .any(|f| f.rule_id == "GR.NUM.HUNDRED_THOUSAND_GENITIVE"));
        }

        // Explicit vocalization on hamza seat (`أَبْناءَها`) must be respected when only Brain A is queried.
        let voc = engine.check_style(
            "عَرَّفَ أَبْناءَها النَّشاطَ البَحْرِيَّ.",
            &CheckOptions::default(),
        );
        assert!(!voc
            .findings
            .iter()
            .any(|f| f.rule_id == "GR.HAMZA.CASE_PRONOUN"));

        // Verified Wikidata proper nouns (`باريس`, `فاطمة`, `كاستر`) MUST NOT be corrupted by proclitic stripping!
        if wd.exists() {
            let sp = engine.check_spelling(
                "سافرت فاطمة إلى باريس مع كاستر.",
                &CheckOptions::default(),
            );
            assert!(!sp
                .findings
                .iter()
                .any(|f| f.rule_id == "OH.HAMZA.PROPER_NOUN"));
            let sp_pos = engine.check_spelling(
                "سافر ابراهيم إلى المانيا.",
                &CheckOptions::default(),
            );
            assert!(sp_pos
                .findings
                .iter()
                .any(|f| f.rule_id == "OH.HAMZA.PROPER_NOUN" && f.original == "ابراهيم"));
            assert!(sp_pos.findings.iter().any(|f| {
                f.original == "المانيا"
                    && f.suggestion.as_deref() == Some("ألمانيا")
                    && matches!(
                        f.rule_id.as_str(),
                        "OH.HAMZA.PROPER_NOUN" | "OH.HAMZA.QAT.COUNTRIES_CORE"
                    )
            }));
        }

        // New Layer 4 deterministic rules (diptote tanween, affirmative exception, missing alif-fariqa)
        // require ALMOR tables to be populated in lisan_core.db.
        if has_morph {
            let dip = engine.check_style("صليت في مساجدٍ كثيرة.", &CheckOptions::default());
            assert!(dip
                .findings
                .iter()
                .any(|f| f.rule_id == "GR.DIPTOTE.TANWEEN_ERROR" && f.original == "مساجدٍ"));
            let exc = engine.check_style("حضر المهندسون إلا المشرفون.", &CheckOptions::default());
            assert!(exc.findings.iter().any(|f| {
                f.rule_id == "GR.EXCEPTION.ILLA_PLURAL_ACC"
                    && f.suggestion.as_deref() == Some("المشرفين")
            }));
            let exc_neg =
                engine.check_style("لم يحضر المهندسون إلا المشرفون.", &CheckOptions::default());
            assert!(!exc_neg
                .findings
                .iter()
                .any(|f| f.rule_id == "GR.EXCEPTION.ILLA_PLURAL_ACC"));
            let af = engine.check_style("الطلاب لم يذهبو إلى الفصل.", &CheckOptions::default());
            assert!(af.findings.iter().any(|f| {
                f.rule_id == "GR.ALIF_FARIQA.MISSING_PLURAL"
                    && f.suggestion.as_deref() == Some("يذهبوا")
            }));
        }
    }
}
