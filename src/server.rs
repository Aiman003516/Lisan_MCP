//! Official `rmcp` MCP Server exposing all 7 read-only, offline Arabic verification tools.

use std::sync::Arc;

use rmcp::{
    handler::server::{router::tool::ToolRouter, wrapper::Parameters},
    model::{CallToolResult, ContentBlock, Implementation, ServerCapabilities, ServerConfig},
    schemars::{self, JsonSchema},
    tool, tool_handler, tool_router, ErrorData as McpError, ServerHandler,
};
use serde::{Deserialize, Serialize};

use crate::brain_a::{BrainA, TokenMorphTag};
use crate::db::{GulfMatch, LexiconEntry, LisanDb, RegisterStats, RuleRecord};
use crate::engine::{CheckOptions, LayerPipeline};
use crate::layers::l5_lexicon;
use crate::layers::l6_diacritize::{DiacritizeBackend, DiacritizeRequest, PythonOnnxDiacritizer};
use crate::layers::l7_rag::{HeritageEvidence, HeritageRagProvider, HybridHeritageRag};
use crate::morph::{MorphAnalysis, MorphAnalyzer};
use crate::normalize::{normalize_plain, normalize_search};
use crate::oov::suggest_oov_fix;
use crate::suggest::{rank_candidates, FixCandidate};

#[derive(Clone)]
pub struct LisanServer {
    db: Arc<LisanDb>,
    morph: Arc<MorphAnalyzer>,
    brain_a: Arc<BrainA>,
    pipeline: Arc<LayerPipeline>,
    diacritizer: Arc<dyn DiacritizeBackend>,
    heritage_rag: Arc<dyn HeritageRagProvider>,
    #[allow(dead_code)]
    tool_router: ToolRouter<Self>,
}

#[derive(Debug, Deserialize, JsonSchema)]
pub struct CheckArgs {
    /// Arabic (or mixed Arabic/English) text to verify.
    pub text: String,
    /// Include L3 style and document-consistency advisories (default: true).
    pub include_style_advisories: Option<bool>,
    /// Shield quoted spans («...», "...", and dash-prefixed dialogue lines) from edits (default: true).
    pub protect_quotes: Option<bool>,
    /// Shield Quranic ornate brackets (﴿...﴾), unbracketed MAQAM n-grams, and poetry lines (default: true).
    pub protect_quran_and_poetry: Option<bool>,
    /// Enable Layer 2 OOV spellchecking against attested surface_forms (default: true).
    pub include_oov: Option<bool>,
    /// Enable standalone Layer 4 deterministic grammar rules (`GR.*`, default: true).
    pub include_grammar: Option<bool>,
    /// Optional author/book glossary whitelist (character names, fictional terms).
    pub glossary: Option<Vec<String>>,
}

#[derive(Debug, Deserialize, JsonSchema)]
pub struct LookupLexiconArgs {
    /// Arabic word, lemma, root, or search term.
    pub query: String,
    /// Search mode: "auto" (FTS5 normalized), "exact", or "root".
    pub mode: Option<String>,
    /// Maximum results to return (1..50, default: 10).
    pub limit: Option<usize>,
}

#[derive(Debug, Deserialize, JsonSchema)]
pub struct AnalyzeWordArgs {
    /// Single Arabic word to analyze.
    pub word: String,
    /// Optional surrounding sentence for contextual ALMOR disambiguation via Brain A v2.
    pub context: Option<String>,
}

#[derive(Debug, Deserialize, JsonSchema)]
pub struct ExplainRuleArgs {
    /// Exact rule_id (e.g. OH.HAMZA.WASL.FORM8_10).
    pub rule_id: String,
    /// Optionally attach verified Layer 7 heritage evidence citations (default: false).
    pub include_heritage: Option<bool>,
}

#[derive(Debug, Deserialize, JsonSchema)]
pub struct SearchHeritageArgs {
    /// Arabic grammar, rhetoric, lexical, or Quranic verse query.
    pub query: String,
    /// Maximum verbatim cited results to return (1..25, default: 5).
    pub limit: Option<usize>,
}

#[derive(Debug, Deserialize, JsonSchema)]
pub struct SuggestFixesArgs {
    /// Flagged or misspelled Arabic word.
    pub word: String,
    /// Maximum weighted edit distance (default: 2.0).
    pub max_distance: Option<f64>,
    /// Maximum suggestions to return (default: 5).
    pub limit: Option<usize>,
}

