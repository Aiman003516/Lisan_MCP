//! Layer 1/2 orthography verification layer:
//! - `unicode_hygiene`: Persian/Urdu homoglyphs & presentation forms
//! - `toml_runner`: exact-map & regex rule runner
//! - `oov_proper_noun`: Wikidata proper-noun hamza + OOV spellchecking

pub mod oov_proper_noun;
pub mod toml_runner;
pub mod unicode_hygiene;

use std::sync::Arc;

use crate::engine::{CheckContext, CheckScope, Finding, VerificationLayer};
use oov_proper_noun::{check_oov_token, check_wikidata_proper_noun};
use toml_runner::CompiledRules;
use unicode_hygiene::check_unicode_hygiene;

pub struct L1OrthoLayer {
    compiled: Arc<CompiledRules>,
}

impl L1OrthoLayer {
    pub fn new(compiled: Arc<CompiledRules>) -> Self {
        Self { compiled }
    }
}

impl VerificationLayer for L1OrthoLayer {
    fn id(&self) -> &'static str {
        "l1_ortho"
    }

    fn level(&self) -> &'static str {
        "L1"
    }

    fn is_enabled(&self, ctx: &CheckContext<'_>) -> bool {
        ctx.enabled.l1_ortho && matches!(ctx.scope, CheckScope::Spelling | CheckScope::All)
    }

    fn run(&self, ctx: &CheckContext<'_>, out: &mut Vec<Finding>) {
        for tok in ctx.tokens {
            if ctx.glossary_plain.contains(&tok.plain) {
                continue;
            }
            check_unicode_hygiene(&self.compiled.rules_by_id, ctx.idx, tok, out);
            let mut flagged = self.compiled.check_ortho_exact(ctx, tok, out);
            if !flagged {
                flagged = check_wikidata_proper_noun(ctx, tok, out);
            }
            if !flagged {
                check_oov_token(ctx, tok, out);
            }
        }
    }
}
