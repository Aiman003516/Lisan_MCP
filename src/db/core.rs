//! Core `lisan_core.db` queries (rules, ALMOR morphology, MAQAM n-grams, surface_forms, FTS5 lexicon).

use std::collections::HashSet;

use anyhow::Result;
use rusqlite::{params, Connection};

use crate::morph::{query_stems_from_conn, MorphAnalyzer, StemEntry};
use crate::normalize::{normalize_plain, normalize_search};
use crate::spans::fnv1a_64_str;

use super::sidecars::{query_geonames_entities, query_wikidata_entities};
use super::{LexiconEntry, LisanDb, RuleRecord, SourceCitation, NON_LEXICON_SIDE_TABLES};

impl LisanDb {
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
    /// for O(1) nanosecond OOV spellchecking.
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
    /// Prefers entries explicitly attested in `camel_morph_msa_v1` (then Wikidata sitelinks).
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
        let pool = if attested.is_empty() { candidates } else { &attested };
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
        let rows = stmt.query_map([], map_rule_row)?;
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
        let mut rows = stmt.query_map(params![rule_id], map_rule_row)?;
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
            if NON_LEXICON_SIDE_TABLES.contains(&alias.as_str()) {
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
        if let Ok(mut main_hits) =
            query_lexicon_schema(&conn, "main", mode, &param_q, lim.min(per_pack_cap * 2))
        {
            out.append(&mut main_hits);
        }
        for alias in &self.attached_packs {
            if out.len() as i64 >= lim {
                break;
            }
            if NON_LEXICON_SIDE_TABLES.contains(&alias.as_str()) {
                continue;
            }
            let rem = (lim - out.len() as i64).min(per_pack_cap.max(2));
            if let Ok(mut extra) = query_lexicon_schema(&conn, alias, mode, &param_q, rem) {
                out.append(&mut extra);
            }
        }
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
        if (out.len() as i64) < lim && self.has_geonames_pack() && mode != "root" {
            let rem = lim - out.len() as i64;
            if let Ok(mut gn_hits) = query_geonames_entities(&conn, &normalize_plain(query.trim()), rem) {
                out.append(&mut gn_hits);
            }
        }
        out.truncate(lim as usize);
        Ok(out)
    }
}

fn map_rule_row(row: &rusqlite::Row<'_>) -> rusqlite::Result<RuleRecord> {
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
        let trust_tier: String = row.get(14)?;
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
            ocr_warning: trust_tier == "ocr_digitized" || schema == "openiti_nc",
            source_citation: SourceCitation {
                source_id: row.get(10)?,
                title: row.get(11)?,
                reference: row
                    .get::<_, Option<String>>(9)?
                    .unwrap_or(row.get::<_, String>(12)?),
                license: row.get(13)?,
                trust_tier,
            },
        })
    })?;

    let mut out = Vec::new();
    for r in rows {
        out.push(r?);
    }
    Ok(out)
}
