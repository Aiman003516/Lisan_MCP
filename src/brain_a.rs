//! Native Rust loader & Viterbi decoder for Lisan_MCP Brain A v2 (`LSBA` binary).
//!
//! Zero external crate dependencies: parses all 5 statistical Averaged Perceptron +
//! Viterbi heads (`pos`, `cas`, `mod`, `asp`, `stt`) with an inline IEEE-754 half-float
//! (`f16`) decoder and matches `kaggle/brain_ab_v2_gpu/train_brains_v2.py` byte-for-byte.

use std::collections::HashMap;
use std::fs;
use std::path::Path;

use anyhow::{bail, Context, Result};
use serde::Deserialize;

use crate::normalize::normalize_plain;

pub const BRAIN_A_HEADS: &[&str] = &["pos", "cas", "mod", "asp", "stt"];

#[derive(Debug, Deserialize)]
struct LsbaMeta {
    head: String,
    id2label: HashMap<String, String>,
}

/// Convert IEEE-754 binary16 (`u16`) to `f32` without extra crates.
#[inline]
fn f16_to_f32(bits: u16) -> f32 {
    let sign = ((bits >> 15) & 1) as u32;
    let exp = ((bits >> 10) & 0x1F) as i32;
    let mant = (bits & 0x03FF) as u32;
    let f = if exp == 0 {
        if mant == 0 {
            0.0f32
        } else {
            // Subnormal
            (mant as f32) * (2.0f32).powi(-24)
        }
    } else if exp == 31 {
        if mant == 0 {
            f32::INFINITY
        } else {
            f32::NAN
        }
    } else {
        let e = exp - 15;
        (1.0 + (mant as f32) / 1024.0) * (2.0f32).powi(e)
    };
    if sign == 1 { -f } else { f }
}

#[inline]
fn read_u16(buf: &[u8], pos: &mut usize) -> Result<u16> {
    if *pos + 2 > buf.len() {
        bail!("Unexpected EOF reading u16 at {}", *pos);
    }
    let v = u16::from_le_bytes([buf[*pos], buf[*pos + 1]]);
    *pos += 2;
    Ok(v)
}

#[inline]
fn read_u32(buf: &[u8], pos: &mut usize) -> Result<u32> {
    if *pos + 4 > buf.len() {
        bail!("Unexpected EOF reading u32 at {}", *pos);
    }
    let v = u32::from_le_bytes([buf[*pos], buf[*pos + 1], buf[*pos + 2], buf[*pos + 3]]);
    *pos += 4;
    Ok(v)
}

#[inline]
fn prefix_chars(s: &str, n: usize) -> &str {
    match s.char_indices().nth(n) {
        Some((idx, _)) => &s[..idx],
        None => s,
    }
}

#[inline]
fn suffix_chars(s: &str, n: usize) -> &str {
    let total = s.chars().count();
    if total <= n {
        return s;
    }
    let start = s.char_indices().nth(total - n).map(|(i, _)| i).unwrap_or(0);
    &s[start..]
}

/// One loaded Averaged Perceptron + Viterbi head.
pub struct PerceptronHead {
    pub head_name: String,
    pub num_labels: usize,
    pub id2label: Vec<String>,
    /// Row-major `(L + 1) * L`; row `L` is `<BOS>` transitions.
    pub trans: Vec<f32>,
    /// Feature string -> sparse `(class_id, weight)` pairs.
    pub weights: HashMap<String, Vec<(u8, f32)>>,
}

