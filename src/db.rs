//! Read-only SQLite + FTS5 store (bundled `rusqlite`, zero external DLLs on Windows).

use std::collections::HashSet;
use std::path::Path;
use std::sync::Mutex;

use anyhow::{Context, Result};
use rusqlite::{params, Connection, OpenFlags};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

use crate::morph::{query_stems_from_conn, MorphAnalyzer, StemEntry};
use crate::normalize::{normalize_plain, normalize_search};
use crate::spans::fnv1a_64_str;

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
    pub source_citation: SourceCitation,
}

pub struct LisanDb {
    conn: Mutex<Connection>,
    attached_packs: Vec<String>,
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
        let conn = Connection::open_with_flags(
            path,
            OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX,
        )
        .with_context(|| format!("Failed to open Lisan SQLite DB at {}", path.display()))?;
        let _ = conn.execute_batch("PRAGMA query_only = ON; PRAGMA cache_size = -16000;");

        let mut attached_packs = Vec::new();
        for &(alias, ppath) in packs {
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
        })
    }

    pub fn has_classical_pack(&self) -> bool {
        self.attached_packs.iter().any(|p| p == "classical")
    }

    pub fn has_wikidata_pack(&self) -> bool {
        self.attached_packs.iter().any(|p| p == "wikidata")
    }

    pub fn attached_pack_names(&self) -> &[String] {
        &self.attached_packs
    }

    /// Return canonical Wikidata Arabic label if `word` (or proclitic+word like `بألمانيا`/`ولندن`)
    /// is a verified high-quality entity (`has_arwiki=1 AND sitelink_count>=3`, or `sitelink_count>=5`),
    /// AND no higher-sitelink hamza-initial sibling (`أ`/`إ`/`آ`) exists (blocking hamza-dropped typos
    /// like `ابراهيم` sl=2 when `إبراهيم` sl=201 exists!).
    pub fn is_attested_wikidata_entity(&self, plain: &str) -> bool {
        if !self.has_wikidata_pack() || plain.chars().count() < 3 {
            return false;
        }
        let conn = self.conn.lock().unwrap();
        let candidates = wikidata_stem_candidates(plain);
        let mut stmt_self = match conn.prepare_cached(
            "SELECT MAX(sitelink_count) FROM wikidata.entities
             WHERE label_plain = ?1 AND ((has_arwiki = 1 AND sitelink_count >= 3) OR sitelink_count >= 5)",
        ) {
            Ok(s) => s,
            Err(_) => return false,
        };
        for cand in candidates {
            let max_sl: Option<i64> = stmt_self
                .query_row(params![&cand], |r| r.get(0))
                .ok()
                .flatten();
            if let Some(sl) = max_sl {
                if let Some(rest) = cand.strip_prefix('ا') {
                    // Reject bare-alef entity if a stronger hamza-initial form exists in Wikidata.
                    let mut blocked = false;
                    for h in ['أ', 'إ', 'آ'] {
                        let alt = format!("{h}{rest}");
                        let alt_sl: Option<i64> = stmt_self
                            .query_row(params![&alt], |r| r.get(0))
                            .ok()
                            .flatten();
                        if alt_sl.is_some_and(|a| a >= sl) {
                            blocked = true;
                            break;
                        }
                    }
                    if blocked {
                        continue;
                    }
                }
                return true;
            }
        }
        false
    }

    /// Look up the highest-sitelink canonical hamza-initial spelling in Wikidata
    /// for a hamza-dropped proper noun (e.g. `ابراهيم` -> `إبراهيم`, `المانيا` -> `ألمانيا`,
    /// `الاسكندرية` -> `الإسكندرية`, `بالمانيا` -> `بألمانيا`).
    pub fn suggest_wikidata_hamza(&self, plain: &str) -> Option<String> {
        self.suggest_wikidata_hamza_with_min(plain, 3)
    }

    /// Strict variant requiring `sitelink_count >= min_sitelinks` (used by `OH.HAMZA.PROPER_NOUN`
    /// even when a hamza-dropped form leaked into `surface_forms`).
    pub fn suggest_wikidata_hamza_with_min(&self, plain: &str, min_sitelinks: i64) -> Option<String> {
        if !self.has_wikidata_pack() {
            return None;
        }
        // Try both direct `ا...` / `الـ + ا...` AND single proclitic `و/ف/ب/ل/ك` + `ا...`/`الـ + ا...`
        let mut candidates: Vec<(&str, &str)> = Vec::new();
        for pre in ["وال", "فال", "بال", "كال", "ال", "و", "ف", "ب", "ل", "ك", ""] {
            if pre.is_empty() {
                if let Some(rest) = plain.strip_prefix('ا') {
                    candidates.push(("", rest));
                }
            } else if let Some(after) = plain.strip_prefix(pre) {
                if let Some(rest) = after.strip_prefix('ا') {
                    candidates.push((pre, rest));
                }
            }
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn
            .prepare_cached(
                "SELECT label_ar, MAX(sitelink_count) FROM wikidata.entities
                 WHERE label_plain = ?1 AND ((has_arwiki = 1 AND sitelink_count >= ?2) OR sitelink_count >= ?3)",
            )
            .ok()?;
        let alt_min = min_sitelinks.max(5);
        for (prefix, stem) in candidates {
            if stem.chars().count() < 3 {
                continue;
            }
            let mut best: Option<(i64, String)> = None;
            for h in ['أ', 'إ', 'آ'] {
                let alt = format!("{h}{stem}");
                if let Ok((lbl, Some(sl))) = stmt.query_row(params![&alt, min_sitelinks, alt_min], |r| {
                    Ok((r.get::<_, String>(0)?, r.get::<_, Option<i64>>(1)?))
                }) {
                    if best.as_ref().is_none_or(|(bsl, _)| sl > *bsl) {
                        best = Some((sl, format!("{prefix}{lbl}")));
                    }
                }
            }
            if let Some((_, fixed)) = best {
                // Also try `prefix` itself on the full word for multi-word/definite entities (`الإسكندرية`, `الأردن`)
                return Some(fixed);
            }
            // If prefix contains `ال`, also probe `ال` + hamza + stem as the entity label itself (`الإسكندرية`)
            if let Some(base_pre) = prefix.strip_suffix("ال") {
                let mut best_al: Option<(i64, String)> = None;
                for h in ['أ', 'إ', 'آ'] {
                    let alt = format!("ال{h}{stem}");
                    if let Ok((lbl, Some(sl))) = stmt.query_row(params![&alt, min_sitelinks, alt_min], |r| {
                        Ok((r.get::<_, String>(0)?, r.get::<_, Option<i64>>(1)?))
                    }) {
                        if best_al.as_ref().is_none_or(|(bsl, _)| sl > *bsl) {
                            best_al = Some((sl, format!("{base_pre}{lbl}")));
                        }
                    }
                }
                if let Some((_, fixed)) = best_al {
                    return Some(fixed);
                }
            }
        }
        None
    }

    /// Count Wikidata Arabic entities (only when attached).
    pub fn wikidata_entity_count(&self) -> u64 {
        if !self.has_wikidata_pack() {
            return 0;
        }
        let conn = self.conn.lock().unwrap();
        conn.query_row("SELECT COUNT(*) FROM wikidata.entities", [], |r| r.get::<_, i64>(0))
            .unwrap_or(0)
            .max(0) as u64
    }

    pub fn load_morph_analyzer(&self) -> Result<MorphAnalyzer> {
        let conn = self.conn.lock().unwrap();
        MorphAnalyzer::load_from_conn(&conn)
    }

    pub fn query_morph_stems(&self, stem_key: &str) -> Result<Vec<StemEntry>> {
        let conn = self.conn.lock().unwrap();
        query_stems_from_conn(&conn, stem_key)
    }

    /// Load precomputed MAQAM FNV-1a 64-bit hashes into `(n4_uthmani_plain, n5_search)`.
    pub fn load_quran_ngrams(&self) -> Result<(HashSet<u64>, HashSet<u64>)> {
        let conn = self.conn.lock().unwrap();
        let exists: i64 = conn
            .query_row(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='quran_ngrams'",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        if exists == 0 {
            return Ok((HashSet::new(), HashSet::new()));
        }
        let mut stmt = conn.prepare("SELECT hash64, ngram_len FROM quran_ngrams")?;
        let rows = stmt.query_map([], |row| Ok((row.get::<_, i64>(0)? as u64, row.get::<_, i64>(1)?)))?;
        let mut n4 = HashSet::new();
        let mut n5 = HashSet::new();
        for r in rows {
            let (h, len) = r?;
            if len == 4 {
                n4.insert(h);
            } else {
                n5.insert(h);
            }
        }
        Ok((n4, n5))
    }

    /// Load all normalized plain surface forms + lexicon lemmas as FNV-1a 64-bit hashes
    /// for O(1) nanosecond OOV spellchecking in Layer 2.
    pub fn load_known_surface_hashes(&self) -> Result<HashSet<u64>> {
        let conn = self.conn.lock().unwrap();
        let mut set = HashSet::with_capacity(450_000);
        {
            let mut stmt = conn.prepare("SELECT form_plain FROM surface_forms")?;
            let rows = stmt.query_map([], |row| row.get::<_, String>(0))?;
            for r in rows {
                let s = r?;
                if !s.is_empty() {
                    set.insert(fnv1a_64_str(&s));
                }
            }
        }
        {
            let mut stmt = conn.prepare("SELECT lemma_plain FROM lexicon_entries")?;
            let rows = stmt.query_map([], |row| row.get::<_, String>(0))?;
            for r in rows {
                let s = r?;
                if !s.is_empty() && !s.contains(' ') {
                    set.insert(fnv1a_64_str(&s));
                }
            }
        }
        Ok(set)
    }

    /// Pick the dictionary-preferred spelling among tied `CONS.NAME_HAMZA_DRIFT` candidates.
    /// Prefers entries explicitly attested in `camel_morph_msa_v1` (with hamza if tied).
    pub fn pick_camel_preferred_form(&self, candidates: &[String]) -> Option<String> {
        if candidates.is_empty() {
            return None;
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn
            .prepare(
                "SELECT 1 FROM lexicon_entries
                 WHERE lemma_plain = ?1 AND source_id = 'camel_morph_msa_v1'
                 LIMIT 1",
            )
            .ok()?;
        let mut attested: Vec<String> = Vec::new();
        for c in candidates {
            let exists = stmt.query_map(params![c], |_| Ok(true)).ok()?.next().is_some();
            if exists {
                attested.push(c.clone());
            }
        }
        if attested.len() == 1 {
            return Some(attested.remove(0));
        }
        // If multiple attested (or none), try Wikidata sitelink counts before defaulting to hamza.
        let pool = if attested.is_empty() {
            candidates
        } else {
            &attested
        };
        if self.has_wikidata_pack() {
            let mut best_wd: Option<(i64, String)> = None;
            if let Ok(mut wstmt) = conn.prepare_cached(
                "SELECT MAX(sitelink_count) FROM wikidata.entities
                 WHERE label_plain = ?1 AND ((has_arwiki = 1 AND sitelink_count >= 3) OR sitelink_count >= 5)",
            ) {
                for c in pool {
                    if let Ok(Some(sl)) = wstmt.query_row(params![c], |r| r.get::<_, Option<i64>>(0)) {
                        if best_wd.as_ref().is_none_or(|(bsl, _)| sl > *bsl) {
                            best_wd = Some((sl, c.clone()));
                        }
                    }
                }
            }
            if let Some((_, winner)) = best_wd {
                return Some(winner);
            }
        }
        pool.iter()
            .find(|s| s.starts_with('أ') || s.starts_with('إ') || s.starts_with('آ'))
            .cloned()
            .or_else(|| pool.first().cloned())
    }

    pub fn load_rules(&self) -> Result<Vec<RuleRecord>> {
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn.prepare(
            "SELECT r.rule_id, r.category, r.areta_tag, r.arabigee_path, r.level, r.severity,
                    r.orthography_school, r.rule_title_ar, r.rule_explanation_ar,
                    r.pattern_type, r.pattern_payload, r.examples_json,
                    s.source_id, s.title_ar, r.source_ref_note, s.license_spdx, s.trust_tier
             FROM rules r
             JOIN sources s ON s.source_id = r.source_id
             ORDER BY r.rule_id",
        )?;
        let rows = stmt.query_map([], |row| {
            Ok(RuleRecord {
                rule_id: row.get(0)?,
                category: row.get(1)?,
                areta_tag: row.get(2)?,
                arabigee_path: row.get(3)?,
                level: row.get(4)?,
                severity: row.get(5)?,
                orthography_school: row.get(6)?,
                rule_title_ar: row.get(7)?,
                rule_explanation_ar: row.get(8)?,
                pattern_type: row.get(9)?,
                pattern_payload: row.get(10)?,
                examples_json: row.get(11)?,
                source_citation: SourceCitation {
                    source_id: row.get(12)?,
                    title: row.get(13)?,
                    reference: row.get(14)?,
                    license: row.get(15)?,
                    trust_tier: row.get(16)?,
                },
            })
        })?;

        let mut out = Vec::new();
        for r in rows {
            out.push(r?);
        }
        Ok(out)
    }

    pub fn get_rule(&self, rule_id: &str) -> Result<Option<RuleRecord>> {
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn.prepare(
            "SELECT r.rule_id, r.category, r.areta_tag, r.arabigee_path, r.level, r.severity,
                    r.orthography_school, r.rule_title_ar, r.rule_explanation_ar,
                    r.pattern_type, r.pattern_payload, r.examples_json,
                    s.source_id, s.title_ar, r.source_ref_note, s.license_spdx, s.trust_tier
             FROM rules r
             JOIN sources s ON s.source_id = r.source_id
             WHERE r.rule_id = ?1",
        )?;
        let mut rows = stmt.query_map(params![rule_id], |row| {
            Ok(RuleRecord {
                rule_id: row.get(0)?,
                category: row.get(1)?,
                areta_tag: row.get(2)?,
                arabigee_path: row.get(3)?,
                level: row.get(4)?,
                severity: row.get(5)?,
                orthography_school: row.get(6)?,
                rule_title_ar: row.get(7)?,
                rule_explanation_ar: row.get(8)?,
                pattern_type: row.get(9)?,
                pattern_payload: row.get(10)?,
                examples_json: row.get(11)?,
                source_citation: SourceCitation {
                    source_id: row.get(12)?,
                    title: row.get(13)?,
                    reference: row.get(14)?,
                    license: row.get(15)?,
                    trust_tier: row.get(16)?,
                },
            })
        })?;
        match rows.next() {
            Some(Ok(r)) => Ok(Some(r)),
            Some(Err(e)) => Err(e.into()),
            None => Ok(None),
        }
    }

    pub fn lexicon_entry_count(&self) -> Result<u64> {
        let conn = self.conn.lock().unwrap();
        let mut count: i64 =
            conn.query_row("SELECT COUNT(*) FROM lexicon_entries", [], |r| r.get(0))?;
        for alias in &self.attached_packs {
            if alias == "wikidata" {
                continue;
            }
            let sql = format!("SELECT COUNT(*) FROM {alias}.lexicon_entries");
            let extra: i64 = conn.query_row(&sql, [], |r| r.get(0)).unwrap_or(0);
            count += extra;
        }
        Ok(count.max(0) as u64)
    }

    pub fn lookup_lexicon(&self, query: &str, mode: &str, limit: usize) -> Result<Vec<LexiconEntry>> {
        let q_search = normalize_search(query.trim());
        if q_search.is_empty() {
            return Ok(Vec::new());
        }
        let lim = limit.clamp(1, 50) as i64;
        let conn = self.conn.lock().unwrap();

        let param_q = if mode == "exact" || mode == "root" {
            q_search.clone()
        } else {
            format!("\"{}\"", q_search.replace('"', ""))
        };

        let mut out = Vec::new();
        let per_pack_cap = (lim / (self.attached_packs.len() as i64 + 1)).max(2);
        // First grab fair share from main + each attached pack so every source can surface.
        if let Ok(mut main_hits) = query_lexicon_schema(&conn, "main", mode, &param_q, lim.min(per_pack_cap * 2)) {
            out.append(&mut main_hits);
        }
        for alias in &self.attached_packs {
            if out.len() as i64 >= lim {
                break;
            }
            let rem = (lim - out.len() as i64).min(per_pack_cap.max(2));
            if alias == "wikidata" {
                continue;
            }
            if let Ok(mut extra) = query_lexicon_schema(&conn, alias, mode, &param_q, rem) {
                out.append(&mut extra);
            }
        }
        // If still under limit, top up from main first, then Wikidata proper-noun KB (if attached).
        if (out.len() as i64) < lim {
            if let Ok(full_main) = query_lexicon_schema(&conn, "main", mode, &param_q, lim) {
                for item in full_main {
                    if out.len() as i64 >= lim {
                        break;
                    }
                    if !out.iter().any(|e| {
                        e.lemma_vocalized == item.lemma_vocalized
                            && e.source_citation.source_id == item.source_citation.source_id
                            && e.gloss_ar == item.gloss_ar
                            && e.gloss_en == item.gloss_en
                    }) {
                        out.push(item);
                    }
                }
            }
        }
        if (out.len() as i64) < lim && self.has_wikidata_pack() && mode != "root" {
            let rem = lim - out.len() as i64;
            if let Ok(mut wd_hits) = query_wikidata_entities(&conn, &normalize_plain(query.trim()), rem) {
                out.append(&mut wd_hits);
            }
        }
        out.truncate(lim as usize);
        Ok(out)
    }
}

fn query_lexicon_schema(
    conn: &Connection,
    schema: &str,
    mode: &str,
    param_q: &str,
    lim: i64,
) -> Result<Vec<LexiconEntry>> {
    let sql = match mode {
        "exact" => format!(
            "SELECT l.lemma_vocalized, l.lemma_plain, l.root_spaced, l.pattern_wazn,
                    l.pos, l.gender, l.number_cat, l.gloss_ar, l.gloss_en, l.citation_loc,
                    s.source_id, s.title_en, s.upstream_url, s.license_spdx, s.trust_tier
             FROM {schema}.lexicon_entries l
             JOIN {schema}.sources s ON s.source_id = l.source_id
             WHERE l.lemma_plain = ?1 OR l.lemma_search = ?1
             LIMIT ?2"
        ),
        "root" => format!(
            "SELECT l.lemma_vocalized, l.lemma_plain, l.root_spaced, l.pattern_wazn,
                    l.pos, l.gender, l.number_cat, l.gloss_ar, l.gloss_en, l.citation_loc,
                    s.source_id, s.title_en, s.upstream_url, s.license_spdx, s.trust_tier
             FROM {schema}.lexicon_entries l
             JOIN {schema}.sources s ON s.source_id = l.source_id
             LEFT JOIN {schema}.roots r ON r.root_id = l.root_id
             WHERE l.root_spaced = ?1 OR r.root_compact = ?1
             LIMIT ?2"
        ),
        _ => format!(
            "SELECT l.lemma_vocalized, l.lemma_plain, l.root_spaced, l.pattern_wazn,
                    l.pos, l.gender, l.number_cat, l.gloss_ar, l.gloss_en, l.citation_loc,
                    s.source_id, s.title_en, s.upstream_url, s.license_spdx, s.trust_tier
             FROM {schema}.lexicon_fts f
             JOIN {schema}.lexicon_entries l ON l.entry_id = f.rowid
             JOIN {schema}.sources s ON s.source_id = l.source_id
             WHERE lexicon_fts MATCH ?1
             LIMIT ?2"
        ),
    };

    let mut stmt = conn.prepare(&sql)?;
    let rows = stmt.query_map(params![param_q, lim], |row| {
        Ok(LexiconEntry {
            lemma_vocalized: row.get(0)?,
            lemma_plain: row.get(1)?,
            root_spaced: row.get(2)?,
            pattern_wazn: row.get(3)?,
            pos: row.get(4)?,
            gender: row.get(5)?,
            number_cat: row.get(6)?,
            gloss_ar: row.get(7)?,
            gloss_en: row.get(8)?,
            citation_loc: row.get(9)?,
            source_citation: SourceCitation {
                source_id: row.get(10)?,
                title: row.get(11)?,
                reference: row
                    .get::<_, Option<String>>(9)?
                    .unwrap_or(row.get::<_, String>(12)?),
                license: row.get(13)?,
                trust_tier: row.get(14)?,
            },
        })
    })?;

    let mut out = Vec::new();
    for r in rows {
        out.push(r?);
    }
    Ok(out)
}

fn wikidata_stem_candidates(plain: &str) -> Vec<String> {
    let mut cands = vec![plain.to_string()];
    for pre in ["وال", "فال", "بال", "كال", "لل", "و", "ف", "ب", "ل", "ك"] {
        if let Some(rest) = plain.strip_prefix(pre) {
            if rest.chars().count() >= 3 {
                cands.push(rest.to_string());
                if matches!(pre, "لل" | "و" | "ف" | "ب" | "ل" | "ك") && !rest.starts_with("ال") {
                    cands.push(format!("ال{rest}"));
                }
            }
        }
    }
    cands
}

fn query_wikidata_entities(conn: &Connection, plain_q: &str, lim: i64) -> Result<Vec<LexiconEntry>> {
    if plain_q.is_empty() {
        return Ok(Vec::new());
    }
    let mut stmt = conn.prepare_cached(
        "SELECT qid, label_ar, label_plain, desc_ar, p31, sitelink_count
         FROM wikidata.entities
         WHERE label_plain = ?1 AND ((has_arwiki = 1 AND sitelink_count >= 3) OR sitelink_count >= 5)
         ORDER BY sitelink_count DESC
         LIMIT ?2",
    )?;
    let rows = stmt.query_map(params![plain_q, lim], |row| {
        let qid: String = row.get(0)?;
        let label_ar: String = row.get(1)?;
        let label_plain: String = row.get(2)?;
        let desc_ar: Option<String> = row.get(3)?;
        let p31: Option<String> = row.get(4)?;
        let sl: i64 = row.get(5)?;
        let mut gloss = desc_ar.filter(|s| !s.is_empty()).unwrap_or_default();
        if let Some(t) = p31.filter(|s| !s.is_empty()) {
            gloss = if gloss.is_empty() {
                format!("[type:{t}, sitelinks:{sl}]")
            } else {
                format!("{gloss} [type:{t}, sitelinks:{sl}]")
            };
        }
        Ok(LexiconEntry {
            lemma_vocalized: label_ar,
            lemma_plain: label_plain,
            root_spaced: None,
            pattern_wazn: None,
            pos: "prop_noun".to_string(),
            gender: None,
            number_cat: None,
            gloss_ar: (!gloss.is_empty()).then_some(gloss),
            gloss_en: None,
            citation_loc: Some(qid.clone()),
            source_citation: SourceCitation {
                source_id: "wikidata_ar".to_string(),
                title: "Wikidata Arabic Knowledge Base (CC0-1.0)".to_string(),
                reference: format!("https://www.wikidata.org/wiki/{qid}"),
                license: "CC0-1.0".to_string(),
                trust_tier: "core_permissive_kb".to_string(),
            },
        })
    })?;
    let mut out = Vec::new();
    for r in rows {
        out.push(r?);
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wikidata_sidecar_accepts_canonical_and_blocks_hamza_dropped_if_present() {
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("data");
        let core = base.join("lisan_core.db");
        let wd = base.join("packs").join("pack_wikidata_ar.db");
        if !core.exists() || !wd.exists() {
            return;
        }
        let db = LisanDb::open_readonly_with_packs(&core, &[("wikidata", &wd)]).unwrap();
        assert!(db.has_wikidata_pack());
        assert!(db.is_attested_wikidata_entity("ألمانيا"));
        assert!(db.is_attested_wikidata_entity("بألمانيا"));
        assert!(db.is_attested_wikidata_entity("إنستغرام"));
        assert!(db.is_attested_wikidata_entity("باريس"));
        assert!(db.is_attested_wikidata_entity("فاطمة"));
        assert!(db.is_attested_wikidata_entity("كاستر"));
        assert!(!db.is_attested_wikidata_entity("ابراهيم"));
        assert_eq!(db.suggest_wikidata_hamza("ابراهيم").as_deref(), Some("إبراهيم"));
        assert_eq!(db.suggest_wikidata_hamza("الاسكندرية").as_deref(), Some("الإسكندرية"));
        assert_eq!(db.suggest_wikidata_hamza("الاردن").as_deref(), Some("الأردن"));
        assert!(!db.is_attested_wikidata_entity("المغادرت"));
        let hits = db.lookup_lexicon("إنستغرام", "exact", 5).unwrap();
        assert!(hits.iter().any(|h| h.source_citation.source_id == "wikidata_ar"));
    }
}