#[derive(Debug, Deserialize, JsonSchema)]
pub struct DiacritizeArgs {
    /// Arabic text to vocalize (Quran `﴿...﴾`, code, and URLs remain strictly untouched).
    pub text: String,
    /// Backend mode: "fast" (tashkeel_nano_1p1m, ~25 ms/sent), "accurate" (catt_ed_int8 + mark projection, DER=1.37%), or "ambiguity_only" (selective book-friendly vocalization of homographs only).
    pub mode: Option<String>,
    /// Preserve author-supplied diacritics (default: true).
    pub preserve_existing: Option<bool>,
}

#[derive(Debug, Serialize)]
struct MorphBreakdown {
    proclitic_added: Option<String>,
    root_original: Option<String>,
    stem_core: String,
    enclitic_added: Option<String>,
    pattern_or_pos: String,
    summary_ar: String,
}

#[derive(Debug, Serialize)]
struct AnalyzeResponse {
    word: String,
    normalized_plain: String,
    normalized_search: String,
    lexicon_entries_installed: u64,
    morph_analyzer_enabled: bool,
    brain_a_enabled: bool,
    contextual_tag: Option<TokenMorphTag>,
    #[serde(skip_serializing_if = "Option::is_none")]
    register_stats: Option<RegisterStats>,
    #[serde(skip_serializing_if = "Option::is_none")]
    gulf_match: Option<GulfMatch>,
    morph_breakdown: Vec<MorphBreakdown>,
    morph_analyses: Vec<MorphAnalysis>,
    analyses: Vec<LexiconEntry>,
    note: Option<String>,
}

#[derive(Debug, Serialize)]
struct ExplainResponse {
    found: bool,
    rule: Option<RuleRecord>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    heritage_evidence: Vec<HeritageEvidence>,
    note: Option<String>,
}

#[derive(Debug, Serialize)]
struct SearchHeritageResponse {
    query: String,
    rag_provider: String,
    rag_configured: bool,
    commercial_strict_safe: bool,
    results: Vec<HeritageEvidence>,
    zero_fabrication_guarantee: bool,
    note: Option<String>,
}

#[derive(Debug, Serialize)]
struct SuggestResponse {
    word: String,
    normalized_plain: String,
    candidates: Vec<FixCandidate>,
    note: Option<String>,
}

fn json_result<T: Serialize>(value: &T) -> Result<CallToolResult, McpError> {
    let text = serde_json::to_string_pretty(value)
        .map_err(|e| McpError::internal_error(e.to_string(), None))?;
    Ok(CallToolResult::success(vec![ContentBlock::text(text)]))
}

fn build_opts(args: &CheckArgs) -> CheckOptions {
    CheckOptions {
        include_style_advisories: args.include_style_advisories.unwrap_or(true),
        protect_quotes: args.protect_quotes.unwrap_or(true),
        protect_quran_and_poetry: args.protect_quran_and_poetry.unwrap_or(true),
        include_oov: args.include_oov.unwrap_or(true),
        include_grammar: args.include_grammar.unwrap_or(true),
        glossary: args.glossary.clone().unwrap_or_default(),
    }
}

#[tool_router]
impl LisanServer {
    pub fn new(
        db: Arc<LisanDb>,
        morph: Arc<MorphAnalyzer>,
        brain_a: Arc<BrainA>,
        pipeline: Arc<LayerPipeline>,
    ) -> Self {
        let rag = Arc::new(HybridHeritageRag::new(
            Arc::clone(&db),
            Arc::clone(&pipeline.fasttext_arc()),
        ));
        Self::with_backends(
            db,
            morph,
            brain_a,
            pipeline,
            Arc::new(PythonOnnxDiacritizer),
            rag,
        )
    }

    pub fn with_diacritizer(
        db: Arc<LisanDb>,
        morph: Arc<MorphAnalyzer>,
        brain_a: Arc<BrainA>,
        pipeline: Arc<LayerPipeline>,
        diacritizer: Arc<dyn DiacritizeBackend>,
    ) -> Self {
        let rag = Arc::new(HybridHeritageRag::new(
            Arc::clone(&db),
            Arc::clone(&pipeline.fasttext_arc()),
        ));
        Self::with_backends(db, morph, brain_a, pipeline, diacritizer, rag)
    }

