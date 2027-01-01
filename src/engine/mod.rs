//! Modular verification engine (`L0 -> L7`).

pub mod layer;

pub use layer::{
    arabic_token_regex, CheckContext, CheckOptions, CheckReport, CheckScope, EnabledLayers,
    Finding, LayerPipeline, TextStats, TokenItem, VerificationLayer,
};
