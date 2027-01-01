//! Layer 5: Unified read-only lexicon & semantic-relations lookup facade.

use serde::Serialize;

use crate::db::{LexiconEntry, LisanDb, SemanticRelation};
use crate::normalize::{normalize_plain, normalize_search};

#[derive(Debug, Serialize)]
pub struct LexiconLookupResult {
    pub query: String,
    pub normalized_plain: String,
    pub normalized_search: String,
    pub mode: String,
    pub lexicon_entries_installed: u64,
    pub found: bool,
    pub entries: Vec<LexiconEntry>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub semantic_relations: Vec<SemanticRelation>,
    pub note: Option<String>,
}

/// Search `lisan_core.db`, attached lexicon sidecars, and optional ConceptNet relations.
pub fn lookup_lexicon(
    db: &LisanDb,
    query: &str,
    mode: &str,
    limit: usize,
) -> anyhow::Result<LexiconLookupResult> {
    let clamped = limit.clamp(1, 50);
    let installed = db.lexicon_entry_count()?;
    let entries = db.lookup_lexicon(query, mode, clamped)?;
    let norm_plain = normalize_plain(query);
    let semantic_relations = if mode != "root" {
        db.query_conceptnet_relations(&norm_plain, 12)
    } else {
        Vec::new()
    };
    let note = if installed == 0 {
        Some("No external lexicon pack ingested yet. Ingest verified permissive packs (e.g. CAMeL Morph MSA v1.0 CC-BY-4.0, Arabic WordNet 4.x CC-BY-4.0, Ayaspell MPL-1.1) via pipeline/build_db.py.".to_string())
    } else if entries.is_empty() && semantic_relations.is_empty() {
        Some("No matching entry found in installed local lexicon packs.".to_string())
    } else {
        None
    };

    Ok(LexiconLookupResult {
        normalized_plain: norm_plain,
        normalized_search: normalize_search(query),
        query: query.to_string(),
        mode: mode.to_string(),
        lexicon_entries_installed: installed,
        found: !entries.is_empty() || !semantic_relations.is_empty(),
        entries,
        semantic_relations,
        note,
    })
}
