//! Layer 2 document/novel consistency checks (`CONS.*`):
//! - Mixed Academy-accepted hamza doublets (including proclitic `و/ف/ب/ل/ك`)
//! - Mixed quote styles (`«...»` alongside `"..."`)
//! - Proper-name / initial-hamza spelling drift (with `CAMeL` dictionary tie-breaking)

use std::sync::Arc;

use crate::engine::{CheckContext, CheckScope, Finding, VerificationLayer};
use crate::layers::l1_ortho::toml_runner::CompiledRules;
use crate::layers::make_finding;

pub struct L2ConsistencyLayer {
    compiled: Arc<CompiledRules>,
}

impl L2ConsistencyLayer {
    pub fn new(compiled: Arc<CompiledRules>) -> Self {
        Self { compiled }
    }
}

impl VerificationLayer for L2ConsistencyLayer {
    fn id(&self) -> &'static str {
        "l2_consistency"
    }

    fn level(&self) -> &'static str {
        "L2"
    }

    fn is_enabled(&self, ctx: &CheckContext<'_>) -> bool {
        ctx.enabled.l2_consistency
            && ctx.opts.include_style_advisories
            && matches!(ctx.scope, CheckScope::Style | CheckScope::All)
    }

    fn run(&self, ctx: &CheckContext<'_>, out: &mut Vec<Finding>) {
        // 1) Mixed Academy-accepted hamza doublets (e.g., مسؤول vs مسئول, including proclitic و/ف/ب/ل/ك)
        if let Some(rule) = self.compiled.rules_by_id.get("CONS.HAMZA_DOUBLET_MIX") {
            let count_with_clitics = |target: &str| -> usize {
                let mut total = ctx.plain_counts.get(target).copied().unwrap_or(0);
                for prefix in ['و', 'ف', 'ب', 'ل', 'ك'] {
                    let prefixed = format!("{prefix}{target}");
                    total += ctx.plain_counts.get(&prefixed).copied().unwrap_or(0);
                }
                total
            };
            const DOUBLETS: &[(&str, &str)] = &[
                ("مسؤول", "مسئول"),
                ("مسؤولية", "مسئولية"),
                ("مسؤوليات", "مسئوليات"),
                ("شؤون", "شئون"),
                ("مئة", "مائة"),
                ("رؤوس", "رؤس"),
                ("يقرؤون", "يقرأون"),
            ];
            for &(a, b) in DOUBLETS {
                let ca = count_with_clitics(a);
                let cb = count_with_clitics(b);
                if ca > 0 && cb > 0 {
                    let pos = ctx.text.find(b).or_else(|| ctx.text.find(a)).unwrap_or(0);
                    let matched = if ctx.text[pos..].starts_with(b) { b } else { a };
                    out.push(make_finding(
                        rule,
                        ctx.idx.span_from_bytes(pos, pos + matched.len()),
                        format!("{a} ({ca}) / {b} ({cb})"),
                        Some(if ca >= cb { a.to_string() } else { b.to_string() }),
                        0.85,
                    ));
                }
            }
        }

        // 2) Mixed quote styles («...» alongside "...")
        if let Some(rule) = self.compiled.rules_by_id.get("CONS.QUOTE_STYLE_MIX") {
            let has_guil = ctx.text.contains('«') && ctx.text.contains('»');
            let has_ascii_q = ctx.text.matches('"').count() >= 2;
            if has_guil && has_ascii_q {
                let pos = ctx.text.find('"').unwrap_or(0);
                out.push(make_finding(
                    rule,
                    ctx.idx.span_from_bytes(pos, pos + 1),
                    "«...» / \"...\"".to_string(),
                    Some("«...»".to_string()),
                    0.85,
                ));
            }
        }

        // 3) Same word/proper name appearing both with and without initial hamza
        if let Some(rule) = self.compiled.rules_by_id.get("CONS.NAME_HAMZA_DRIFT") {
            for forms in ctx.initial_hamza_forms.values() {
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
                        } else if let Some(db) = ctx.db {
                            db.pick_camel_preferred_form(&tied)
                        } else {
                            tied.into_iter().next()
                        };
                        let anchor = forms
                            .keys()
                            .find(|k| k.starts_with('ا'))
                            .and_then(|k| ctx.text.find(k.as_str()).map(|p| (p, k.len())));
                        let span = match anchor {
                            Some((p, len)) => ctx.idx.span_from_bytes(p, p + len),
                            None => ctx.idx.span_from_bytes(0, 0),
                        };
                        out.push(make_finding(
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
