//! Layer 3: Deterministic ALMOR-style Arabic morphological analyzer.
//!
//! Powered by the full CAMeL Morph MSA v1.0 tables (`PREFIXES`, `STEMS`, `SUFFIXES`,
//! and `TABLE AB / BC / AC` compatibility matrices, `CC-BY-4.0`).
//!
//! Zero hallucination: returns ONLY verified, compatibility-checked out-of-context
//! analyses from the database (never invents roots, lemmas, or patterns).

use std::collections::{HashMap, HashSet};

use anyhow::Result;
use rusqlite::{params, Connection};
use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

use crate::db::{LisanDb, SourceCitation};
use crate::normalize::normalize_plain;

#[derive(Debug, Clone)]
pub struct PrefEntry {
    pub cat_id: i64,
    pub diac: String,
    pub bw: Option<String>,
    pub gloss: Option<String>,
    pub prc: Option<String>,
}

#[derive(Debug, Clone)]
pub struct SuffEntry {
    pub cat_id: i64,
    pub diac: String,
    pub bw: Option<String>,
    pub gloss: Option<String>,
    pub form_gen: Option<String>,
    pub form_num: Option<String>,
    pub stt: Option<String>,
    pub cas: Option<String>,
    pub enc0: Option<String>,
}

#[derive(Debug, Clone)]
pub struct StemEntry {
    pub cat_id: i64,
    pub diac: String,
    pub lex: String,
    pub root_spaced: Option<String>,
    pub pattern: Option<String>,
    pub pos: Option<String>,
    pub gen: Option<String>,
    pub num: Option<String>,
    pub per: Option<String>,
    pub asp: Option<String>,
    pub vox: Option<String>,
    pub mood: Option<String>,
    pub stt: Option<String>,
    pub cas: Option<String>,
    pub gloss: Option<String>,
    pub cm_src: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct MorphAnalysis {
    pub diacritized: String,
    pub lemma: String,
    pub root_spaced: Option<String>,
    pub pattern_wazn: Option<String>,
    pub pos: String,
    pub proclitic: Option<String>,
    pub proclitic_gloss: Option<String>,
    pub stem: String,
    pub enclitic: Option<String>,
    pub enclitic_gloss: Option<String>,
    pub gender: Option<String>,
    pub number_cat: Option<String>,
    pub person: Option<String>,
    pub aspect: Option<String>,
    pub voice: Option<String>,
    pub mood: Option<String>,
    pub state: Option<String>,
    pub case_tag: Option<String>,
    pub gloss_en: Option<String>,
    pub source_citation: SourceCitation,
}

pub struct MorphAnalyzer {
    prefixes: HashMap<String, Vec<PrefEntry>>,
    suffixes: HashMap<String, Vec<SuffEntry>>,
    ab: HashSet<(i64, i64)>,
    bc: HashSet<(i64, i64)>,
    ac: HashSet<(i64, i64)>,
    enabled: bool,
}

/// CAMeL Morph ALMOR bare lookup key: folds `أ/إ/آ/ٱ → ا`, `ة → ه`, `ى → ي`,
/// while strictly preserving `ء`, `ؤ`, and `ئ`.
pub fn almor_key(word: &str) -> String {
    let plain = normalize_plain(word);
    let mut out = String::with_capacity(plain.len());
    for ch in plain.chars() {
        out.push(match ch {
            'أ' | 'إ' | 'آ' | 'ٱ' => 'ا',
            'ة' => 'ه',
            'ى' => 'ي',
            other => other,
        });
    }
    out
}

/// Check that the concatenated diacritized analysis matches the user's actual
/// orthography strictly (hamza seats, ta-marbuta, alef-maqsura), treating only
/// scholarly alef-wasla `ٱ` (`U+0671`) as matching bare MSA `ا`, and ignoring
/// CAMeL Morph's internal `#` definite-article boundary marker.
pub fn orthography_matches(input_plain: &str, full_diac: &str) -> bool {
    let cleaned = full_diac.replace('#', "");
    let cand_plain = normalize_plain(&cleaned);
    let mut ic = input_plain.chars();
    let mut cc = cand_plain.chars();
    loop {
        match (ic.next(), cc.next()) {
            (None, None) => return true,
            (Some(a), Some(b)) => {
                if a == b || (a == 'ا' && b == 'ٱ') || (a == 'ٱ' && b == 'ا') {
                    continue;
                }
                return false;
            }
            _ => return false,
        }
    }
}

impl MorphAnalyzer {
    pub fn empty() -> Self {
        Self {
            prefixes: HashMap::new(),
            suffixes: HashMap::new(),
            ab: HashSet::new(),
            bc: HashSet::new(),
            ac: HashSet::new(),
            enabled: false,
        }
    }

