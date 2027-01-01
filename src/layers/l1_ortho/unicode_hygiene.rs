//! Layer 1 Unicode hygiene checks (Persian/Urdu homoglyphs & presentation forms).

use std::collections::HashMap;

use unicode_normalization::UnicodeNormalization;

use crate::db::RuleRecord;
use crate::engine::{Finding, TokenItem};
use crate::layers::make_finding;
use crate::normalize::{fold_homoglyph, is_homoglyph, is_presentation_form};
use crate::spans::OffsetIndex;

pub fn check_unicode_hygiene(
    rules_by_id: &HashMap<String, RuleRecord>,
    idx: &OffsetIndex<'_>,
    tok: &TokenItem<'_>,
    out: &mut Vec<Finding>,
) {
    // 1) Unicode homoglyph check (Persian/Urdu Kaf, Yeh, Heh)
    if tok.raw.chars().any(is_homoglyph) {
        if let Some(rule) = rules_by_id.get("OR.UNICODE_HOMOGLYPH") {
            let fixed: String = tok.raw.chars().map(fold_homoglyph).collect();
            out.push(make_finding(
                rule,
                idx.span_from_bytes(tok.start, tok.end),
                tok.raw.to_string(),
                Some(fixed),
                1.0,
            ));
        }
    }

    // 2) Unicode Presentation Forms check
    if tok.raw.chars().any(is_presentation_form) {
        if let Some(rule) = rules_by_id.get("OR.UNICODE_PRESENTATION_FORM") {
            let fixed: String = tok
                .raw
                .chars()
                .flat_map(|c| {
                    if is_presentation_form(c) {
                        std::iter::once(c).nfkc().collect::<Vec<_>>()
                    } else {
                        vec![c]
                    }
                })
                .collect();
            out.push(make_finding(
                rule,
                idx.span_from_bytes(tok.start, tok.end),
                tok.raw.to_string(),
                Some(fixed),
                1.0,
            ));
        }
    }
}
