//! Zero-dependency reader for Wave 2 `FastText cc.ar.300 PCA-128d INT8` (`LSFT` v1 binary).
//!
//! Strictly isolated under `sharealike_pack` (`CC-BY-SA-3.0`); disabled cleanly via `--no-sa`.
//! Used ONLY for `L3` contextual paronym advisories (`نفد/نفذ`, `حضر/حظر`, `ضل/ظل`, etc.)
//! and optional suggestion re-ranking — never alters deterministic `L1/L2` rules.

use std::collections::HashMap;
use std::fs;
use std::path::Path;

use anyhow::{bail, Context, Result};

const PARONYM_PAIRS: &[(&str, &str, &str)] = &[
    // ض / ظ
    ("حضر", "حظر", "حضر (أتى وشهد) مقابل حظر (منع)"),
    ("حظر", "حضر", "حظر (منع) مقابل حضر (أتى وشهد)"),
    ("ضل", "ظل", "ضلّ (تاه وانحرف) مقابل ظلّ (بقي أو الظل)"),
    ("ظل", "ضل", "ظلّ (بقي أو الظل) مقابل ضلّ (تاه وانحرف)"),
    ("عض", "عظ", "عضّ (أمسك بأسنانه) مقابل عظ (أمر بالوعظ)"),
    ("نظرة", "نضرة", "نظرة (إبصار وتأمل) مقابل نضرة (إشراق وبهجة)"),
    ("نضرة", "نظرة", "نضرة (إشراق وبهجة) مقابل نظرة (إبصار وتأمل)"),
    // د / ذ
    ("نفد", "نفذ", "نفد (انتهى) مقابل نفّذ/نفذ (أجرى أو اخترق)"),
    ("نفذ", "نفد", "نفذ (أجرى أو اخترق) مقابل نفد (انتهى)"),
    ("أذى", "أدى", "أذى (ضرر) مقابل أدّى (قام بالعمل)"),
    ("أدى", "أذى", "أدّى (قام بالعمل) مقابل أذى (ضرر)"),
    ("حذر", "حدر", "حذّر (نبّه) مقابل حدّر (أنزل)"),
    // س / ص
    ("ناصح", "ناسخ", "ناصح (مقدّم النصح) مقابل ناسخ (مكرّر النص)"),
    ("ناسخ", "ناصح", "ناسخ (مكرّر النص) مقابل ناصح (مقدّم النصح)"),
    ("سار", "صار", "سار (مشى) مقابل صار (تحوّل وأصبح)"),
    ("صار", "سار", "صار (تحوّل وأصبح) مقابل سار (مشى)"),
    ("عصا", "عصى", "عصا (أداة خشبية) مقابل عصى (خالف وتمرد)"),
    ("عصى", "عصا", "عصى (خالف وتمرد) مقابل عصا (أداة خشبية)"),
    ("سحر", "صحر", "سحر (قبيل الفجر/الخفاء) مقابل صحر"),
    // ت / ط
    ("تاب", "طاب", "تاب (رجع عن الذنب) مقابل طاب (حسن ولذّ)"),
    ("طاب", "تاب", "طاب (حسن ولذّ) مقابل تاب (رجع عن الذنب)"),
    ("تار", "طار", "تار مقابل طار (حلّق في الهواء)"),
    // همزة / مد / معنى
    ("أثر", "آثر", "أثّر/أثر (ترك علامة) مقابل آثر (فضّل وقدّم)"),
    ("آثر", "أثر", "آثر (فضّل وقدّم) مقابل أثّر/أثر (ترك علامة)"),
    ("رؤيا", "رؤية", "رؤيا (ما يُرى في المنام) مقابل رؤية (إبصار أو وجهة نظر)"),
    ("رؤية", "رؤيا", "رؤية (إبصار أو وجهة نظر) مقابل رؤيا (ما يُرى في المنام)"),
];

