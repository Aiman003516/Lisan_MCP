//! Isolated sidecar pack queries (`wikidata`, `geonames`, `camel_freq`, `conceptnet`, `gulf`, `arwiki`).

use std::collections::HashSet;

use anyhow::Result;
use rusqlite::{params, Connection};

use super::{
    BigramPmi, GulfMatch, LexiconEntry, LisanDb, RegisterStats, SemanticRelation, SourceCitation,
    VerbPrepPmi,
};

/// Raw heritage row fetched from `pack_heritage_core.db` or attached lexicon sidecars.
#[derive(Debug, Clone)]
pub struct HeritageRawRow {
    pub kind: String,
    pub ref_key: String,
    pub work_title_ar: String,
    pub author_ar: String,
    pub volume_page: String,
    pub excerpt_ar: String,
    pub roots_hint: String,
    pub source_id: String,
    pub license_spdx: String,
    pub trust_tier: String,
    pub ocr_warning: bool,
    pub bm25_rank: f64,
}

impl LisanDb {
    /// Look up `(verb, prep)` PMI statistics from Arabic Wikipedia (`CC-BY-SA-4.0`, optional `--no-sa`).
    /// Strictly secondary to normative Cairo/Damascus Academy overrides.
    pub fn query_arwiki_verb_prep(&self, verb: &str, prep: &str) -> Option<VerbPrepPmi> {
        if !self.has_arwiki_pack() {
            return None;
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn
            .prepare_cached(
                "SELECT verb, prep, count, pmi FROM arwiki.verb_prep WHERE verb = ?1 AND prep = ?2 LIMIT 1",
            )
            .ok()?;
        stmt.query_row(params![verb, prep], |r| {
            Ok(VerbPrepPmi {
                verb: r.get(0)?,
                prep: r.get(1)?,
                count: r.get(2)?,
                pmi: r.get(3)?,
                license: "CC-BY-SA-4.0".to_string(),
            })
        })
        .ok()
    }

    pub fn top_arwiki_verb_preps(&self, verb: &str, limit: usize) -> Vec<VerbPrepPmi> {
        if !self.has_arwiki_pack() || verb.is_empty() {
            return Vec::new();
        }
        let lim = limit.clamp(1, 10) as i64;
        let conn = self.conn.lock().unwrap();
        let mut out = Vec::new();
        if let Ok(mut stmt) = conn.prepare_cached(
            "SELECT verb, prep, count, pmi FROM arwiki.verb_prep
             WHERE verb = ?1 AND count >= 30 AND pmi >= 2.0
             ORDER BY count DESC, pmi DESC
             LIMIT ?2",
        ) {
            if let Ok(rows) = stmt.query_map(params![verb, lim], |r| {
                Ok(VerbPrepPmi {
                    verb: r.get(0)?,
                    prep: r.get(1)?,
                    count: r.get(2)?,
                    pmi: r.get(3)?,
                    license: "CC-BY-SA-4.0".to_string(),
                })
            }) {
                for r in rows.flatten() {
                    out.push(r);
                }
            }
        }
        out
    }

    pub fn is_attested_arwiki_title(&self, plain: &str) -> bool {
        if !self.has_arwiki_pack() || plain.chars().count() < 3 {
            return false;
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = match conn.prepare_cached("SELECT 1 FROM arwiki.titles WHERE title = ?1 LIMIT 1") {
            Ok(s) => s,
            Err(_) => return false,
        };
        stmt.query_row(params![plain], |_| Ok(true)).ok().unwrap_or(false)
    }

    /// Look up Arabic Wikipedia bigram PMI (`CC-BY-SA-4.0`, optional `--no-sa`).
    pub fn query_arwiki_bigram(&self, w1: &str, w2: &str) -> Option<BigramPmi> {
        if !self.has_arwiki_pack() || w1.is_empty() || w2.is_empty() {
            return None;
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn
            .prepare_cached(
                "SELECT w1, w2, count, pmi FROM arwiki.bigrams WHERE w1 = ?1 AND w2 = ?2 LIMIT 1",
            )
            .ok()?;
        stmt.query_row(params![w1, w2], |r| {
            Ok(BigramPmi {
                w1: r.get(0)?,
                w2: r.get(1)?,
                count: r.get(2)?,
                pmi: r.get(3)?,
                license: "CC-BY-SA-4.0".to_string(),
            })
        })
        .ok()
    }

    /// Search `heritage.passages_fts` (`core_permissive`: rules + MAQAM Imla'i 5,866 verses).
    pub fn search_heritage_core_fts(&self, fts_query: &str, limit: usize) -> Vec<HeritageRawRow> {
        if !self.has_heritage_pack() || fts_query.trim().is_empty() {
            return Vec::new();
        }
        let lim = limit.clamp(1, 50) as i64;
        let conn = self.conn.lock().unwrap();
        let mut out = Vec::new();
        let sql = "SELECT p.kind, p.ref_key, p.work_title_ar, p.author_ar, p.volume_page,
                          p.excerpt_ar, p.roots_hint, p.source_id, p.license_spdx,
                          p.trust_tier, p.ocr_warning, bm25(passages_fts) AS rank
                   FROM heritage.passages_fts
                   JOIN heritage.passages p ON p.doc_id = passages_fts.rowid
                   WHERE passages_fts MATCH ?1
                   ORDER BY rank
                   LIMIT ?2";
        if let Ok(mut stmt) = conn.prepare_cached(sql) {
            if let Ok(rows) = stmt.query_map(params![fts_query, lim], |r| {
                Ok(HeritageRawRow {
                    kind: r.get(0)?,
                    ref_key: r.get(1)?,
                    work_title_ar: r.get(2)?,
                    author_ar: r.get(3)?,
                    volume_page: r.get(4)?,
                    excerpt_ar: r.get(5)?,
                    roots_hint: r.get(6)?,
                    source_id: r.get(7)?,
                    license_spdx: r.get(8)?,
                    trust_tier: r.get(9)?,
                    ocr_warning: r.get::<_, i64>(10)? != 0,
                    bm25_rank: r.get(11)?,
                })
            }) {
                for r in rows.flatten() {
                    out.push(r);
                }
            }
        }
        out
    }

    /// Exact `ref_key` lookup in `heritage.passages` (used to link `explain_rule` -> L7).
    pub fn get_heritage_by_ref(&self, ref_key: &str) -> Vec<HeritageRawRow> {
        if !self.has_heritage_pack() || ref_key.trim().is_empty() {
            return Vec::new();
        }
        let conn = self.conn.lock().unwrap();
        let mut out = Vec::new();
        let sql = "SELECT kind, ref_key, work_title_ar, author_ar, volume_page,
                          excerpt_ar, roots_hint, source_id, license_spdx,
                          trust_tier, ocr_warning
                   FROM heritage.passages
                   WHERE ref_key = ?1
                   LIMIT 3";
        if let Ok(mut stmt) = conn.prepare_cached(sql) {
            if let Ok(rows) = stmt.query_map(params![ref_key], |r| {
                Ok(HeritageRawRow {
                    kind: r.get(0)?,
                    ref_key: r.get(1)?,
                    work_title_ar: r.get(2)?,
                    author_ar: r.get(3)?,
                    volume_page: r.get(4)?,
                    excerpt_ar: r.get(5)?,
                    roots_hint: r.get(6)?,
                    source_id: r.get(7)?,
                    license_spdx: r.get(8)?,
                    trust_tier: r.get(9)?,
                    ocr_warning: r.get::<_, i64>(10)? != 0,
                    bm25_rank: -10.0,
                })
            }) {
                for r in rows.flatten() {
                    out.push(r);
                }
            }
        }
        out
    }

    /// Dynamically search isolated lexicon sidecars (`wiktionary` SA, `classical` GPL,
    /// `openiti_nc` NC with explicit `ocr_warning=true`) for Layer 7 Heritage RAG.
    pub fn search_lexicon_heritage_fts(
        &self,
        alias: &str,
        fts_query: &str,
        limit: usize,
    ) -> Vec<HeritageRawRow> {
        if !self.has_pack(alias) || fts_query.trim().is_empty() {
            return Vec::new();
        }
        let lim = limit.clamp(1, 20) as i64;
        let conn = self.conn.lock().unwrap();
        let mut out = Vec::new();
        let sql = format!(
            "SELECT e.lemma_plain, COALESCE(e.root_spaced, ''), COALESCE(e.gloss_ar, e.gloss_en, ''),
                    COALESCE(e.citation_loc, s.title_ar), s.title_ar, s.author_or_org,
                    s.source_id, s.license_spdx, s.trust_tier, bm25(lexicon_fts) AS rank
             FROM {alias}.lexicon_fts
             JOIN {alias}.lexicon_entries e ON e.entry_id = lexicon_fts.rowid
             JOIN {alias}.sources s ON s.source_id = e.source_id
             WHERE lexicon_fts MATCH ?1
             ORDER BY rank
             LIMIT ?2"
        );
        if let Ok(mut stmt) = conn.prepare(&sql) {
            if let Ok(rows) = stmt.query_map(params![fts_query, lim], |r| {
                let gloss: String = r.get(2)?;
                let trust: String = r.get(8)?;
                Ok(HeritageRawRow {
                    kind: alias.to_string(),
                    ref_key: r.get(0)?,
                    work_title_ar: r.get(4)?,
                    author_ar: r.get(5)?,
                    volume_page: r.get(3)?,
                    excerpt_ar: gloss.chars().take(420).collect(),
                    roots_hint: r.get(1)?,
                    source_id: r.get(6)?,
                    license_spdx: r.get(7)?,
                    ocr_warning: trust == "ocr_digitized" || alias == "openiti_nc",
                    trust_tier: trust,
                    bm25_rank: r.get(9)?,
                })
            }) {
                for r in rows.flatten() {
                    if !r.excerpt_ar.trim().is_empty() {
                        out.push(r);
                    }
                }
            }
        }
        out
    }

    /// Clean secondary geographical gazetteer check (`GeoNames CC-BY-4.0`).
    /// Filters out unpreferred Persian-script rows (`ک/ی`) to prevent homoglyph drift.
    pub fn is_attested_geonames_entity(&self, plain: &str) -> bool {
        if !self.has_geonames_pack() || plain.chars().count() < 3 {
            return false;
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = match conn.prepare_cached(
            "SELECT 1 FROM geonames.entities
             WHERE ar_plain = ?1
               AND (is_preferred = 1 OR (population >= 50000 AND ar_plain NOT GLOB '*[کی]*'))
             LIMIT 1",
        ) {
            Ok(s) => s,
            Err(_) => return false,
        };
        for cand in wikidata_stem_candidates(plain) {
            let hit = stmt.query_row(params![&cand], |_| Ok(true)).ok().unwrap_or(false);
            if hit {
                return true;
            }
        }
        false
    }

    /// Lookup MSA/CA/DA frequency & dialect ratio (`CAMeL Freq`, `CC-BY-SA-4.0` sidecar).
    pub fn query_register_stats(&self, plain: &str) -> Option<RegisterStats> {
        if !self.has_camel_freq_pack() || plain.is_empty() {
            return None;
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn
            .prepare_cached(
                "SELECT c_msa, c_ca, c_da, da_msa_ratio FROM camel_freq.freq WHERE word = ?1 LIMIT 1",
            )
            .ok()?;
        let (c_msa, c_ca, c_da, ratio): (i64, i64, i64, f64) = stmt
            .query_row(params![plain], |r| {
                Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?))
            })
            .ok()?;
        let label = if ratio >= 1.5 && c_da >= 500 {
            "dialect_dominant"
        } else if c_ca > c_msa && c_ca >= 500 {
            "classical_dominant"
        } else if c_msa >= 500 {
            "msa_dominant"
        } else {
            "low_freq"
        };
        Some(RegisterStats {
            c_msa,
            c_ca,
            c_da,
            da_msa_ratio: (ratio * 10000.0).round() / 10000.0,
            register_label: label.to_string(),
            license: "CC-BY-SA-4.0".to_string(),
        })
    }

    pub fn is_dialect_dominant(&self, plain: &str) -> Option<RegisterStats> {
        self.query_register_stats(plain)
            .filter(|s| s.register_label == "dialect_dominant")
    }

    /// Query ConceptNet Arabic semantic edges (`Synonym`, `Antonym`, `IsA`, `DerivedFrom`, `RelatedTo`).
    pub fn query_conceptnet_relations(&self, plain: &str, limit: usize) -> Vec<SemanticRelation> {
        if !self.has_conceptnet_pack() || plain.is_empty() {
            return Vec::new();
        }
        let lim = limit.clamp(1, 30) as i64;
        let conn = self.conn.lock().unwrap();
        let mut out: Vec<SemanticRelation> = Vec::new();
        let mut seen: HashSet<(String, String)> = HashSet::new();
        let sql = "SELECT rel, end_ar, weight, 'out' FROM conceptnet.edges
                   WHERE start_ar = ?1 AND end_lang = 'ar'
                   UNION ALL
                   SELECT rel, start_ar, weight, 'in' FROM conceptnet.edges
                   WHERE end_ar = ?1 AND start_lang = 'ar'
                   LIMIT ?2";
        if let Ok(mut stmt) = conn.prepare_cached(sql) {
            if let Ok(rows) = stmt.query_map(params![plain, lim * 2], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, f64>(2)?,
                    r.get::<_, String>(3)?,
                ))
            }) {
                for r in rows.flatten() {
                    let (rel, term, weight, direction) = r;
                    if term == plain || term.is_empty() {
                        continue;
                    }
                    let key = (rel.clone(), term.clone());
                    if seen.insert(key) {
                        out.push(SemanticRelation {
                            rel,
                            term,
                            direction,
                            weight,
                            source_id: "conceptnet_ar_sa".to_string(),
                            license: "CC-BY-SA-4.0".to_string(),
                        });
                    }
                    if out.len() >= lim as usize {
                        break;
                    }
                }
            }
        }
        out.sort_by(|a, b| {
            let rank = |s: &str| match s {
                "Synonym" => 0,
                "Antonym" => 1,
                "IsA" => 2,
                "DerivedFrom" => 3,
                "RelatedTo" => 4,
                _ => 5,
            };
            rank(&a.rel)
                .cmp(&rank(&b.rel))
                .then_with(|| b.weight.partial_cmp(&a.weight).unwrap_or(std::cmp::Ordering::Equal))
        });
        out.truncate(lim as usize);
        out
    }

