//! Core layer pipeline contracts, shared DTOs, and runtime check context.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::{Arc, OnceLock};

use regex::Regex;
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

use crate::brain_a::BrainA;
use crate::db::{LicensePolicy, LisanDb, SourceCitation};
use crate::fasttext::FastText;
use crate::morph::MorphAnalyzer;
use crate::normalize::{diacritic_density, is_arabic_letter, normalize_plain};
use crate::spans::{
    find_protected_ranges, find_unbracketed_quran_ranges, is_protected,
    materialize_protected_spans, merge_ranges, ByteRange, OffsetIndex, ProtectedSpan, TextSpan,
};

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct Finding {
    pub span: TextSpan,
    pub original: String,
    pub suggestion: Option<String>,
    pub rule_id: String,
    pub category: String,
    pub areta_tag: String,
    pub arabigee_path: String,
    pub level: String,
    pub severity: String,
    pub origin: String,
    pub confidence: f64,
    pub rule_title_ar: String,
    pub rule_explanation_ar: String,
    pub source_citation: SourceCitation,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct TextStats {
    pub char_count: usize,
    pub arabic_tokens: usize,
    pub diacritic_density: f64,
    pub protected_spans: Vec<ProtectedSpan>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct CheckOptions {
    #[serde(default = "default_true")]
    pub include_style_advisories: bool,
    #[serde(default = "default_true")]
    pub protect_quotes: bool,
    #[serde(default = "default_true")]
    pub protect_quran_and_poetry: bool,
    /// Enable Layer 2 OOV spellchecking against attested `surface_forms` (default: true).
    #[serde(default = "default_true")]
    pub include_oov: bool,
    /// Enable standalone Layer 4 deterministic grammar rules (`GR.*`, default: true).
    #[serde(default = "default_true")]
    pub include_grammar: bool,
    /// Optional author-defined whitelist (novel character names, fictional terms, etc.).
    #[serde(default)]
    pub glossary: Vec<String>,
}

impl Default for CheckOptions {
    fn default() -> Self {
        Self {
            include_style_advisories: true,
            protect_quotes: true,
            protect_quran_and_poetry: true,
            include_oov: true,
            include_grammar: true,
            glossary: Vec::new(),
        }
    }
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct CheckReport {
    pub schema_version: String,
    pub engine_mode: String,
    pub text_stats: TextStats,
    pub findings: Vec<Finding>,
}

/// Per-layer toggle flags so any layer (`L1 -> L7`) can be turned on or off cleanly.
#[derive(Debug, Clone, Copy)]
pub struct EnabledLayers {
    pub l1_ortho: bool,
    pub l2_consistency: bool,
    pub l3_advisory: bool,
    pub l4_grammar: bool,
    pub l5_lexicon: bool,
    pub l6_diacritize: bool,
    pub l7_rag: bool,
}

impl Default for EnabledLayers {
    fn default() -> Self {
        Self {
            l1_ortho: true,
            l2_consistency: true,
            l3_advisory: true,
            l4_grammar: true,
            l5_lexicon: true,
            l6_diacritize: true,
            l7_rag: false,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CheckScope {
    Spelling,
    Style,
    All,
}

/// Pre-tokenized Arabic word outside protected spans.
pub struct TokenItem<'a> {
    pub start: usize,
    pub end: usize,
    pub raw: &'a str,
    pub plain: String,
}

/// Shared read-only context passed to every registered `VerificationLayer`.
pub struct CheckContext<'a> {
    pub text: &'a str,
    pub scope: CheckScope,
    pub idx: &'a OffsetIndex<'a>,
    pub protected: &'a [ByteRange],
    pub tokens: &'a [TokenItem<'a>],
    pub opts: &'a CheckOptions,
    pub enabled: EnabledLayers,
    pub policy: LicensePolicy,
    pub db: Option<&'a Arc<LisanDb>>,
    pub morph: &'a Arc<MorphAnalyzer>,
    pub brain_a: &'a Arc<BrainA>,
    pub fasttext: &'a Arc<FastText>,
    pub known_forms: &'a HashSet<u64>,
    pub glossary_plain: &'a HashSet<String>,
    pub plain_counts: &'a HashMap<String, usize>,
    pub initial_hamza_forms: &'a BTreeMap<String, BTreeMap<String, usize>>,
}

/// Unified contract implemented by every verification layer (`L1 -> L4`).
pub trait VerificationLayer: Send + Sync {
    fn id(&self) -> &'static str;
    fn level(&self) -> &'static str;
    fn is_enabled(&self, ctx: &CheckContext<'_>) -> bool;
    fn run(&self, ctx: &CheckContext<'_>, out: &mut Vec<Finding>);
}

/// Orchestrates protected-span shielding, tokenization, license firewall, and layer execution.
pub struct LayerPipeline {
    layers: Vec<Box<dyn VerificationLayer>>,
    enabled: EnabledLayers,
    policy: LicensePolicy,
    db: Option<Arc<LisanDb>>,
    morph: Arc<MorphAnalyzer>,
    brain_a: Arc<BrainA>,
    fasttext: Arc<FastText>,
    quran_n4: HashSet<u64>,
    quran_n5: HashSet<u64>,
    known_forms: HashSet<u64>,
    default_glossary: Vec<String>,
    rule_count: usize,
    known_right_forms: Vec<(String, String)>,
}

impl LayerPipeline {
    #[allow(clippy::too_many_arguments)]
    pub fn new(
        db: Option<Arc<LisanDb>>,
        morph: Arc<MorphAnalyzer>,
        brain_a: Arc<BrainA>,
        fasttext: Arc<FastText>,
        default_glossary: Vec<String>,
        rule_count: usize,
        known_right_forms: Vec<(String, String)>,
    ) -> Self {
        let mut quran_n4 = HashSet::new();
        let mut quran_n5 = HashSet::new();
        let mut known_forms = HashSet::new();
        let policy = db
            .as_ref()
            .map(|d| d.license_policy())
            .unwrap_or_default();

        if let Some(ref db_arc) = db {
            if let Ok((n4, n5)) = db_arc.load_quran_ngrams() {
                quran_n4 = n4;
                quran_n5 = n5;
            }
            if let Ok(kf) = db_arc.load_known_surface_hashes() {
                if kf.len() >= 10_000 {
                    known_forms = kf;
                }
            }
        }

        Self {
            layers: Vec::new(),
            enabled: EnabledLayers::default(),
            policy,
            db,
            morph,
            brain_a,
            fasttext,
            quran_n4,
            quran_n5,
            known_forms,
            default_glossary,
            rule_count,
            known_right_forms,
        }
    }

    pub fn register<L: VerificationLayer + 'static>(mut self, layer: L) -> Self {
        self.layers.push(Box::new(layer));
        self
    }

    pub fn with_enabled_layers(mut self, enabled: EnabledLayers) -> Self {
        self.enabled = enabled;
        self
    }

    pub fn enabled_layers(&self) -> EnabledLayers {
        self.enabled
    }

    pub fn license_policy(&self) -> LicensePolicy {
        self.policy
    }

    pub fn layer_ids(&self) -> Vec<&'static str> {
        self.layers.iter().map(|l| l.id()).collect()
    }

    pub fn fasttext_enabled(&self) -> bool {
        self.fasttext.is_enabled()
    }

    pub fn fasttext_arc(&self) -> Arc<FastText> {
        Arc::clone(&self.fasttext)
    }

    pub fn brain_a_heads(&self) -> usize {
        self.brain_a.head_count()
    }

    pub fn quran_ngram_count(&self) -> usize {
        self.quran_n4.len() + self.quran_n5.len()
    }

    pub fn known_forms_set(&self) -> &HashSet<u64> {
        &self.known_forms
    }

    pub fn known_surface_count(&self) -> usize {
        self.known_forms.len()
    }

    pub fn rule_count(&self) -> usize {
        self.rule_count
    }

    pub fn known_right_forms(&self) -> Vec<(String, String)> {
        self.known_right_forms.clone()
    }

    pub fn check_spelling(&self, text: &str, opts: &CheckOptions) -> CheckReport {
        self.check_with_scope(text, opts, CheckScope::Spelling)
    }

    pub fn check_style(&self, text: &str, opts: &CheckOptions) -> CheckReport {
        self.check_with_scope(text, opts, CheckScope::Style)
    }

    pub fn check_with_scope(
        &self,
        text: &str,
        opts: &CheckOptions,
        scope: CheckScope,
    ) -> CheckReport {
        let idx = OffsetIndex::new(text);
        let mut protected =
            find_protected_ranges(text, opts.protect_quotes, opts.protect_quran_and_poetry);
        if opts.protect_quran_and_poetry && (!self.quran_n4.is_empty() || !self.quran_n5.is_empty())
        {
            let q_hits = find_unbracketed_quran_ranges(text, &self.quran_n4, &self.quran_n5);
            if !q_hits.is_empty() {
                protected.extend(q_hits);
                protected = merge_ranges(protected);
            }
        }
        let protected_out = materialize_protected_spans(&idx, &protected);

        let glossary_plain: HashSet<String> = self
            .default_glossary
            .iter()
            .chain(opts.glossary.iter())
            .map(|w| normalize_plain(w.trim()))
            .filter(|w| !w.is_empty())
            .collect();

        let re_token = arabic_token_regex();
        let mut tokens: Vec<TokenItem<'_>> = Vec::new();
        let mut plain_counts: HashMap<String, usize> = HashMap::new();
        let mut initial_hamza_forms: BTreeMap<String, BTreeMap<String, usize>> = BTreeMap::new();

        for m in re_token.find_iter(text) {
            let (s, e) = (m.start(), m.end());
            if is_protected(&protected, s, e) {
                continue;
            }
            let raw = m.as_str();
            let plain = normalize_plain(raw);
            if plain.is_empty() || !plain.chars().any(is_arabic_letter) {
                continue;
            }
            *plain_counts.entry(plain.clone()).or_insert(0) += 1;
            if plain.chars().count() >= 4 {
                if let Some(stem) = strip_alef_proclitic(&plain) {
                    if stem.chars().count() >= 4 {
                        let key = fold_initial_alef(stem);
                        *initial_hamza_forms
                            .entry(key)
                            .or_default()
                            .entry(stem.to_string())
                            .or_insert(0) += 1;
                    }
                }
            }
            tokens.push(TokenItem {
                start: s,
                end: e,
                raw,
                plain,
            });
        }

        let arabic_tokens = tokens.len();
        let ctx = CheckContext {
            text,
            scope,
            idx: &idx,
            protected: &protected,
            tokens: &tokens,
            opts,
            enabled: self.enabled,
            policy: self.policy,
            db: self.db.as_ref(),
            morph: &self.morph,
            brain_a: &self.brain_a,
            fasttext: &self.fasttext,
            known_forms: &self.known_forms,
            glossary_plain: &glossary_plain,
            plain_counts: &plain_counts,
            initial_hamza_forms: &initial_hamza_forms,
        };

        let mut findings = Vec::new();
        for layer in &self.layers {
            if layer.is_enabled(&ctx) {
                layer.run(&ctx, &mut findings);
            }
        }

        findings.sort_by_key(|f| (f.span.start_char, f.span.end_char));

        CheckReport {
            schema_version: "1.0".to_string(),
            engine_mode: "deterministic".to_string(),
            text_stats: TextStats {
                char_count: idx.char_count(),
                arabic_tokens,
                diacritic_density: diacritic_density(text),
                protected_spans: protected_out,
            },
            findings,
        }
    }
}

pub fn arabic_token_regex() -> &'static Regex {
    static RE_AR_TOKEN: OnceLock<Regex> = OnceLock::new();
    RE_AR_TOKEN.get_or_init(|| {
        Regex::new(r"[\u{0621}-\u{065F}\u{0670}\u{0671}\u{06A9}\u{06AA}\u{06BE}\u{06C1}\u{06C3}\u{06CC}\u{06CD}\u{06D0}\u{0640}\u{FB50}-\u{FD3D}\u{FD40}-\u{FDFF}\u{FE70}-\u{FEFF}]+").unwrap()
    })
}

pub(crate) fn strip_alef_proclitic(word: &str) -> Option<&str> {
    let mut chars = word.chars();
    let first = chars.next()?;
    if matches!(first, 'ا' | 'أ' | 'إ' | 'آ') {
        return Some(word);
    }
    if matches!(first, 'و' | 'ف' | 'ب' | 'ل' | 'ك') {
        let rest = &word[first.len_utf8()..];
        if let Some(next) = rest.chars().next() {
            if matches!(next, 'ا' | 'أ' | 'إ' | 'آ') {
                return Some(rest);
            }
        }
    }
    None
}

pub(crate) fn fold_initial_alef(word: &str) -> String {
    let mut chars = word.chars();
    let Some(first) = chars.next() else {
        return String::new();
    };
    let head = match first {
        'أ' | 'إ' | 'آ' => 'ا',
        other => other,
    };
    let mut out = String::with_capacity(word.len());
    out.push(head);
    out.extend(chars);
    out
}