    pub fn with_backends(
        db: Arc<LisanDb>,
        morph: Arc<MorphAnalyzer>,
        brain_a: Arc<BrainA>,
        pipeline: Arc<LayerPipeline>,
        diacritizer: Arc<dyn DiacritizeBackend>,
        heritage_rag: Arc<dyn HeritageRagProvider>,
    ) -> Self {
        Self {
            db,
            morph,
            brain_a,
            pipeline,
            diacritizer,
            heritage_rag,
            tool_router: Self::tool_router(),
        }
    }

    #[tool(
        description = "Deterministic Arabic spelling & orthography check (hamza, ta-marbuta, alef-maqsura, alif-fariqa, dad/zaa, Unicode homoglyphs). Never modifies protected Quran, poetry, quote, code, or URL spans.",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn check_spelling(
        &self,
        Parameters(args): Parameters<CheckArgs>,
    ) -> Result<CallToolResult, McpError> {
        let report = self.pipeline.check_spelling(&args.text, &build_opts(&args));
        json_result(&report)
    }

    #[tool(
        description = "Deterministic Arabic punctuation (، ؛ ؟), spacing, detached conjunction waw, common writing errors, and document/novel consistency checks (hamza doublets, quote styles, proper-name drift).",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn check_style(
        &self,
        Parameters(args): Parameters<CheckArgs>,
    ) -> Result<CallToolResult, McpError> {
        let report = self.pipeline.check_style(&args.text, &build_opts(&args));
        json_result(&report)
    }

    #[tool(
        description = "Search the local offline SQLite + FTS5 Arabic lexicon by surface form, lemma, root, or pre-normalized full-text query with exact source & license citations.",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn lookup_lexicon(
        &self,
        Parameters(args): Parameters<LookupLexiconArgs>,
    ) -> Result<CallToolResult, McpError> {
        let mode = args.mode.unwrap_or_else(|| "auto".to_string());
        let limit = args.limit.unwrap_or(10);
        let resp = l5_lexicon::lookup_lexicon(&self.db, &args.query, &mode, limit)
            .map_err(|e| McpError::internal_error(e.to_string(), None))?;
        json_result(&resp)
    }