const STOPWORDS: &[&str] = &[
    "في", "من", "على", "إلى", "الى", "عن", "مع", "أو", "او", "ثم", "و", "ف", "ب", "ل", "ك",
    "هذا", "هذه", "ذلك", "تلك", "التي", "الذي", "الذين", "ما", "لا", "لم", "لن", "أن", "ان",
    "إن", "كان", "كانت", "هو", "هي", "هم", "هن", "نحن", "أنا", "انا", "أنت", "قد", "كل", "بعد",
    "قبل", "عند", "بين", "كما", "حتى", "إذا", "اذا", "لكن",
];

#[derive(Debug, Clone)]
pub struct ParonymAdvisory {
    pub suggested: String,
    pub orig_sim: f32,
    pub alt_sim: f32,
    pub note_ar: &'static str,
}

pub struct FastText {
    dim: usize,
    vocab: HashMap<String, usize>,
    inv_norms: Vec<f32>,
    q: Vec<i8>,
}

impl FastText {
    pub fn empty() -> Self {
        Self {
            dim: 0,
            vocab: HashMap::new(),
            inv_norms: Vec::new(),
            q: Vec::new(),
        }
    }

    pub fn is_enabled(&self) -> bool {
        !self.vocab.is_empty() && self.dim > 0
    }

    pub fn vocab_len(&self) -> usize {
        self.vocab.len()
    }

    pub fn load_file(path: &Path) -> Result<Self> {
        let data = fs::read(path)
            .with_context(|| format!("Failed to read FastText INT8 bin at {}", path.display()))?;
        if data.len() < 20 || &data[0..4] != b"LSFT" {
            bail!("Invalid LSFT header in {}", path.display());
        }
        let ver = u32::from_le_bytes(data[4..8].try_into().unwrap());
        let n = u32::from_le_bytes(data[8..12].try_into().unwrap()) as usize;
        let dim = u32::from_le_bytes(data[12..16].try_into().unwrap()) as usize;
        let vlen = u32::from_le_bytes(data[16..20].try_into().unwrap()) as usize;
        if ver != 1 || n == 0 || dim == 0 {
            bail!("Unsupported LSFT format (ver={ver}, n={n}, dim={dim})");
        }
        let vocab_start = 20;
        let vocab_end = vocab_start + vlen;
        let scales_end = vocab_end + n * 2;
        let q_end = scales_end + n * dim;
        if data.len() < q_end {
            bail!("Truncated LSFT file: {} < {}", data.len(), q_end);
        }
        let vocab_str = std::str::from_utf8(&data[vocab_start..vocab_end])
            .context("Invalid UTF-8 vocab in LSFT file")?;
        let mut vocab = HashMap::with_capacity(n);
        for (idx, w) in vocab_str.split('\n').enumerate() {
            if idx < n && !w.is_empty() {
                vocab.insert(w.to_string(), idx);
            }
        }
        let mut q = Vec::with_capacity(n * dim);
        let mut inv_norms = Vec::with_capacity(n);
        for i in 0..n {
            let row_start = scales_end + i * dim;
            let mut sum_sq: i32 = 0;
            for j in 0..dim {
                let v = data[row_start + j] as i8;
                q.push(v);
                sum_sq += (v as i32) * (v as i32);
            }
            let norm = (sum_sq as f32).sqrt();
            inv_norms.push(if norm > 1e-6 { 1.0 / norm } else { 0.0 });
        }
        Ok(Self {
            dim,
            vocab,
            inv_norms,
            q,
        })
    }

    #[inline]
    fn dot_idx(&self, a: usize, b: usize) -> f32 {
        let oa = a * self.dim;
        let ob = b * self.dim;
        let mut acc: i32 = 0;
        for j in 0..self.dim {
            acc += (self.q[oa + j] as i32) * (self.q[ob + j] as i32);
        }
        (acc as f32) * self.inv_norms[a] * self.inv_norms[b]
    }

    pub fn cosine_sim(&self, a: &str, b: &str) -> Option<f32> {
        let &ia = self.vocab.get(a)?;
        let &ib = self.vocab.get(b)?;
        Some(self.dot_idx(ia, ib))
    }

    pub fn context_sim(&self, candidate: &str, context_words: &[&str]) -> Option<f32> {
        let &ic = self.vocab.get(candidate)?;
        let mut sum = 0.0f32;
        let mut cnt = 0usize;
        for &cw in context_words {
            if cw == candidate || cw.chars().count() < 3 || STOPWORDS.contains(&cw) {
                continue;
            }
            if let Some(&iw) = self.vocab.get(cw) {
                sum += self.dot_idx(ic, iw);
                cnt += 1;
            }
        }
        (cnt > 0).then_some(sum / (cnt as f32))
    }