impl PerceptronHead {
    pub fn load(path: &Path) -> Result<Self> {
        let buf = fs::read(path).with_context(|| format!("Reading {}", path.display()))?;
        if buf.len() < 20 || &buf[..4] != b"LSBA" {
            bail!("Invalid LSBA magic in {}", path.display());
        }
        let mut pos = 4usize;
        let ver = read_u32(&buf, &mut pos)?;
        if ver != 2 {
            bail!("Unsupported LSBA version {} (expected 2)", ver);
        }
        let num_labels = read_u32(&buf, &mut pos)? as usize;
        let n_feats_hdr = read_u32(&buf, &mut pos)? as usize;
        let meta_len = read_u32(&buf, &mut pos)? as usize;
        if pos + meta_len > buf.len() {
            bail!("Truncated LSBA metadata");
        }
        let meta: LsbaMeta = serde_json::from_slice(&buf[pos..pos + meta_len])
            .context("Parsing LSBA JSON metadata")?;
        pos += meta_len;

        let mut id2label = vec!["na".to_string(); num_labels];
        for (k, v) in meta.id2label {
            if let Ok(idx) = k.parse::<usize>() {
                if idx < num_labels {
                    id2label[idx] = v;
                }
            }
        }

        let trans_count = (num_labels + 1) * num_labels;
        let mut trans = Vec::with_capacity(trans_count);
        for _ in 0..trans_count {
            trans.push(f16_to_f32(read_u16(&buf, &mut pos)?));
        }

        let mut weights = HashMap::with_capacity(n_feats_hdr);
        while pos < buf.len() {
            let flen = read_u16(&buf, &mut pos)? as usize;
            if pos >= buf.len() {
                bail!("Truncated feature nnz");
            }
            let nnz = buf[pos] as usize;
            pos += 1;
            if pos + flen > buf.len() {
                bail!("Truncated feature key");
            }
            let key = std::str::from_utf8(&buf[pos..pos + flen])
                .context("Invalid UTF-8 feature key")?
                .to_string();
            pos += flen;
            let mut entries = Vec::with_capacity(nnz);
            for _ in 0..nnz {
                if pos + 3 > buf.len() {
                    bail!("Truncated feature entry");
                }
                let cls = buf[pos];
                let qv = i16::from_le_bytes([buf[pos + 1], buf[pos + 2]]);
                pos += 3;
                entries.push((cls, (qv as f32) / 1000.0));
            }
            weights.insert(key, entries);
        }

        Ok(Self {
            head_name: meta.head,
            num_labels,
            id2label,
            trans,
            weights,
        })
    }

    fn emit_scores(&self, plain: &[String], i: usize, out: &mut [f32]) {
        out.fill(0.0);
        let w = &plain[i];
        let p1 = if i > 0 { plain[i - 1].as_str() } else { "<BOS>" };
        let p2 = if i > 1 { plain[i - 2].as_str() } else { "<BOS2>" };
        let n1 = if i + 1 < plain.len() { plain[i + 1].as_str() } else { "<EOS>" };
        let n2 = if i + 2 < plain.len() { plain[i + 2].as_str() } else { "<EOS2>" };
        let al = if w.starts_with("ال") { 1 } else { 0 };
        let wlen = w.chars().count().min(10);

        let feats = [
            format!("w={w}"),
            format!("p1={p1}"),
            format!("p2={p2}"),
            format!("n1={n1}"),
            format!("n2={n2}"),
            format!("p1w={p1}|{w}"),
            format!("wn1={w}|{n1}"),
            format!("pre1={}", prefix_chars(w, 1)),
            format!("pre2={}", prefix_chars(w, 2)),
            format!("pre3={}", prefix_chars(w, 3)),
            format!("suf1={}", suffix_chars(w, 1)),
            format!("suf2={}", suffix_chars(w, 2)),
            format!("suf3={}", suffix_chars(w, 3)),
            format!("al={al}"),
            format!("p1suf2={}", suffix_chars(p1, 2)),
            format!("n1pre2={}", prefix_chars(n1, 2)),
            format!("len={wlen}"),
        ];
        for ft in &feats {
            if let Some(entries) = self.weights.get(ft.as_str()) {
                for &(c, val) in entries {
                    let ci = c as usize;
                    if ci < self.num_labels {
                        out[ci] += val;
                    }
                }
            }
        }
    }

    /// Predict label indices via exact Viterbi decoding.
    pub fn predict_ids(&self, words: &[&str]) -> Vec<usize> {
        if words.is_empty() {
            return Vec::new();
        }
        let plain: Vec<String> = words.iter().map(|s| normalize_plain(s)).collect();
        let n = plain.len();
        let l = self.num_labels;
        let mut dp = vec![f32::NEG_INFINITY; n * l];
        let mut bp = vec![0usize; n * l];
        let mut emit = vec![0.0f32; l];

        self.emit_scores(&plain, 0, &mut emit);
        let bos_off = l * l;
        for c in 0..l {
            dp[c] = emit[c] + self.trans[bos_off + c];
        }
        for i in 1..n {
            self.emit_scores(&plain, i, &mut emit);
            let prev_row = (i - 1) * l;
            let cur_row = i * l;
            for c in 0..l {
                let mut best_val = f32::NEG_INFINITY;
                let mut best_prev = 0usize;
                for p in 0..l {
                    let sc = dp[prev_row + p] + self.trans[p * l + c];
                    if sc > best_val {
                        best_val = sc;
                        best_prev = p;
                    }
                }
                dp[cur_row + c] = best_val + emit[c];
                bp[cur_row + c] = best_prev;
            }
        }

        let mut path = vec![0usize; n];
        let last_row = (n - 1) * l;
        let mut best_last = 0usize;
        for c in 1..l {
            if dp[last_row + c] > dp[last_row + best_last] {
                best_last = c;
            }
        }
        path[n - 1] = best_last;
        for i in (1..n).rev() {
            path[i - 1] = bp[i * l + path[i]];
        }
        path
    }

