//! Deterministic Arabic verification engine (Layer 0 + Layer 1).
//!
//! Guarantees:
//! - ZERO edits inside protected spans (code, URLs, emails, Quranic ornate brackets,
//!   poetry lines, and direct quotations when `protect_quotes` is true).
//! - Separates hard errors (`L1`, `error`) from warnings (`warning`) and editorial /
//!   novel consistency advisories (`L3`, `style_advisory`).
//! - Preserves exact Unicode scalar (`char`), UTF-16, and 1-based `(line, col)` spans.

use std::collections::{BTreeMap, HashMap, HashSet};
use std::sync::{Arc, OnceLock};

use regex::Regex;
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

use crate::brain_a::BrainA;
use crate::db::{LisanDb, RuleRecord, SourceCitation};
use crate::grammar::check_grammar;
use crate::morph::MorphAnalyzer;
use crate::normalize::{
    diacritic_density, fold_homoglyph, is_arabic_letter, is_homoglyph, is_presentation_form,
    normalize_plain, normalize_search,
};
use crate::oov::{is_attested, suggest_oov_fix};
use crate::spans::{
    find_protected_ranges, find_unbracketed_quran_ranges, is_protected,
    materialize_protected_spans, merge_ranges, OffsetIndex, ProtectedSpan, TextSpan,
};
use unicode_normalization::UnicodeNormalization;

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

#[derive(Deserialize)]
struct RulePayload {
    #[serde(default)]
    wrong: Vec<String>,
    right: Option<String>,
    #[serde(default)]
    right_map: HashMap<String, String>,
    regex: Option<String>,
    #[serde(default = "default_group")]
    capture_group: usize,
}

fn default_group() -> usize {
    1
}

struct CompiledRegexRule {
    rule: RuleRecord,
    regex: Regex,
    capture_group: usize,
    right: Option<String>,
}

pub struct RuleEngine {
    rules_by_id: HashMap<String, RuleRecord>,
    /// Lookup key (`normalize_plain(wrong)`) -> list of (rule, replacement).
    exact_map: HashMap<String, Vec<(RuleRecord, String)>>,
    regex_rules: Vec<CompiledRegexRule>,
    /// Layer 2 / Layer 3 / Brain A runtime data (optional; empty in pure-L1 unit tests).
    db: Option<Arc<LisanDb>>,
    morph: Arc<MorphAnalyzer>,
    brain_a: Arc<BrainA>,
    quran_n4: HashSet<u64>,
    quran_n5: HashSet<u64>,
    known_forms: HashSet<u64>,
    default_glossary: Vec<String>,
}

impl RuleEngine {
    pub fn from_rules(rules: Vec<RuleRecord>) -> Self {
        let mut rules_by_id = HashMap::new();
        let mut exact_map: HashMap<String, Vec<(RuleRecord, String)>> = HashMap::new();
        let mut regex_rules = Vec::new();

        for rule in rules {
            rules_by_id.insert(rule.rule_id.clone(), rule.clone());
            let Ok(payload) = serde_json::from_str::<RulePayload>(&rule.pattern_payload) else {
                continue;
            };
            match rule.pattern_type.as_str() {
                "exact_map" => {
                    for w in &payload.wrong {
                        let repl = payload
                            .right_map
                            .get(w)
                            .cloned()
                            .or_else(|| payload.right.clone());
                        if let Some(r) = repl {
                            let key = normalize_plain(w);
                            let bucket = exact_map.entry(key).or_default();
                            // Deduplicate variants that collapse to the same normalized key (e.g., الى / الـى).
                            if !bucket.iter().any(|(existing, _)| existing.rule_id == rule.rule_id) {
                                bucket.push((rule.clone(), r));
                            }
                        }
                    }
                }
                "regex" => {
                    if let Some(pat) = payload.regex {
                        if let Ok(re) = Regex::new(&pat) {
                            regex_rules.push(CompiledRegexRule {
                                rule: rule.clone(),
                                regex: re,
                                capture_group: payload.capture_group,
                                right: payload.right.filter(|s| !s.is_empty()),
                            });
                        }
                    }
                }
                _ => {}
            }
        }

        Self {
            rules_by_id,
            exact_map,
            regex_rules,
            db: None,
            morph: Arc::new(MorphAnalyzer::empty()),
            brain_a: Arc::new(BrainA::empty()),
            quran_n4: HashSet::new(),
            quran_n5: HashSet::new(),
            known_forms: HashSet::new(),
            default_glossary: Vec::new(),
        }
    }