    /// Look up Gulf Arabic morphological cache entry (`CALIMA-GLF-01`, `CC-BY-4.0`).
    pub fn lookup_gulf_form(&self, plain: &str) -> Option<GulfMatch> {
        if !self.has_gulf_pack() || plain.chars().count() < 2 {
            return None;
        }
        let conn = self.conn.lock().unwrap();
        let mut stmt = conn
            .prepare_cached(
                "SELECT surface_plain, diac, lemma, pos, gloss, prc0
                 FROM gulf.gulf_forms
                 WHERE surface_plain = ?1
                 ORDER BY CASE WHEN prc0 IN ('hAl_det', 'b_prog', 'l_prep') THEN 0 ELSE 1 END, id ASC
                 LIMIT 1",
            )
            .ok()?;
        let mut cands: Vec<&str> = vec![plain];
        for pre in ["و", "ف"] {
            if let Some(rest) = plain.strip_prefix(pre) {
                if rest.chars().count() >= 3 {
                    cands.push(rest);
                }
            }
        }
        for cand in cands {
            if let Ok(hit) = stmt.query_row(params![cand], |r| {
                Ok(GulfMatch {
                    surface_plain: r.get(0)?,
                    diac: r.get(1)?,
                    lemma: r.get(2)?,
                    pos: r.get(3)?,
                    gloss: r.get(4)?,
                    prc0: r.get(5)?,
                    source_id: "calima_glf_01".to_string(),
                    license: "CC-BY-4.0".to_string(),
                })
            }) {
                return Some(hit);
            }
        }
        None
    }

