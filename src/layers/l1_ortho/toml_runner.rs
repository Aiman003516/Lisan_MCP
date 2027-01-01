//! Compiled TOML rule runner: exact-map orthography/style, regex rules, and duplicate-word checks.

use std::collections::HashMap;
use std::sync::Arc;

use regex::Regex;
use serde::Deserialize;

use crate::db::RuleRecord;
use crate::engine::{CheckContext, Finding, TokenItem};
use crate::layers::make_finding;
use crate::normalize::{normalize_plain, normalize_search};
use crate::spans::is_protected;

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

pub struct CompiledRegexRule {
    pub rule: RuleRecord,
    pub regex: Regex,
    pub capture_group: usize,
    pub right: Option<String>,
}

/// Shared compiled TOML rule set used by `L1OrthoLayer` and `L3StyleRulesLayer`.
pub struct CompiledRules {
    pub rules_by_id: HashMap<String, RuleRecord>,
    pub exact_map: HashMap<String, Vec<(RuleRecord, String)>>,
    pub regex_rules: Vec<CompiledRegexRule>,
}

impl CompiledRules {
    pub fn compile(rules: Vec<RuleRecord>) -> Arc<Self> {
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
                            if !bucket
                                .iter()
                                .any(|(existing, _)| existing.rule_id == rule.rule_id)
                            {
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

        Arc::new(Self {
            rules_by_id,
            exact_map,
            regex_rules,
        })
    }

    pub fn known_right_forms(&self) -> Vec<(String, String)> {
        let mut seen = std::collections::HashSet::new();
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

    /// Runs exact-map orthography rules for a single token. Returns `true` if flagged.
    pub fn check_ortho_exact(
        &self,
        ctx: &CheckContext<'_>,
        tok: &TokenItem<'_>,
        out: &mut Vec<Finding>,
    ) -> bool {
        let mut flagged = false;
        if let Some(entries) = self.exact_map.get(&tok.plain) {
            for (rule, right) in entries {
                if rule.category == "orthography"
                    && (normalize_plain(right) != tok.plain || right != &tok.plain)
                {
                    flagged = true;
                    let mut suggested = right.clone();
                    if tok.plain == "انت" {
                        if let Some(last_haraka) = tok
                            .raw
                            .chars()
                            .last()
                            .filter(|c| matches!(c, '\u{064e}' | '\u{0650}'))
                        {
                            suggested.push(last_haraka);
                        }
                    }
                    out.push(make_finding(
                        rule,
                        ctx.idx.span_from_bytes(tok.start, tok.end),
                        tok.raw.to_string(),
                        Some(suggested),
                        1.0,
                    ));
                }
            }
        }
        flagged
    }

    /// Runs non-orthography exact-map rules, immediate duplicate-word checks, and regex rules.
    pub fn run_style_rules(&self, ctx: &CheckContext<'_>, out: &mut Vec<Finding>) {
        let mut prev_tok: Option<&TokenItem<'_>> = None;
        for tok in ctx.tokens {
            if ctx.glossary_plain.contains(&tok.plain) {
                prev_tok = Some(tok);
                continue;
            }
            if let Some(entries) = self.exact_map.get(&tok.plain) {
                for (rule, right) in entries {
                    if rule.category != "orthography" {
                        if rule.severity == "style_advisory" && !ctx.opts.include_style_advisories {
                            continue;
                        }
                        out.push(make_finding(
                            rule,
                            ctx.idx.span_from_bytes(tok.start, tok.end),
                            tok.raw.to_string(),
                            Some(right.clone()),
                            if rule.severity == "error" { 1.0 } else { 0.85 },
                        ));
                    }
                }
            }

            // Immediate duplicate word (e.g. `إلى إلى`, or hamza-variant `أشغل اشغل`)
            if let Some(prev) = prev_tok {
                let is_exact_dup = prev.plain == tok.plain && tok.plain.chars().count() >= 2;
                let is_hamza_dup = !is_exact_dup
                    && tok.plain.chars().count() >= 3
                    && normalize_search(&prev.plain) == normalize_search(&tok.plain);
                if is_exact_dup || is_hamza_dup {
                    let between = &ctx.text[prev.end..tok.start];
                    if !between.is_empty() && between.chars().all(|c| c == ' ' || c == '\t') {
                        if let Some(rule) = self.rules_by_id.get("STYLE.REPEAT_WORD") {
                            let suggested = if is_hamza_dup
                                && prev.raw.contains(['أ', 'إ', 'آ'])
                                && !tok.raw.contains(['أ', 'إ', 'آ'])
                            {
                                prev.raw.to_string()
                            } else {
                                tok.raw.to_string()
                            };
                            out.push(make_finding(
                                rule,
                                ctx.idx.span_from_bytes(prev.start, tok.end),
                                ctx.text[prev.start..tok.end].to_string(),
                                Some(suggested),
                                0.9,
                            ));
                        }
                    }
                }
            }

            prev_tok = Some(tok);
        }

        // Regex rules (merged formulas, sawfa+lan, al-ghayr)
        for cr in &self.regex_rules {
            if cr.rule.severity == "style_advisory" && !ctx.opts.include_style_advisories {
                continue;
            }
            for caps in cr.regex.captures_iter(ctx.text) {
                let Some(gm) = caps.get(cr.capture_group) else {
                    continue;
                };
                if is_protected(ctx.protected, gm.start(), gm.end()) {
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
                out.push(make_finding(
                    &cr.rule,
                    ctx.idx.span_from_bytes(gm.start(), gm.end()),
                    orig,
                    suggestion,
                    if cr.rule.severity == "error" { 0.99 } else { 0.85 },
                ));
            }
        }
    }
}
