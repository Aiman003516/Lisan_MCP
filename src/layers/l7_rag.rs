//! Layer 7: Hybrid Heritage RAG (`FTS5 BM25` + Arabic root match + `FastText INT8` reranking).
//!
//! Hard zero-fabrication contract:
//! - Every returned item MUST carry a verbatim `excerpt_ar`, real `work_title_ar`,
//!   real `volume_page` citation (`surah/ayah`, `rule_id`, or lexicon loc), and SPDX `license`.
//! - License firewall strictly respected via `LisanDb::attached_pack_names()`:
//!   * `--commercial-strict` -> `pack_heritage_core.db` (`Apache-2.0` rules + `CC-BY-4.0` MAQAM)
//!     + isolated `wiktionary` (`CC-BY-SA-4.0`, unless `--no-sa`).
//!   * Outside `--commercial-strict` -> also searches `classical` (`GPL-3.0`) and `openiti_nc`
//!     (`CC-BY-NC-SA-4.0`) with explicit `ocr_warning = true` badge!

use std::collections::HashSet;
use std::sync::Arc;

use serde::{Deserialize, Serialize};

use crate::db::{HeritageRawRow, LisanDb, SourceCitation};
use crate::fasttext::FastText;
use crate::normalize::{is_arabic_letter, normalize_plain, normalize_search};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HeritageEvidence {
    pub excerpt_ar: String,
    pub work_title_ar: String,
    pub author_ar: String,
    pub volume_page: String,
    pub kind: String,
    pub ref_key: String,
    pub score: f64,
    pub ocr_warning: bool,
    pub source_citation: SourceCitation,
}

/// Pluggable contract for Layer 7 Hybrid Heritage RAG retrieval.
pub trait HeritageRagProvider: Send + Sync {
    fn id(&self) -> &'static str;
    fn is_configured(&self) -> bool;
    fn search_evidence(&self, query: &str, limit: usize) -> Vec<HeritageEvidence>;
    fn evidence_for_rule(&self, _rule_id: &str) -> Vec<HeritageEvidence> {
        Vec::new()
    }
}

/// Safe fallback stub guaranteeing zero fabricated citations when no pack is attached.
#[derive(Debug, Default)]
pub struct UnconfiguredRagStub;

impl HeritageRagProvider for UnconfiguredRagStub {
    fn id(&self) -> &'static str {
        "l7_rag_unconfigured"
    }

    fn is_configured(&self) -> bool {
        false
    }

    fn search_evidence(&self, _query: &str, _limit: usize) -> Vec<HeritageEvidence> {
        Vec::new()
    }
}

/// Production Layer 7 Hybrid Heritage RAG engine (`FTS5 BM25` + root match + `FastText INT8`).
pub struct HybridHeritageRag {
    db: Arc<LisanDb>,
    fasttext: Arc<FastText>,
}

impl HybridHeritageRag {
    pub fn new(db: Arc<LisanDb>, fasttext: Arc<FastText>) -> Self {
        Self { db, fasttext }
    }

    fn build_fts_query(query: &str) -> Option<(String, Vec<String>)> {
        let norm = normalize_search(query);
        let mut terms: Vec<String> = Vec::new();
        let mut seen: HashSet<String> = HashSet::new();
        for tok in norm.split(|c: char| !c.is_alphanumeric() && c != '_') {
            let t = tok.trim();
            if t.chars().count() >= 2 && t.chars().any(is_arabic_letter) && seen.insert(t.to_string())
            {
                terms.push(t.to_string());
                if terms.len() >= 10 {
                    break;
                }
            }
        }
        if terms.is_empty() {
            return None;
        }
        let fts = terms
            .iter()
            .map(|t| format!("\"{}\"", t.replace('"', "")))
            .collect::<Vec<_>>()
            .join(" OR ");
        Some((fts, terms))
    }

    /// Strict zero-fabrication verifier: drops any row lacking verbatim excerpt or citation.
    fn verify_and_convert(row: HeritageRawRow, score: f64) -> Option<HeritageEvidence> {
        if row.excerpt_ar.trim().is_empty()
            || row.work_title_ar.trim().is_empty()
            || row.volume_page.trim().is_empty()
            || row.license_spdx.trim().is_empty()
            || row.source_id.trim().is_empty()
        {
            return None;
        }
        let citation = SourceCitation {
            source_id: row.source_id,
            title: row.work_title_ar.clone(),
            reference: row.volume_page.clone(),
            license: row.license_spdx,
            trust_tier: row.trust_tier,
        };
        Some(HeritageEvidence {
            excerpt_ar: row.excerpt_ar,
            work_title_ar: row.work_title_ar,
            author_ar: row.author_ar,
            volume_page: row.volume_page,
            kind: row.kind,
            ref_key: row.ref_key,
            score: (score * 10000.0).round() / 10000.0,
            ocr_warning: row.ocr_warning,
            source_citation: citation,
        })
    }
}