    pub fn is_enabled(&self) -> bool {
        self.enabled
    }

    pub fn prefix_count(&self) -> usize {
        self.prefixes.values().map(|v| v.len()).sum()
    }

    pub fn suffix_count(&self) -> usize {
        self.suffixes.values().map(|v| v.len()).sum()
    }

    pub fn load_from_conn(conn: &Connection) -> Result<Self> {
        let has_tables: i64 = conn
            .query_row(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='morph_stems'",
                [],
                |r| r.get(0),
            )
            .unwrap_or(0);
        if has_tables == 0 {
            return Ok(Self::empty());
        }

        let mut prefixes: HashMap<String, Vec<PrefEntry>> = HashMap::new();
        {
            let mut stmt = conn.prepare(
                "SELECT key, cat_id, diac, bw, gloss, prc FROM morph_prefixes",
            )?;
            let rows = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    PrefEntry {
                        cat_id: r.get(1)?,
                        diac: r.get(2)?,
                        bw: r.get(3)?,
                        gloss: r.get(4)?,
                        prc: r.get(5)?,
                    },
                ))
            })?;
            for row in rows {
                let (k, v) = row?;
                prefixes.entry(k).or_default().push(v);
            }
        }

        let mut suffixes: HashMap<String, Vec<SuffEntry>> = HashMap::new();
        {
            let mut stmt = conn.prepare(
                "SELECT key, cat_id, diac, bw, gloss, form_gen, form_num, stt, cas, enc0 FROM morph_suffixes",
            )?;
            let rows = stmt.query_map([], |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    SuffEntry {
                        cat_id: r.get(1)?,
                        diac: r.get(2)?,
                        bw: r.get(3)?,
                        gloss: r.get(4)?,
                        form_gen: r.get(5)?,
                        form_num: r.get(6)?,
                        stt: r.get(7)?,
                        cas: r.get(8)?,
                        enc0: r.get(9)?,
                    },
                ))
            })?;
            for row in rows {
                let (k, v) = row?;
                suffixes.entry(k).or_default().push(v);
            }
        }

        let mut ab = HashSet::new();
        {
            let mut stmt = conn.prepare("SELECT p_cat_id, x_cat_id FROM morph_table_ab")?;
            let rows = stmt.query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(1)?)))?;
            for row in rows {
                ab.insert(row?);
            }
        }
        let mut bc = HashSet::new();
        {
            let mut stmt = conn.prepare("SELECT x_cat_id, s_cat_id FROM morph_table_bc")?;
            let rows = stmt.query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(1)?)))?;
            for row in rows {
                bc.insert(row?);
            }
        }
        let mut ac = HashSet::new();
        {
            let mut stmt = conn.prepare("SELECT p_cat_id, s_cat_id FROM morph_table_ac")?;
            let rows = stmt.query_map([], |r| Ok((r.get::<_, i64>(0)?, r.get::<_, i64>(1)?)))?;
            for row in rows {
                ac.insert(row?);
            }
        }

        let enabled = !prefixes.is_empty() && !suffixes.is_empty() && !ab.is_empty();
        Ok(Self {
            prefixes,
            suffixes,
            ab,
            bc,
            ac,
            enabled,
        })
    }

    /// Return all deterministic, compatibility-validated analyses for a single word.
    pub fn analyze(&self, db: &LisanDb, word: &str, limit: usize) -> Vec<MorphAnalysis> {
        if !self.enabled {
            return Vec::new();
        }
        let input_plain = normalize_plain(word.trim());
        if input_plain.is_empty() || input_plain.contains(' ') {
            return Vec::new();
        }
        let key = almor_key(&input_plain);
        let chars: Vec<char> = key.chars().collect();
        let n = chars.len();
        if n == 0 || n > 32 {
            return Vec::new();
        }

        let max_p = 6.min(n.saturating_sub(1));
        let max_s = 6.min(n.saturating_sub(1));
        let mut stem_cache: HashMap<String, Vec<StemEntry>> = HashMap::new();
        let mut seen: HashSet<(String, String, String, Option<String>)> = HashSet::new();
        let mut out: Vec<(bool, MorphAnalysis)> = Vec::new();

        for plen in 0..=max_p {
            let pkey: String = chars[..plen].iter().collect();
            let Some(p_list) = self.prefixes.get(&pkey) else {
                continue;
            };
            for slen in 0..=max_s {
                if plen + slen >= n {
                    continue;
                }
                let skey: String = chars[n - slen..].iter().collect();
                let Some(s_list) = self.suffixes.get(&skey) else {
                    continue;
                };

                // Quick AC compatibility check before querying stems in SQLite
                let mut ac_pairs: Vec<(&PrefEntry, &SuffEntry)> = Vec::new();
                for p in p_list {
                    for s in s_list {
                        if self.ac.contains(&(p.cat_id, s.cat_id)) {
                            ac_pairs.push((p, s));
                        }
                    }
                }
                if ac_pairs.is_empty() {
                    continue;
                }

                let xkey: String = chars[plen..n - slen].iter().collect();
                let stems = stem_cache
                    .entry(xkey.clone())
                    .or_insert_with(|| db.query_morph_stems(&xkey).unwrap_or_default());
                if stems.is_empty() {
                    continue;
                }

                for x in stems.iter() {
                    for &(p, s) in &ac_pairs {
                        if !self.ab.contains(&(p.cat_id, x.cat_id))
                            || !self.bc.contains(&(x.cat_id, s.cat_id))
                        {
                            continue;
                        }
                        let p_diac_clean = p.diac.replace('#', "");
                        let full_diac = format!("{}{}{}", p_diac_clean, x.diac, s.diac);
                        if !orthography_matches(&input_plain, &full_diac) {
                            continue;
                        }
                        let pos = x.pos.clone().unwrap_or_else(|| "noun".to_string());
                        let dedup_key = (
                            full_diac.clone(),
                            x.lex.clone(),
                            pos.clone(),
                            x.root_spaced.clone(),
                        );
                        if !seen.insert(dedup_key) {
                            continue;
                        }
                        let is_lex = x.cm_src.as_deref() == Some("lex");
                        let gloss_parts: Vec<String> = [
                            p.gloss.as_deref().filter(|g| !g.is_empty()),
                            x.gloss.as_deref().filter(|g| !g.is_empty()),
                            s.gloss.as_deref().filter(|g| !g.is_empty()),
                        ]
                        .into_iter()
                        .flatten()
                        .map(|g| g.to_string())
                        .collect();

                        out.push((
                            is_lex,
                            MorphAnalysis {
                                diacritized: full_diac,
                                lemma: x.lex.clone(),
                                root_spaced: x.root_spaced.clone(),
                                pattern_wazn: x.pattern.clone(),
                                pos,
                                proclitic: (!p_diac_clean.is_empty()).then_some(p_diac_clean),
                                proclitic_gloss: p.gloss.clone().filter(|g| !g.is_empty()),
                                stem: x.diac.clone(),
                                enclitic: (!s.diac.is_empty()).then(|| s.diac.clone()),
                                enclitic_gloss: s.gloss.clone().filter(|g| !g.is_empty()),
                                gender: x.gen.clone().or_else(|| s.form_gen.clone()),
                                number_cat: x.num.clone().or_else(|| s.form_num.clone()),
                                person: x.per.clone(),
                                aspect: x.asp.clone(),
                                voice: x.vox.clone(),
                                mood: x.mood.clone(),
                                state: s.stt.clone().or_else(|| x.stt.clone()),
                                case_tag: s.cas.clone().or_else(|| x.cas.clone()),
                                gloss_en: (!gloss_parts.is_empty()).then(|| gloss_parts.join(" + ")),
                                source_citation: SourceCitation {
                                    source_id: "camel_morph_msa_v1".to_string(),
                                    title: "CAMeL Morph MSA Morphological Database v1.0".to_string(),
                                    reference: format!(
                                        "camel_morph_msa_v1.0.db#ALMOR(source={})",
                                        x.cm_src.as_deref().unwrap_or("lex")
                                    ),
                                    license: "CC-BY-4.0".to_string(),
                                    trust_tier: "primary_academic".to_string(),
                                },
                            },
                        ));
                    }
                }
            }
        }

        // Prefer curated `lex` analyses ahead of `wiki` proper nouns.
        out.sort_by_key(|(is_lex, _)| !*is_lex);
        out.truncate(limit.clamp(1, 50));
        out.into_iter().map(|(_, a)| a).collect()
    }

    /// Fast boolean validity check (stops at the first strict ALMOR match).
    pub fn is_valid_word(&self, db: &LisanDb, plain: &str) -> bool {
        if !self.enabled {
            return false;
        }
        let key = almor_key(plain);
        let chars: Vec<char> = key.chars().collect();
        let n = chars.len();
        if n == 0 || n > 32 {
            return false;
        }
        let max_p = 6.min(n.saturating_sub(1));
        let max_s = 6.min(n.saturating_sub(1));
        let mut stem_cache: HashMap<String, Vec<StemEntry>> = HashMap::new();

        for plen in 0..=max_p {
            let pkey: String = chars[..plen].iter().collect();
            let Some(p_list) = self.prefixes.get(&pkey) else {
                continue;
            };
            for slen in 0..=max_s {
                if plen + slen >= n {
                    continue;
                }
                let skey: String = chars[n - slen..].iter().collect();
                let Some(s_list) = self.suffixes.get(&skey) else {
                    continue;
                };
                let mut ac_pairs: Vec<(&PrefEntry, &SuffEntry)> = Vec::new();
                for p in p_list {
                    for s in s_list {
                        if self.ac.contains(&(p.cat_id, s.cat_id)) {
                            ac_pairs.push((p, s));
                        }
                    }
                }
                if ac_pairs.is_empty() {
                    continue;
                }
                let xkey: String = chars[plen..n - slen].iter().collect();
                let stems = stem_cache
                    .entry(xkey.clone())
                    .or_insert_with(|| db.query_morph_stems(&xkey).unwrap_or_default());
                for x in stems.iter() {
                    for &(p, s) in &ac_pairs {
                        if self.ab.contains(&(p.cat_id, x.cat_id))
                            && self.bc.contains(&(x.cat_id, s.cat_id))
                        {
                            let full_diac = format!("{}{}{}", p.diac, x.diac, s.diac);
                            if orthography_matches(plain, &full_diac) {
                                return true;
                            }
                        }
                    }
                }
            }
        }
        false
    }
}

/// Helper used by `LisanDb::query_morph_stems`.
pub fn query_stems_from_conn(conn: &Connection, stem_key: &str) -> Result<Vec<StemEntry>> {
    let mut stmt = conn.prepare_cached(
        "SELECT cat_id, diac, lex, root_spaced, pattern, pos, gen, num, per, asp, vox, mood, stt, cas, gloss, cm_src
         FROM morph_stems
         WHERE key = ?1",
    )?;
    let rows = stmt.query_map(params![stem_key], |r| {
        Ok(StemEntry {
            cat_id: r.get(0)?,
            diac: r.get(1)?,
            lex: r.get(2)?,
            root_spaced: r.get(3)?,
            pattern: r.get(4)?,
            pos: r.get(5)?,
            gen: r.get(6)?,
            num: r.get(7)?,
            per: r.get(8)?,
            asp: r.get(9)?,
            vox: r.get(10)?,
            mood: r.get(11)?,
            stt: r.get(12)?,
            cas: r.get(13)?,
            gloss: r.get(14)?,
            cm_src: r.get(15)?,
        })
    })?;
    let mut out = Vec::new();
    for row in rows {
        out.push(row?);
    }
    Ok(out)
}