    #[tool(
        description = "Return deterministic out-of-context morphological (ALMOR prefix/stem/suffix, root, pattern, POS, gender, number, aspect, voice, mood, case) and lexicon analyses for a single Arabic word. Zero hallucination: never fabricates roots or patterns.",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn analyze_word(
        &self,
        Parameters(args): Parameters<AnalyzeWordArgs>,
    ) -> Result<CallToolResult, McpError> {
        let installed = self
            .db
            .lexicon_entry_count()
            .map_err(|e| McpError::internal_error(e.to_string(), None))?;
        let morph_enabled = self.morph.is_enabled();
        let brain_a_enabled = self.brain_a.is_enabled();
        let target_plain = normalize_plain(&args.word);

        let contextual_tag = if brain_a_enabled {
            args.context.as_deref().and_then(|ctx| {
                let words: Vec<&str> = ctx.split_whitespace().collect();
                if words.is_empty() {
                    return None;
                }
                let tags = self.brain_a.predict_sentence(&words);
                words
                    .iter()
                    .zip(tags)
                    .find(|(w, _)| {
                        let wp = normalize_plain(w.trim_matches(|c: char| !c.is_alphanumeric()));
                        wp == target_plain
                    })
                    .map(|(_, t)| t)
            })
        } else {
            None
        };

        let mut morph_analyses = if morph_enabled {
            self.morph.analyze(&self.db, &args.word, 20)
        } else {
            Vec::new()
        };

        if let Some(ref ct) = contextual_tag {
            morph_analyses.sort_by_key(|a| {
                let mut score: i32 = 0;
                if !ct.pos.is_empty() && a.pos == ct.pos {
                    score -= 4;
                }
                if ct.cas != "na" && a.case_tag.as_deref() == Some(ct.cas.as_str()) {
                    score -= 3;
                }
                if ct.mod_tag != "na" && a.mood.as_deref() == Some(ct.mod_tag.as_str()) {
                    score -= 2;
                }
                if ct.asp != "na" && a.aspect.as_deref() == Some(ct.asp.as_str()) {
                    score -= 1;
                }
                if ct.stt != "na" && a.state.as_deref() == Some(ct.stt.as_str()) {
                    score -= 1;
                }
                score
            });
        }

        let morph_breakdown: Vec<MorphBreakdown> = morph_analyses
            .iter()
            .take(5)
            .map(|a| {
                let pre = a
                    .proclitic
                    .as_deref()
                    .filter(|s| !s.is_empty())
                    .map(|s| s.replace('#', ""));
                let enc = a
                    .enclitic
                    .as_deref()
                    .filter(|s| !s.is_empty())
                    .map(str::to_string);
                let root = a.root_spaced.clone();
                let pre_txt = pre.as_deref().unwrap_or("لا يوجد");
                let enc_txt = enc.as_deref().unwrap_or("لا يوجد");
                let root_txt = root.as_deref().unwrap_or("جامد/غير مشتق");
                let wazn_txt = a.pattern_wazn.as_deref().unwrap_or("—");
                let summary_ar = format!(
                    "الأصل (الجذر): ({root_txt}) | الوزن: ({wazn_txt}) | الجذع: ({}) | سابقة مضافة: ({pre_txt}) | لاحقة/ضمير مضاف: ({enc_txt})",
                    a.stem
                );
                MorphBreakdown {
                    proclitic_added: pre,
                    root_original: root,
                    stem_core: a.stem.clone(),
                    enclitic_added: enc,
                    pattern_or_pos: format!(
                        "{}{}",
                        a.pos,
                        a.case_tag
                            .as_deref()
                            .map(|c| format!("/cas={c}"))
                            .unwrap_or_default()
                    ),
                    summary_ar,
                }
            })
            .collect();

        let analyses = self
            .db
            .lookup_lexicon(&args.word, "exact", 20)
            .map_err(|e| McpError::internal_error(e.to_string(), None))?;
        let note = if !morph_enabled && installed == 0 {
            Some("Morphological tables and lexicon packs not yet built.".to_string())
        } else if morph_analyses.is_empty() && analyses.is_empty() {
            Some("No valid morphological or lexicon analysis found for this word in installed databases.".to_string())
        } else {
            None
        };
        let register_stats = self.db.query_register_stats(&target_plain);
        let gulf_match = self.db.lookup_gulf_form(&target_plain);
        json_result(&AnalyzeResponse {
            normalized_plain: target_plain,
            normalized_search: normalize_search(&args.word),
            word: args.word,
            lexicon_entries_installed: installed,
            morph_analyzer_enabled: morph_enabled,
            brain_a_enabled,
            contextual_tag,
            register_stats,
            gulf_match,
            morph_breakdown,
            morph_analyses,
            analyses,
            note,
        })
    }

    #[tool(
        description = "Retrieve the plain-Arabic rule explanation, ARETA/ArabiGEE codes, examples, and authoritative citation for any rule_id.",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn explain_rule(
        &self,
        Parameters(args): Parameters<ExplainRuleArgs>,
    ) -> Result<CallToolResult, McpError> {
        let rule = self
            .db
            .get_rule(&args.rule_id)
            .map_err(|e| McpError::internal_error(e.to_string(), None))?;
        let heritage_evidence = if args.include_heritage.unwrap_or(false) && rule.is_some() {
            self.heritage_rag.evidence_for_rule(&args.rule_id)
        } else {
            Vec::new()
        };
        let note = if rule.is_none() {
            Some(format!("Unknown rule_id '{}'.", args.rule_id))
        } else {
            None
        };
        json_result(&ExplainResponse {
            found: rule.is_some(),
            rule,
            heritage_evidence,
            note,
        })
    }

