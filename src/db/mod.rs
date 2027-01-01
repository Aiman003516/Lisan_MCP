//! Read-only SQLite + FTS5 storage layer split cleanly into:
//! - `db::mod`: `LisanDb` lifecycle, `LicensePolicy`, shared DTO types, and sidecar attachment.
//! - `db::core`: `lisan_core.db` queries (rules, ALMOR morph, MAQAM n-grams, surface_forms, lexicon).
//! - `db::sidecars`: isolated optional sidecars (`wikidata`, `geonames`, `camel_freq`, `conceptnet`,
//!   `gulf`, `arwiki`, `wiktionary`, `classical`, `openiti_nc`).

mod core;
mod sidecars;

pub use sidecars::HeritageRawRow;

use std::path::Path;
use std::sync::Mutex;

use anyhow::{Context, Result};
use rusqlite::{params, Connection, OpenFlags};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct SourceCitation {
    pub source_id: String,
    pub title: String,
    pub reference: String,
    pub license: String,
    pub trust_tier: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct RuleRecord {
    pub rule_id: String,
    pub category: String,
    pub areta_tag: String,
    pub arabigee_path: String,
    pub level: String,
    pub severity: String,
    pub orthography_school: String,
    pub rule_title_ar: String,
    pub rule_explanation_ar: String,
    pub pattern_type: String,
    pub pattern_payload: String,
    pub examples_json: String,
    pub source_citation: SourceCitation,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct LexiconEntry {
    pub lemma_vocalized: String,
    pub lemma_plain: String,
    pub root_spaced: Option<String>,
    pub pattern_wazn: Option<String>,
    pub pos: String,
    pub gender: Option<String>,
    pub number_cat: Option<String>,
    pub gloss_ar: Option<String>,
    pub gloss_en: Option<String>,
    pub citation_loc: Option<String>,
    #[serde(default, skip_serializing_if = "is_false")]
    pub ocr_warning: bool,
    pub source_citation: SourceCitation,
}

fn is_false(b: &bool) -> bool {
    !*b
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct RegisterStats {
    pub c_msa: i64,
    pub c_ca: i64,
    pub c_da: i64,
    pub da_msa_ratio: f64,
    pub register_label: String,
    pub license: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct SemanticRelation {
    pub rel: String,
    pub term: String,
    pub direction: String,
    pub weight: f64,
    pub source_id: String,
    pub license: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct GulfMatch {
    pub surface_plain: String,
    pub diac: String,
    pub lemma: Option<String>,
    pub pos: Option<String>,
    pub gloss: Option<String>,
    pub prc0: Option<String>,
    pub source_id: String,
    pub license: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct VerbPrepPmi {
    pub verb: String,
    pub prep: String,
    pub count: i64,
    pub pmi: f64,
    pub license: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct BigramPmi {
    pub w1: String,
    pub w2: String,
    pub count: i64,
    pub pmi: f64,
    pub license: String,
}

/// Commercial & copyleft license firewall controlling which sidecars may attach.
#[derive(Debug, Clone, Copy, Default)]
pub struct LicensePolicy {
    pub no_nc: bool,
    pub no_gpl: bool,
    pub no_sa: bool,
}

impl LicensePolicy {
    pub fn commercial_strict() -> Self {
        Self {
            no_nc: true,
            no_gpl: true,
            no_sa: false,
        }
    }

    pub fn allows_pack(&self, alias: &str) -> bool {
        match alias {
            "openiti_nc" => !self.no_nc,
            "classical" => !self.no_gpl,
            "wiktionary" | "camel_freq" | "conceptnet" | "arwiki" => !self.no_sa,
            _ => true,
        }
    }
}

pub(crate) const NON_LEXICON_SIDE_TABLES: &[&str] = &[
    "wikidata",
    "geonames",
    "camel_freq",
    "conceptnet",
    "gulf",
    "arwiki",
    "heritage",
];

pub struct LisanDb {
    pub(crate) conn: Mutex<Connection>,
    pub(crate) attached_packs: Vec<String>,
    policy: LicensePolicy,
}

impl LisanDb {
    pub fn open_readonly(path: &Path) -> Result<Self> {
        Self::open_readonly_with_packs(path, &[])
    }

    pub fn open_readonly_with_classical(path: &Path, classical_path: Option<&Path>) -> Result<Self> {
        match classical_path {
            Some(p) => Self::open_readonly_with_packs(path, &[("classical", p)]),
            None => Self::open_readonly_with_packs(path, &[]),
        }
    }

    pub fn open_readonly_with_packs(path: &Path, packs: &[(&str, &Path)]) -> Result<Self> {
        Self::open_readonly_with_policy(path, packs, LicensePolicy::default())
    }

    pub fn open_readonly_with_policy(
        path: &Path,
        packs: &[(&str, &Path)],
        policy: LicensePolicy,
    ) -> Result<Self> {
        let conn = Connection::open_with_flags(
            path,
            OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
        )
        .with_context(|| format!("Failed to open Lisan SQLite DB at {}", path.display()))?;
        let _ = conn.execute_batch("PRAGMA query_only = ON; PRAGMA cache_size = -16000;");

        let mut attached_packs = Vec::new();
        for &(alias, ppath) in packs {
            if !policy.allows_pack(alias) {
                continue;
            }
            if ppath.exists() {
                let norm = ppath.to_string_lossy().replace('\\', "/");
                let uri = format!("file:{}?mode=ro", norm.replace(' ', "%20"));
                let sql = format!("ATTACH DATABASE ?1 AS {alias}");
                if conn.execute(&sql, params![uri]).is_ok() {
                    attached_packs.push(alias.to_string());
                }
            }
        }

        Ok(Self {
            conn: Mutex::new(conn),
            attached_packs,
            policy,
        })
    }

    pub fn license_policy(&self) -> LicensePolicy {
        self.policy
    }

    pub fn attached_pack_names(&self) -> &[String] {
        &self.attached_packs
    }

    pub fn has_pack(&self, alias: &str) -> bool {
        self.attached_packs.iter().any(|p| p == alias)
    }

    pub fn has_classical_pack(&self) -> bool {
        self.has_pack("classical")
    }

    pub fn has_wikidata_pack(&self) -> bool {
        self.has_pack("wikidata")
    }

    pub fn has_geonames_pack(&self) -> bool {
        self.has_pack("geonames")
    }

    pub fn has_camel_freq_pack(&self) -> bool {
        self.has_pack("camel_freq")
    }

    pub fn has_conceptnet_pack(&self) -> bool {
        self.has_pack("conceptnet")
    }

    pub fn has_gulf_pack(&self) -> bool {
        self.has_pack("gulf")
    }

    pub fn has_arwiki_pack(&self) -> bool {
        self.has_pack("arwiki")
    }

    pub fn has_heritage_pack(&self) -> bool {
        self.has_pack("heritage")
    }
}