    /// Return whether `plain` is a verified canonical Wikidata entity (`sitelinks` guarded
    /// against bare-alef hamza-dropped bot typos).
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

    pub fn suggest_wikidata_hamza(&self, plain: &str) -> Option<String> {
        self.suggest_wikidata_hamza_with_min(plain, 3)
    }

    pub fn suggest_wikidata_hamza_with_min(&self, plain: &str, min_sitelinks: i64) -> Option<String> {
        if !self.has_wikidata_pack() {
            return None;
        }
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
                return Some(fixed);
            }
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

    pub fn wikidata_entity_count(&self) -> u64 {
        if !self.has_wikidata_pack() {
            return 0;
        }
        let conn = self.conn.lock().unwrap();
        conn.query_row("SELECT COUNT(*) FROM wikidata.entities", [], |r| r.get::<_, i64>(0))
            .unwrap_or(0)
            .max(0) as u64
    }
}

pub(crate) fn wikidata_stem_candidates(plain: &str) -> Vec<String> {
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

pub(crate) fn query_wikidata_entities(conn: &Connection, plain_q: &str, lim: i64) -> Result<Vec<LexiconEntry>> {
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
            ocr_warning: false,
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

pub(crate) fn query_geonames_entities(conn: &Connection, plain_q: &str, lim: i64) -> Result<Vec<LexiconEntry>> {
    if plain_q.is_empty() {
        return Ok(Vec::new());
    }
    let mut stmt = conn.prepare_cached(
        "SELECT geoname_id, ar_name, ar_plain, en_name, country_code, feature_code, population
         FROM geonames.entities
         WHERE ar_plain = ?1
           AND (is_preferred = 1 OR (population >= 50000 AND ar_plain NOT GLOB '*[کی]*'))
         ORDER BY is_preferred DESC, population DESC
         LIMIT ?2",
    )?;
    let rows = stmt.query_map(params![plain_q, lim], |row| {
        let gid: i64 = row.get(0)?;
        let ar_name: String = row.get(1)?;
        let clean_name = ar_name
            .trim_matches(|c: char| matches!(c, '\u{200e}' | '\u{200f}' | '\u{061c}'))
            .to_string();
        let ar_plain: String = row.get(2)?;
        let en_name: Option<String> = row.get(3)?;
        let cc: Option<String> = row.get(4)?;
        let fcode: Option<String> = row.get(5)?;
        let pop: i64 = row.get(6)?;
        let desc_en = format!(
            "{} ({}, {}, pop={})",
            en_name.unwrap_or_default(),
            cc.unwrap_or_default(),
            fcode.unwrap_or_default(),
            pop
        );
        Ok(LexiconEntry {
            lemma_vocalized: clean_name,
            lemma_plain: ar_plain,
            root_spaced: None,
            pattern_wazn: None,
            pos: "prop_noun_geo".to_string(),
            gender: None,
            number_cat: None,
            gloss_ar: None,
            gloss_en: Some(desc_en),
            citation_loc: Some(format!("geonames:{gid}")),
            ocr_warning: false,
            source_citation: SourceCitation {
                source_id: "geonames_ar".to_string(),
                title: "GeoNames Arabic Gazetteer (CC-BY-4.0)".to_string(),
                reference: format!("https://www.geonames.org/{gid}"),
                license: "CC-BY-4.0".to_string(),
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
    use std::path::Path;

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

    #[test]
    fn phase1_local_packs_geonames_camel_freq_conceptnet_gulf_if_present() {
        let base = Path::new(env!("CARGO_MANIFEST_DIR")).join("data");
        let core = base.join("lisan_core.db");
        let gn = base.join("packs").join("pack_geonames_ar.db");
        let cf = base.join("packs").join("pack_camel_freq_sa.db");
        let cn = base.join("packs").join("pack_conceptnet_ar_sa.db");
        let glf = base.join("packs").join("pack_gulf_dialect.db");
        if !core.exists() || !gn.exists() || !cf.exists() || !cn.exists() || !glf.exists() {
            return;
        }
        let db = LisanDb::open_readonly_with_packs(
            &core,
            &[
                ("geonames", &gn),
                ("camel_freq", &cf),
                ("conceptnet", &cn),
                ("gulf", &glf),
            ],
        )
        .unwrap();
        assert!(
            db.has_geonames_pack()
                && db.has_camel_freq_pack()
                && db.has_conceptnet_pack()
                && db.has_gulf_pack()
        );
        assert!(db.is_attested_geonames_entity("تعز"));
        assert!(db.is_attested_geonames_entity("رواندا"));
        assert!(!db.is_attested_geonames_entity("کلاکسار"));
        let gn_hits = db.lookup_lexicon("رواندا", "exact", 5).unwrap();
        assert!(gn_hits.iter().any(|h| h.source_citation.source_id == "geonames_ar"));

        let da = db.is_dialect_dominant("عشان").expect("عشان should be dialect_dominant");
        assert!(da.da_msa_ratio >= 1.5);
        assert!(db.is_dialect_dominant("المدرسة").is_none());
        assert!(db.is_dialect_dominant("السوأل").is_none());

        let rels = db.query_conceptnet_relations("آمن", 10);
        assert!(!rels.is_empty());
        assert!(rels.iter().all(|r| r.license == "CC-BY-SA-4.0"));

        let gm = db
            .lookup_gulf_form("وهالابتسامة")
            .expect("وهالابتسامة should resolve to هالابتسامة in gulf pack");
        assert_eq!(gm.source_id, "calima_glf_01");
        assert_eq!(gm.surface_plain, "هالابتسامة");
    }
}