    #[tool(
        description = "Suggest ranked Arabic spelling candidates using weighted Damerau-Levenshtein distance with lower cost for Arabic orthographic confusions (hamzas, ta-marbuta, alef-maqsura, dad/zaa).",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn suggest_fixes(
        &self,
        Parameters(args): Parameters<SuggestFixesArgs>,
    ) -> Result<CallToolResult, McpError> {
        let max_dist = args.max_distance.unwrap_or(2.0).clamp(0.5, 4.0);
        let limit = args.limit.unwrap_or(5).clamp(1, 20);
        let installed = self.db.lexicon_entry_count().unwrap_or(0);

        let mut dict: Vec<(String, String)> = Vec::new();
        if installed > 0 {
            if let Ok(hits) = self.db.lookup_lexicon(&args.word, "auto", 25) {
                for h in hits {
                    dict.push((h.lemma_plain, h.source_citation.source_id));
                }
            }
        }
        for (form, rule_id) in self.pipeline.known_right_forms() {
            dict.push((form, rule_id));
        }
        let word_plain = normalize_plain(&args.word);
        if let Some(wd_sug) = self.db.suggest_wikidata_hamza(&word_plain) {
            dict.push((wd_sug, "wikidata_ar".to_string()));
        }
        let kf = self.pipeline.known_forms_set();
        if !kf.is_empty() {
            if let Some(fast_sug) = suggest_oov_fix(&word_plain, kf) {
                dict.push((fast_sug, "oov_single_edit_or_split".to_string()));
            }
        }

        let candidates = rank_candidates(&args.word, &dict, max_dist, limit);
        let note = if installed == 0 {
            Some("Suggestions currently draw from clean-room rule canonical forms only; ingest external lexicon packs for full vocabulary coverage.".to_string())
        } else {
            None
        };
        json_result(&SuggestResponse {
            normalized_plain: normalize_plain(&args.word),
            word: args.word,
            candidates,
            note,
        })
    }

    #[tool(
        description = "Optional Layer 6 offline Arabic diacritizer (L4 review-only advisory). Supports mode='fast' (tashkeel_nano_1p1m, 4.8 MB) and mode='accurate' (catt_ed_int8 + mark projection, 26.7 MB, DER=1.37%). Guarantees 100% preservation of letters, digits, punctuation, Quranic brackets, and code spans.",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn diacritize_text(
        &self,
        Parameters(args): Parameters<DiacritizeArgs>,
    ) -> Result<CallToolResult, McpError> {
        let req = DiacritizeRequest {
            text: args.text,
            mode: args.mode.unwrap_or_else(|| "fast".to_string()),
            preserve_existing: args.preserve_existing.unwrap_or(true),
        };
        let backend = Arc::clone(&self.diacritizer);
        let stdout_txt = tokio::task::spawn_blocking(move || backend.diacritize(&req))
            .await
            .map_err(|e| McpError::internal_error(e.to_string(), None))?
            .map_err(|e| McpError::internal_error(e, None))?;
        Ok(CallToolResult::success(vec![ContentBlock::text(stdout_txt)]))
    }

    #[tool(
        description = "Layer 7 Hybrid Heritage RAG (`FTS5 BM25` + root match + `FastText INT8` reranking). Respects `--commercial-strict`/`--no-sa` firewall (uses Apache-2.0 rules + CC-BY-4.0 MAQAM Imla'i verses in strict mode; attaches OpenITI OCR warning outside strict mode). Strict zero-fabrication: every hit includes verbatim excerpt, real source & SPDX license.",
        annotations(
            read_only_hint = true,
            destructive_hint = false,
            idempotent_hint = true,
            open_world_hint = false
        )
    )]
    async fn search_heritage_rag(
        &self,
        Parameters(args): Parameters<SearchHeritageArgs>,
    ) -> Result<CallToolResult, McpError> {
        let limit = args.limit.unwrap_or(5).clamp(1, 25);
        let configured = self.heritage_rag.is_configured();
        let results = self.heritage_rag.search_evidence(&args.query, limit);
        let policy = self.db.license_policy();
        let note = if !configured {
            Some("No heritage pack attached. Run `python -m pipeline.build_heritage_rag` to build `data/packs/pack_heritage_core.db`.".to_string())
        } else if results.is_empty() {
            Some("No verbatim cited passage matched this query (zero-fabrication gate prevented synthesizing citations).".to_string())
        } else {
            None
        };
        json_result(&SearchHeritageResponse {
            query: args.query,
            rag_provider: self.heritage_rag.id().to_string(),
            rag_configured: configured,
            commercial_strict_safe: policy.no_nc && policy.no_gpl,
            results,
            zero_fabrication_guarantee: true,
            note,
        })
    }
}

#[tool_handler]
impl ServerHandler for LisanServer {
    fn get_info(&self) -> ServerConfig {
        ServerConfig::new(ServerCapabilities::builder().enable_tools().build())
            .with_server_info(Implementation::new("lisan-mcp", env!("CARGO_PKG_VERSION")))
            .with_instructions(
                "Offline, deterministic Arabic verification server (Layer 0 + Layer 1 foundation). \
                 Always call check_spelling/check_style before editing Arabic text, and call \
                 lookup_lexicon/analyze_word/explain_rule instead of guessing rules or meanings.",
            )
    }
}
