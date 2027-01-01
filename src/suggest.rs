//! Weighted Arabic edit-distance suggestion engine (Layer 1/2).
//!
//! Uses lower substitution cost (0.3) for common Arabic orthographic confusions:
//! `أ/إ/آ/ا`, `ة/ه`, `ى/ي`, `ض/ظ`, `ؤ/ئ/ء`.

use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

use crate::normalize::normalize_plain;

#[derive(Debug, Clone, Serialize, Deserialize, JsonSchema)]
pub struct FixCandidate {
    pub suggestion: String,
    pub distance: f64,
    pub source_note: String,
}

fn sub_cost(a: char, b: char) -> f64 {
    if a == b {
        return 0.0;
    }
    let alef_group = |c: char| matches!(c, 'ا' | 'أ' | 'إ' | 'آ' | 'ٱ');
    let hamza_seat = |c: char| matches!(c, 'ء' | 'ؤ' | 'ئ');
    if (alef_group(a) && alef_group(b))
        || matches!((a, b), ('ة', 'ه') | ('ه', 'ة') | ('ى', 'ي') | ('ي', 'ى') | ('ض', 'ظ') | ('ظ', 'ض'))
        || (hamza_seat(a) && hamza_seat(b))
    {
        0.3
    } else {
        1.0
    }
}

pub fn weighted_distance(a: &str, b: &str) -> f64 {
    let ca: Vec<char> = a.chars().collect();
    let cb: Vec<char> = b.chars().collect();
    let (m, n) = (ca.len(), cb.len());
    if m == 0 {
        return n as f64;
    }
    if n == 0 {
        return m as f64;
    }

    let mut dp = vec![vec![0.0f64; n + 1]; m + 1];
    for (i, row) in dp.iter_mut().enumerate().take(m + 1) {
        row[0] = i as f64;
    }
    for (j, cell) in dp[0].iter_mut().enumerate().take(n + 1) {
        *cell = j as f64;
    }

    for i in 1..=m {
        for j in 1..=n {
            let cost = sub_cost(ca[i - 1], cb[j - 1]);
            let mut val = (dp[i - 1][j] + 1.0)
                .min(dp[i][j - 1] + 1.0)
                .min(dp[i - 1][j - 1] + cost);
            if i > 1 && j > 1 && ca[i - 1] == cb[j - 2] && ca[i - 2] == cb[j - 1] {
                val = val.min(dp[i - 2][j - 2] + 0.8);
            }
            dp[i][j] = val;
        }
    }
    dp[m][n]
}

pub fn rank_candidates(
    word: &str,
    dictionary: &[(String, String)],
    max_distance: f64,
    limit: usize,
) -> Vec<FixCandidate> {
    let target = normalize_plain(word.trim());
    if target.is_empty() {
        return Vec::new();
    }
    let mut hits: Vec<FixCandidate> = Vec::new();
    for (candidate, note) in dictionary {
        let cand_plain = normalize_plain(candidate);
        if cand_plain == target && candidate == word.trim() {
            continue;
        }
        let d = weighted_distance(&target, &cand_plain);
        if d <= max_distance && d > 0.0 {
            hits.push(FixCandidate {
                suggestion: candidate.clone(),
                distance: (d * 100.0).round() / 100.0,
                source_note: note.clone(),
            });
        } else if d == 0.0 && candidate != word.trim() {
            hits.push(FixCandidate {
                suggestion: candidate.clone(),
                distance: 0.0,
                source_note: note.clone(),
            });
        }
    }
    hits.sort_by(|a, b| a.distance.total_cmp(&b.distance));
    hits.truncate(limit.clamp(1, 20));
    hits
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prefers_arabic_orthographic_confusion_neighbors() {
        let dict = vec![
            ("إدارة".to_string(), "rule".to_string()),
            ("جدارة".to_string(), "rule".to_string()),
        ];
        let ranked = rank_candidates("ادارة", &dict, 2.0, 5);
        assert_eq!(ranked[0].suggestion, "إدارة");
        assert!(ranked[0].distance < ranked[1].distance);
    }
}