impl HeritageRagProvider for HybridHeritageRag {
    fn id(&self) -> &'static str {
        "l7_hybrid_heritage_rag"
    }

    fn is_configured(&self) -> bool {
        self.db.has_heritage_pack()
            || self.db.has_pack("wiktionary")
            || self.db.has_pack("classical")
            || self.db.has_pack("openiti_nc")
    }

    fn search_evidence(&self, query: &str, limit: usize) -> Vec<HeritageEvidence> {
        if !self.is_configured() {
            return Vec::new();
        }
        let lim = limit.clamp(1, 25);
        let Some((fts_q, terms)) = Self::build_fts_query(query) else {
            return Vec::new();
        };

        let mut pool: Vec<HeritageRawRow> = Vec::new();
        // 1) Core permissive (`pack_heritage_core.db`: rules + MAQAM Imla'i 5,866 verses)
        pool.extend(self.db.search_heritage_core_fts(&fts_q, lim * 3));
        // 2) Optional isolated sidecars respecting `LicensePolicy`
        if self.db.has_pack("wiktionary") {
            pool.extend(self.db.search_lexicon_heritage_fts("wiktionary", &fts_q, lim));
        }
        if self.db.has_pack("classical") {
            pool.extend(self.db.search_lexicon_heritage_fts("classical", &fts_q, lim));
        }
        if self.db.has_pack("openiti_nc") {
            pool.extend(self.db.search_lexicon_heritage_fts("openiti_nc", &fts_q, lim));
        }

        let q_plain_words: Vec<String> = query
            .split_whitespace()
            .map(normalize_plain)
            .filter(|w| w.chars().count() >= 2)
            .collect();
        let q_refs: Vec<&str> = q_plain_words.iter().map(String::as_str).collect();

        let mut scored: Vec<HeritageEvidence> = Vec::new();
        let mut seen_keys: HashSet<(String, String)> = HashSet::new();
        for row in pool {
            if !seen_keys.insert((row.source_id.clone(), row.ref_key.clone())) {
                continue;
            }
            // Hybrid score: BM25 relevance + exact root/term overlap + FastText semantic similarity
            let bm25_norm: f64 = (1.0f64 / (1.0f64 + (-row.bm25_rank).max(0.0))).min(1.0);
            let bm25_pos = 1.0 - bm25_norm;
            let hay = normalize_search(&format!("{} {}", row.excerpt_ar, row.roots_hint));
            let term_hits = terms.iter().filter(|t| hay.contains(t.as_str())).count();
            let term_cov = (term_hits as f64) / (terms.len().max(1) as f64);

            let sem = if self.fasttext.is_enabled() {
                let d_words_owned: Vec<String> = row
                    .excerpt_ar
                    .split_whitespace()
                    .take(48)
                    .map(normalize_plain)
                    .filter(|w| w.chars().count() >= 2)
                    .collect();
                let d_refs: Vec<&str> = d_words_owned.iter().map(String::as_str).collect();
                self.fasttext.passage_similarity(&q_refs, &d_refs) as f64
            } else {
                0.0
            };

            let tier_bonus = match row.kind.as_str() {
                "rule" => 0.12,
                "quran_imlaay" => 0.08,
                "wiktionary" => 0.02,
                _ => 0.0,
            };
            let ocr_penalty = if row.ocr_warning { -0.05 } else { 0.0 };
            let final_score =
                (0.40 * bm25_pos + 0.35 * term_cov + 0.25 * sem + tier_bonus + ocr_penalty)
                    .max(0.0);

            if let Some(ev) = Self::verify_and_convert(row, final_score) {
                scored.push(ev);
            }
        }

        scored.sort_by(|a, b| {
            b.score
                .partial_cmp(&a.score)
                .unwrap_or(std::cmp::Ordering::Equal)
        });
        scored.truncate(lim);
        scored
    }

    fn evidence_for_rule(&self, rule_id: &str) -> Vec<HeritageEvidence> {
        if !self.db.has_heritage_pack() {
            return Vec::new();
        }
        self.db
            .get_heritage_by_ref(rule_id)
            .into_iter()
            .filter_map(|r| Self::verify_and_convert(r, 1.0))
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unconfigured_rag_stub_never_fabricates_citations() {
        let stub = UnconfiguredRagStub;
        assert!(!stub.is_configured());
        assert!(stub.search_evidence("حيث إنّ", 5).is_empty());
    }

    #[test]
    fn zero_fabrication_gate_drops_incomplete_rows() {
        let bad = HeritageRawRow {
            kind: "rule".to_string(),
            ref_key: "TEST".to_string(),
            work_title_ar: "كتاب".to_string(),
            author_ar: "مؤلف".to_string(),
            volume_page: "".to_string(), // missing citation loc -> MUST be dropped!
            excerpt_ar: "نص تجريبي".to_string(),
            roots_hint: "".to_string(),
            source_id: "test_src".to_string(),
            license_spdx: "Apache-2.0".to_string(),
            trust_tier: "authored_rules".to_string(),
            ocr_warning: false,
            bm25_rank: -1.0,
        };
        assert!(HybridHeritageRag::verify_and_convert(bad, 0.9).is_none());
    }
}