    pub fn predict_labels(&self, words: &[&str]) -> Vec<&str> {
        self.predict_ids(words)
            .into_iter()
            .map(|id| self.id2label[id].as_str())
            .collect()
    }
}

/// All 5 Brain A v2 statistical heads bundled together.
pub struct BrainA {
    heads: HashMap<String, PerceptronHead>,
}

#[derive(Debug, Clone, Default, serde::Serialize)]
pub struct TokenMorphTag {
    pub pos: String,
    pub cas: String,
    #[serde(rename = "mod")]
    pub mod_tag: String,
    pub asp: String,
    pub stt: String,
}

impl BrainA {
    pub fn empty() -> Self {
        Self {
            heads: HashMap::new(),
        }
    }

    pub fn load_dir(dir: &Path) -> Result<Self> {
        let mut heads = HashMap::new();
        for &h in BRAIN_A_HEADS {
            let p = dir.join(format!("brain_a_v2_{h}.bin"));
            if p.exists() {
                heads.insert(h.to_string(), PerceptronHead::load(&p)?);
            }
        }
        Ok(Self { heads })
    }

    pub fn is_enabled(&self) -> bool {
        !self.heads.is_empty()
    }

    pub fn head_count(&self) -> usize {
        self.heads.len()
    }

    pub fn predict_sentence(&self, words: &[&str]) -> Vec<TokenMorphTag> {
        let mut out = vec![TokenMorphTag::default(); words.len()];
        if let Some(h) = self.heads.get("pos") {
            for (i, lbl) in h.predict_labels(words).into_iter().enumerate() {
                out[i].pos = lbl.to_string();
            }
        }
        if let Some(h) = self.heads.get("cas") {
            for (i, lbl) in h.predict_labels(words).into_iter().enumerate() {
                out[i].cas = lbl.to_string();
            }
        }
        if let Some(h) = self.heads.get("mod") {
            for (i, lbl) in h.predict_labels(words).into_iter().enumerate() {
                out[i].mod_tag = lbl.to_string();
            }
        }
        if let Some(h) = self.heads.get("asp") {
            for (i, lbl) in h.predict_labels(words).into_iter().enumerate() {
                out[i].asp = lbl.to_string();
            }
        }
        if let Some(h) = self.heads.get("stt") {
            for (i, lbl) in h.predict_labels(words).into_iter().enumerate() {
                out[i].stt = lbl.to_string();
            }
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn f16_decoder_handles_common_values() {
        assert_eq!(f16_to_f32(0x0000), 0.0);
        assert!((f16_to_f32(0x3C00) - 1.0).abs() < 1e-6);
        assert!((f16_to_f32(0xBC00) + 1.0).abs() < 1e-6);
        assert!((f16_to_f32(0x4000) - 2.0).abs() < 1e-6);
    }

    #[test]
    fn loads_and_predicts_with_brain_a_v2_if_present() {
        let dir = Path::new("data/models/brains_v2");
        if !dir.join("brain_a_v2_pos.bin").exists() {
            return;
        }
        let brain = BrainA::load_dir(dir).expect("Brain A v2 load failed");
        assert_eq!(brain.head_count(), 5);
        let tags = brain.predict_sentence(&["وبعيدًا", "عن", "أهلك", "لم", "أرَ", "شيئًا"]);
        assert_eq!(tags.len(), 6);
        assert_eq!(tags[1].pos, "prep");
        assert_eq!(tags[2].cas, "g");
        assert_eq!(tags[4].mod_tag, "j");
    }
}