    /// Attach Layer 2/3 runtime tables (MAQAM Quranic n-grams, attested surface_forms,
    /// full ALMOR MorphAnalyzer, dictionary tie-breaking handle, and optional glossary).
    pub fn with_layer2(
        mut self,
        db: Arc<LisanDb>,
        morph: Arc<MorphAnalyzer>,
        default_glossary: Vec<String>,
    ) -> Self {
        if let Ok((n4, n5)) = db.load_quran_ngrams() {
            self.quran_n4 = n4;
            self.quran_n5 = n5;
        }
        if let Ok(kf) = db.load_known_surface_hashes() {
            if kf.len() >= 10_000 {
                self.known_forms = kf;
            }
        }
        self.db = Some(db);
        self.morph = morph;
        self.default_glossary = default_glossary;
        self
    }

    /// Attach Brain A v2 statistical Viterbi disambiguator (`LSBA` binary).
    pub fn with_brain_a(mut self, brain_a: Arc<BrainA>) -> Self {
        self.brain_a = brain_a;
        self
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

    pub fn get_rule(&self, rule_id: &str) -> Option<&RuleRecord> {
        self.rules_by_id.get(rule_id)
    }

    pub fn rule_count(&self) -> usize {
        self.rules_by_id.len()
    }

    /// Collects canonical corrected forms from exact-map rules (used as fallback suggestions
    /// when external lexicon packs are not yet ingested).
    pub fn known_right_forms(&self) -> Vec<(String, String)> {
        let mut seen = HashSet::new();
        let mut out = Vec::new();
        for list in self.exact_map.values() {
            for (rule, right) in list {
                if seen.insert(right.clone()) {
                    out.push((right.clone(), rule.rule_id.clone()));
                }
            }
        }
        out
    }

    pub fn check_spelling(&self, text: &str, opts: &CheckOptions) -> CheckReport {
        self.run_checks(text, opts, CheckScope::Spelling)
    }

    pub fn check_style(&self, text: &str, opts: &CheckOptions) -> CheckReport {
        self.run_checks(text, opts, CheckScope::Style)
    }

    fn run_checks(&self, text: &str, opts: &CheckOptions, scope: CheckScope) -> CheckReport {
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

        static RE_AR_TOKEN: OnceLock<Regex> = OnceLock::new();
        let re_token = RE_AR_TOKEN.get_or_init(|| {
            Regex::new(r"[\u{0621}-\u{065F}\u{0670}\u{0671}\u{06A9}\u{06AA}\u{06BE}\u{06C1}\u{06C3}\u{06CC}\u{06CD}\u{06D0}\u{0640}\u{FB50}-\u{FD3D}\u{FD40}-\u{FDFF}\u{FE70}-\u{FEFF}]+").unwrap()
        });

        let mut findings = Vec::new();
        let mut arabic_tokens = 0usize;
        let mut prev_token: Option<(usize, usize, String)> = None;
        let mut initial_hamza_forms: BTreeMap<String, BTreeMap<String, usize>> = BTreeMap::new();
        let mut plain_counts: HashMap<String, usize> = HashMap::new();

        for m in re_token.find_iter(text) {
            let (s, e) = (m.start(), m.end());
            if is_protected(&protected, s, e) {
                prev_token = None;
                continue;
            }
            let raw = m.as_str();
            let plain = normalize_plain(raw);
            if plain.is_empty() || !plain.chars().any(is_arabic_letter) {
                continue;
            }
            arabic_tokens += 1;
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

            if glossary_plain.contains(&plain) {
                prev_token = Some((s, e, plain));
                continue;
            }

            if matches!(scope, CheckScope::Spelling) {
                // 1) Unicode homoglyph check (Persian/Urdu Kaf, Yeh, Heh)
                if raw.chars().any(is_homoglyph) {
                    if let Some(rule) = self.rules_by_id.get("OR.UNICODE_HOMOGLYPH") {
                        let fixed: String = raw.chars().map(fold_homoglyph).collect();
                        findings.push(make_finding(
                            rule,
                            idx.span_from_bytes(s, e),
                            raw.to_string(),
                            Some(fixed),
                            1.0,
                        ));
                    }
                }

                // 2) Unicode Presentation Forms check
                if raw.chars().any(is_presentation_form) {
                    if let Some(rule) = self.rules_by_id.get("OR.UNICODE_PRESENTATION_FORM") {
                        let fixed: String = raw
                            .chars()
                            .flat_map(|c| {
                                if is_presentation_form(c) {
                                    std::iter::once(c).nfkc().collect::<Vec<_>>()
                                } else {
                                    vec![c]
                                }
                            })
                            .collect();
                        findings.push(make_finding(
                            rule,
                            idx.span_from_bytes(s, e),
                            raw.to_string(),
                            Some(fixed),
                            1.0,
                        ));
                    }
                }

                // 3) Exact-map orthography rules
                let mut flagged_l1 = false;
                if let Some(entries) = self.exact_map.get(&plain) {
                    for (rule, right) in entries {
                        if rule.category == "orthography" {
                            // Never suggest replacing a word with itself.
                            if normalize_plain(right) != plain || right != &plain {
                                flagged_l1 = true;
                                let mut suggested = right.clone();
                                if plain == "انت" {
                                    if let Some(last_haraka) = raw
                                        .chars()
                                        .last()
                                        .filter(|c| matches!(c, '\u{064e}' | '\u{0650}'))
                                    {
                                        suggested.push(last_haraka);
                                    }
                                }
                                findings.push(make_finding(
                                    rule,
                                    idx.span_from_bytes(s, e),
                                    raw.to_string(),
                                    Some(suggested),
                                    1.0,
                                ));
                            }
                        }
                    }
                }

                // 3b) Wikidata-backed proper-noun initial-hamza check (`OH.HAMZA.PROPER_NOUN`):
                //     Catches famous hamza-dropped countries, cities, names & tech terms even when
                //     the bare-alef form leaked into `surface_forms` (`ابراهيم` -> `إبراهيم`,
                //     `المانيا` -> `ألمانيا`, `الاسكندرية` -> `الإسكندرية`, `بالمانيا` -> `بألمانيا`).
                //     Strictly guarded by `ALMOR`: never touches common verbs/nouns (`البيت`, `اختار`, `اجلس`).
                if !flagged_l1
                    && plain.chars().count() >= 5
                    && !plain.starts_with(['أ', 'إ', 'آ'])
                    && !plain.starts_with("لا")
                {
                    if let Some(ref db) = self.db {
                        // Never touch a word that is ALREADY a verified canonical Wikidata entity itself
                        // (blocks `باريس` -> `بإريس`, `فاطمة` -> `فأطمة`, `كاستر` -> `كإستر`).
                        if !db.is_attested_wikidata_entity(&plain) {
                            if let Some(wd_fix) = db.suggest_wikidata_hamza_with_min(&plain, 15) {
                                let wd_plain = normalize_plain(&wd_fix);
                                if wd_plain != plain {
                                    let an = self.morph.analyze(db, &plain, 12);
                                    let only_prop_or_empty =
                                        an.is_empty() || an.iter().all(|a| a.pos == "noun_prop");
                                    if only_prop_or_empty {
                                        flagged_l1 = true;
                                        findings.push(Finding {
                                            span: idx.span_from_bytes(s, e),
                                            original: raw.to_string(),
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
                                    }
                                }
                            }
                        }
                    }
                }

                // 4) Layer 2/3 OOV spellcheck against attested surface_forms + full ALMOR MorphAnalyzer
                //    + optional Wikidata Arabic KB (`CC0-1.0`, zero-RAM indexed SQLite sidecar)
                if !flagged_l1
                    && opts.include_oov
                    && !self.known_forms.is_empty()
                    && plain.chars().count() >= 3
                    && !is_attested(&plain, &self.known_forms)
                    && !self
                        .db
                        .as_ref()
                        .is_some_and(|db| self.morph.is_valid_word(db, &plain))
                    && !self
                        .db
                        .as_ref()
                        .is_some_and(|db| db.is_attested_wikidata_entity(&plain))
                {
                    let wd_hamza = self
                        .db
                        .as_ref()
                        .and_then(|db| db.suggest_wikidata_hamza(&plain));
                    let sug = wd_hamza.or_else(|| suggest_oov_fix(&plain, &self.known_forms));
                    findings.push(Finding {
                        span: idx.span_from_bytes(s, e),
                        original: raw.to_string(),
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
            } else {
                // Style scope: exact-map common errors & style advisories
                if let Some(entries) = self.exact_map.get(&plain) {
                    for (rule, right) in entries {
                        if rule.category != "orthography" {
                            if rule.severity == "style_advisory" && !opts.include_style_advisories {
                                continue;
                            }
                            findings.push(make_finding(
                                rule,
                                idx.span_from_bytes(s, e),
                                raw.to_string(),
                                Some(right.clone()),
                                if rule.severity == "error" { 1.0 } else { 0.85 },
                            ));
                        }
                    }
                }

                // Immediate duplicate word (e.g. `إلى إلى`, or hamza-variant `أشغل اشغل`)
                if let Some((_ps, pe, ref pplain)) = prev_token {
                    let is_exact_dup = pplain == &plain && plain.chars().count() >= 2;
                    let is_hamza_dup = !is_exact_dup
                        && plain.chars().count() >= 3
                        && normalize_search(pplain) == normalize_search(&plain);
                    if is_exact_dup || is_hamza_dup {
                        let between = &text[pe..s];
                        if !between.is_empty() && between.chars().all(|c| c == ' ' || c == '\t') {
                            if let Some(rule) = self.rules_by_id.get("STYLE.REPEAT_WORD") {
                                let prev_raw = &text[_ps..pe];
                                let suggested = if is_hamza_dup
                                    && prev_raw.contains(['أ', 'إ', 'آ'])
                                    && !raw.contains(['أ', 'إ', 'آ'])
                                {
                                    prev_raw.to_string()
                                } else {
                                    raw.to_string()
                                };
                                findings.push(make_finding(
                                    rule,
                                    idx.span_from_bytes(_ps, e),
                                    text[_ps..e].to_string(),
                                    Some(suggested),
                                    0.9,
                                ));
                            }
                        }
                    }
                }
            }

            prev_token = Some((s, e, plain));
        }

        if matches!(scope, CheckScope::Style) {
            // Regex rules (merged formulas, sawfa+lan, al-ghayr)
            for cr in &self.regex_rules {
                if cr.rule.severity == "style_advisory" && !opts.include_style_advisories {
                    continue;
                }
                for caps in cr.regex.captures_iter(text) {
                    let Some(gm) = caps.get(cr.capture_group) else {
                        continue;
                    };
                    if is_protected(&protected, gm.start(), gm.end()) {
                        continue;
                    }
                    let orig = gm.as_str().to_string();
                    let suggestion = cr.right.clone().or_else(|| {
                        if cr.rule.rule_id == "PC.QMARK_PERIOD" {
                            return orig.strip_suffix('.').map(str::to_string);
                        }
                        if cr.rule.rule_id == "STYLE.AL_GHAYR_MODIFIER" {
                            // e.g. "الغير مقبول" -> "غير المقبول"
                            let mut parts = orig.split_whitespace();
                            let _ = parts.next();
                            if let Some(adj) = parts.next() {
                                let fixed_adj = if adj.starts_with("ال") {
                                    adj.to_string()
                                } else {
                                    format!("ال{adj}")
                                };
                                return Some(format!("غير {fixed_adj}"));
                            }
                        }
                        None
                    });
                    findings.push(make_finding(
                        &cr.rule,
                        idx.span_from_bytes(gm.start(), gm.end()),
                        orig,
                        suggestion,
                        if cr.rule.severity == "error" { 0.99 } else { 0.85 },
                    ));
                }
            }

            // Punctuation, spacing, and detached conjunction waw built-in rules
            self.check_punctuation_and_waw(text, &idx, &protected, &mut findings);

            // Standalone, toggleable Layer 4 deterministic grammar rules (`GR.*`, L2/L3)
            if opts.include_grammar && self.morph.is_enabled() {
                if let Some(ref db) = self.db {
                    let g_hits = check_grammar(text, &idx, &protected, db, &self.morph, &self.brain_a, &glossary_plain);
                    findings.extend(g_hits);
                }
            }

            // Document / novel consistency checks (advisory L3)
            if opts.include_style_advisories {
                self.check_consistency(
                    text,
                    &idx,
                    &plain_counts,
                    &initial_hamza_forms,
                    &mut findings,
                );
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

    fn check_punctuation_and_waw(
        &self,
        text: &str,
        idx: &OffsetIndex<'_>,
        protected: &[crate::spans::ByteRange],
        findings: &mut Vec<Finding>,
    ) {
        // 1) ASCII , ; ? adjacent to Arabic characters
        if let Some(rule) = self.rules_by_id.get("PC.SCRIPT_MISMATCH") {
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
        if let Some(rule) = self.rules_by_id.get("PC.SPACE_BEFORE_PUNCT") {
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
        if let Some(rule) = self.rules_by_id.get("PC.DUPLICATE_MARK") {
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
        if let Some(rule) = self.rules_by_id.get("SP.WAW.DETACHED") {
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

    fn check_consistency(
        &self,
        text: &str,
        idx: &OffsetIndex<'_>,
        plain_counts: &HashMap<String, usize>,
        initial_hamza_forms: &BTreeMap<String, BTreeMap<String, usize>>,
        findings: &mut Vec<Finding>,
    ) {
        // 1) Mixed Academy-accepted hamza doublets (e.g., مسؤول vs مسئول, including proclitic و/ف/ب/ل/ك)
        if let Some(rule) = self.rules_by_id.get("CONS.HAMZA_DOUBLET_MIX") {
            let count_with_clitics = |target: &str| -> usize {
                let mut total = plain_counts.get(target).copied().unwrap_or(0);
                for prefix in ['و', 'ف', 'ب', 'ل', 'ك'] {
                    let prefixed = format!("{prefix}{target}");
                    total += plain_counts.get(&prefixed).copied().unwrap_or(0);
                }
                total
            };
            const DOUBLETS: &[(&str, &str)] = &[
                ("مسؤول", "مسئول"),
                ("شؤون", "شئون"),
                ("مئة", "مائة"),
                ("رؤوس", "رؤس"),
                ("يقرؤون", "يقرأون"),
            ];
            for &(a, b) in DOUBLETS {
                let ca = count_with_clitics(a);
                let cb = count_with_clitics(b);
                if ca > 0 && cb > 0 {
                    let pos = text.find(b).or_else(|| text.find(a)).unwrap_or(0);
                    let matched = if text[pos..].starts_with(b) { b } else { a };
                    findings.push(make_finding(
                        rule,
                        idx.span_from_bytes(pos, pos + matched.len()),
                        format!("{a} ({ca}) / {b} ({cb})"),
                        Some(if ca >= cb { a.to_string() } else { b.to_string() }),
                        0.85,
                    ));
                }
            }
        }

        // 2) Mixed quote styles («...» alongside "...")
        if let Some(rule) = self.rules_by_id.get("CONS.QUOTE_STYLE_MIX") {
            let has_guil = text.contains('«') && text.contains('»');
            let has_ascii_q = text.matches('"').count() >= 2;
            if has_guil && has_ascii_q {
                let pos = text.find('"').unwrap_or(0);
                findings.push(make_finding(
                    rule,
                    idx.span_from_bytes(pos, pos + 1),
                    "«...» / \"...\"".to_string(),
                    Some("«...»".to_string()),
                    0.85,
                ));
            }
        }

        // 3) Same word/proper name appearing both with and without initial hamza
        if let Some(rule) = self.rules_by_id.get("CONS.NAME_HAMZA_DRIFT") {
            for forms in initial_hamza_forms.values() {
                if forms.len() > 1 {
                    let has_bare = forms.keys().any(|k| k.starts_with('ا'));
                    let has_hamza = forms
                        .keys()
                        .any(|k| k.starts_with('أ') || k.starts_with('إ') || k.starts_with('آ'));
                    if has_bare && has_hamza {
                        let summary: Vec<String> =
                            forms.iter().map(|(k, v)| format!("{k} ({v})")).collect();
                        let max_count = forms.values().copied().max().unwrap_or(0);
                        let tied: Vec<String> = forms
                            .iter()
                            .filter(|(_, &v)| v == max_count)
                            .map(|(k, _)| k.clone())
                            .collect();
                        let preferred = if tied.len() == 1 {
                            Some(tied[0].clone())
                        } else if let Some(ref db) = self.db {
                            db.pick_camel_preferred_form(&tied)
                        } else {
                            tied.into_iter().next()
                        };
                        let anchor = forms
                            .keys()
                            .find(|k| k.starts_with('ا'))
                            .and_then(|k| text.find(k.as_str()).map(|p| (p, k.len())));
                        let span = match anchor {
                            Some((p, len)) => idx.span_from_bytes(p, p + len),
                            None => idx.span_from_bytes(0, 0),
                        };
                        findings.push(make_finding(
                            rule,
                            span,
                            summary.join(" / "),
                            preferred,
                            0.8,
                        ));
                    }
                }
            }
        }
    }
}

enum CheckScope {
    Spelling,
    Style,
}

fn strip_alef_proclitic(word: &str) -> Option<&str> {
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

fn fold_initial_alef(word: &str) -> String {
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

fn make_finding(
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

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::LisanDb;
    use std::path::Path;

    fn test_engine() -> RuleEngine {
        let db_path = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("data")
            .join("lisan_core.db");
        let db = LisanDb::open_readonly(&db_path).expect("run python -m pipeline.build_db first");
        RuleEngine::from_rules(db.load_rules().expect("load rules"))
    }

    #[test]
    fn catches_orthography_and_shields_protected_spans() {
        let engine = test_engine();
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
        let engine = test_engine();
        let text = "كيف حالك? الخبز و الحليب و API. مسؤول عن المشروع ومسئول عن الجودة. إبراهيم و ابراهيم.";
        let report = engine.check_style(text, &CheckOptions::default());
        let ids: Vec<&str> = report.findings.iter().map(|f| f.rule_id.as_str()).collect();
        assert!(ids.contains(&"PC.SCRIPT_MISMATCH"));
        assert!(ids.contains(&"SP.WAW.DETACHED"));
        assert!(ids.contains(&"CONS.HAMZA_DOUBLET_MIX"));
        assert!(ids.contains(&"CONS.NAME_HAMZA_DRIFT"));
        // `و API` must NOT be flagged!
        assert!(!report
            .findings
            .iter()
            .any(|f| f.rule_id == "SP.WAW.DETACHED" && f.original.contains("API")));
    }

    #[test]
    fn respects_novel_glossary_whitelist() {
        let engine = test_engine();
        let opts = CheckOptions {
            glossary: vec!["المدرسه".to_string()],
            ..Default::default()
        };
        let report = engine.check_spelling("ذهب إلى المدرسه", &opts);
        assert!(report.findings.is_empty());
    }

    #[test]
    fn catches_common_errors_and_skips_valid_negatives() {
        let engine = test_engine();
        let r1 = engine.check_style("سوف لن يحضر انشاء الله", &CheckOptions::default());
        let ids: Vec<&str> = r1.findings.iter().map(|f| f.rule_id.as_str()).collect();
        assert!(ids.contains(&"XT.SAWFA_LAN"));
        assert!(ids.contains(&"MG.INSHAA_ALLAH"));

        let r2 = engine.check_style("حقوق الغير مصانة، إنشاء مبنى جديد.", &CheckOptions::default());
        assert!(r2.findings.is_empty());
    }

    #[test]
    fn compound_numbers_and_vocalized_hamza_do_not_false_positive() {
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("data");
        let core = base.join("lisan_core.db");
        let wd = base.join("packs").join("pack_wikidata_ar.db");
        if !core.exists() {
            return;
        }
        let packs: Vec<(&str, &Path)> = if wd.exists() { vec![("wikidata", &wd)] } else { vec![] };
        let db = Arc::new(LisanDb::open_readonly_with_packs(&core, &packs).unwrap());
        let morph = Arc::new(db.load_morph_analyzer().unwrap());
        let has_morph = morph.is_enabled();
        let rules = db.load_rules().unwrap();
        let engine = RuleEngine::from_rules(rules).with_layer2(Arc::clone(&db), morph, vec![]);

        // Compound numbers 11–19 MUST take accusative singular, NEVER GR.NUM.3_10_GENITIVE!
        let neg = engine.check_style(
            "عمره خمسة عشر عامًا، وكان له أحد عشر ولدًا، وإحدى عشرة بجعةً.",
            &CheckOptions::default(),
        );
        assert!(!neg.findings.iter().any(|f| f.rule_id == "GR.NUM.3_10_GENITIVE"));

        // Standalone 100/3-10 with erroneous accusative tanween MUST still fire when ALMOR tables are loaded!
        if has_morph {
            let pos = engine.check_style("جعل رحمته مائة جُزءًا.", &CheckOptions::default());
            assert!(pos.findings.iter().any(|f| f.rule_id == "GR.NUM.HUNDRED_THOUSAND_GENITIVE"));
        }

        // Explicit vocalization on hamza seat (`أَبْناءَها`) must be respected when only Brain A is queried.
        let voc = engine.check_style("عَرَّفَ أَبْناءَها النَّشاطَ البَحْرِيَّ.", &CheckOptions::default());
        assert!(!voc.findings.iter().any(|f| f.rule_id == "GR.HAMZA.CASE_PRONOUN"));

        // Verified Wikidata proper nouns (`باريس`, `فاطمة`, `كاستر`) MUST NOT be corrupted by proclitic stripping!
        if wd.exists() {
            let sp = engine.check_spelling("سافرت فاطمة إلى باريس مع كاستر.", &CheckOptions::default());
            assert!(!sp.findings.iter().any(|f| f.rule_id == "OH.HAMZA.PROPER_NOUN"));
            let sp_pos = engine.check_spelling("سافر ابراهيم إلى المانيا.", &CheckOptions::default());
            assert!(sp_pos.findings.iter().any(|f| f.rule_id == "OH.HAMZA.PROPER_NOUN" && f.original == "ابراهيم"));
            assert!(sp_pos.findings.iter().any(|f| f.rule_id == "OH.HAMZA.PROPER_NOUN" && f.original == "المانيا"));
        }
    }
}