    /// Detect high-margin contextual paronym confusion (`L3` advisory only).
    /// Requires `alt_sim - orig_sim >= 0.12` and `alt_sim >= 0.08`.
    pub fn check_paronym(&self, plain: &str, context_words: &[&str]) -> Option<ParonymAdvisory> {
        if !self.is_enabled() {
            return None;
        }
        let &(orig, alt, note_ar) = PARONYM_PAIRS.iter().find(|&&(o, _, _)| o == plain)?;
        let s_orig = self.context_sim(orig, context_words)?;
        let s_alt = self.context_sim(alt, context_words)?;
        if s_alt >= 0.08 && (s_alt - s_orig) >= 0.12 {
            Some(ParonymAdvisory {
                suggested: alt.to_string(),
                orig_sim: (s_orig * 1000.0).round() / 1000.0,
                alt_sim: (s_alt * 1000.0).round() / 1000.0,
                note_ar,
            })
        } else {
            None
        }
    }

    /// Expose paronym counterpart lookup for multi-signal fusion (`arwiki` bigram + `ConceptNet`).
    pub fn paronym_candidate(plain: &str) -> Option<(&'static str, &'static str)> {
        PARONYM_PAIRS
            .iter()
            .find(|&&(o, _, _)| o == plain)
            .map(|&(_, alt, note)| (alt, note))
    }

    /// Average cosine similarity between query tokens and document tokens for L7 RAG reranking.
    pub fn passage_similarity(&self, query_words: &[&str], doc_words: &[&str]) -> f32 {
        if !self.is_enabled() || query_words.is_empty() || doc_words.is_empty() {
            return 0.0;
        }
        let q_ids: Vec<usize> = query_words
            .iter()
            .filter(|w| w.chars().count() >= 2 && !STOPWORDS.contains(w))
            .filter_map(|w| self.vocab.get(*w).copied())
            .collect();
        if q_ids.is_empty() {
            return 0.0;
        }
        let d_ids: Vec<usize> = doc_words
            .iter()
            .take(64)
            .filter(|w| w.chars().count() >= 2 && !STOPWORDS.contains(w))
            .filter_map(|w| self.vocab.get(*w).copied())
            .collect();
        if d_ids.is_empty() {
            return 0.0;
        }
        let mut total = 0.0f32;
        for &qi in &q_ids {
            let mut best = 0.0f32;
            for &di in &d_ids {
                let s = self.dot_idx(qi, di);
                if s > best {
                    best = s;
                }
            }
            total += best;
        }
        (total / (q_ids.len() as f32)).clamp(0.0, 1.0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fasttext_int8_disambiguates_arabic_paronyms_if_present() {
        let p = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("data")
            .join("models")
            .join("fasttext_w2")
            .join("fasttext_ar_150k_128d_int8.bin");
        if !p.exists() {
            return;
        }
        let ft = FastText::load_file(&p).unwrap();
        assert!(ft.is_enabled());
        assert_eq!(ft.vocab_len(), 150_000);
        assert!(ft.cosine_sim("نفد", "الوقت").unwrap() > ft.cosine_sim("نفذ", "الوقت").unwrap());
        assert!(ft.cosine_sim("نفذ", "القانون").unwrap() > ft.cosine_sim("نفد", "القانون").unwrap());
        assert!(ft.cosine_sim("حظر", "التجول").unwrap() > ft.cosine_sim("حضر", "التجول").unwrap());
        let adv = ft.check_paronym("نفد", &["القانون", "الجديد"]).expect("Should flag نفد near القانون");
        assert_eq!(adv.suggested, "نفذ");
        let adv2 = ft.check_paronym("حضر", &["التجول", "الليلي"]).expect("Should flag حضر near التجول");
        assert_eq!(adv2.suggested, "حظر");
        assert!(ft.check_paronym("حضر", &["الاجتماع", "السنوي"]).is_none());
    }
}
