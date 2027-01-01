"""Build unbracketed Quranic n-gram FNV-1a 64-bit hash table inside lisan_core.db.

Reads MAQAM_Q_All_uthmani.csv and MAQAM_Q_All_imlaay.csv (CC-BY-4.0) and stores:
- 5-grams of `normalize_search` tokens (both Uthmani & Imla'i) -> low false-shield rate
- 4-grams of `normalize_plain` tokens (Uthmani only) -> catches shorter Uthmani quotes

Uses canonical FNV-1a 64-bit (identical bit-for-bit to Rust `fnv1a_64_tokens`).
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import defaultdict
from pathlib import Path

from pipeline.normalize import normalize_plain, normalize_search

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "lisan_core.db"
DEFAULT_DATASETS = ROOT / "eval" / "datasets"

FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3
MASK64 = 0xFFFFFFFFFFFFFFFF


def fnv1a_64_bytes(data: bytes) -> int:
    h = FNV_OFFSET
    for b in data:
        h ^= b
        h = (h * FNV_PRIME) & MASK64
    return h


def u64_to_i64(val: int) -> int:
    return val if val < (1 << 63) else val - (1 << 64)


def hash_tokens(tokens: list[str]) -> int:
    return u64_to_i64(fnv1a_64_bytes(" ".join(tokens).encode("utf-8")))


def load_verses(csv_path: Path) -> list[list[str]]:
    verses: dict[tuple[int, int], list[str]] = defaultdict(list)
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            s = int(row["surah_index"])
            v = int(row["verse_index"])
            w = (row["word"] or "").strip()
            if w:
                verses[(s, v)].append(w)
    return [verses[k] for k in sorted(verses)]


def build_quran_ngrams(db_path: Path = DEFAULT_DB, datasets_dir: Path = DEFAULT_DATASETS) -> dict[str, int]:
    uth_path = datasets_dir / "MAQAM_Q_All_uthmani.csv"
    iml_path = datasets_dir / "MAQAM_Q_All_imlaay.csv"
    if not uth_path.exists() and not iml_path.exists():
        raise FileNotFoundError(f"MAQAM CSVs not found in {datasets_dir}")

    # hash64 -> (ngram_len, script_kind)
    hashes: dict[int, tuple[int, str]] = {}

    def add_hash(h: int, n: int, script: str) -> None:
        prev = hashes.get(h)
        if prev is None:
            hashes[h] = (n, script)
        elif prev[1] != script:
            hashes[h] = (min(prev[0], n), "both")

    if uth_path.exists():
        for words in load_verses(uth_path):
            plain_toks = [normalize_plain(w) for w in words]
            search_toks = [normalize_search(w) for w in words]
            plain_toks = [t for t in plain_toks if t]
            search_toks = [t for t in search_toks if t]
            # 4-grams (strict plain Uthmani)
            for i in range(len(plain_toks) - 3):
                add_hash(hash_tokens(plain_toks[i : i + 4]), 4, "uthmani")
            # 5-grams (search-folded)
            for i in range(len(search_toks) - 4):
                add_hash(hash_tokens(search_toks[i : i + 5]), 5, "uthmani")

    if iml_path.exists():
        for words in load_verses(iml_path):
            search_toks = [normalize_search(w) for w in words]
            search_toks = [t for t in search_toks if t]
            for i in range(len(search_toks) - 4):
                add_hash(hash_tokens(search_toks[i : i + 5]), 5, "imlaay")

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS quran_ngrams (
                hash64      INTEGER PRIMARY KEY,
                ngram_len   INTEGER NOT NULL,
                script_kind TEXT NOT NULL
            )
            """
        )
        conn.execute("DELETE FROM quran_ngrams")
        conn.executemany(
            "INSERT OR REPLACE INTO quran_ngrams (hash64, ngram_len, script_kind) VALUES (?, ?, ?)",
            [(h, n, s) for h, (n, s) in hashes.items()],
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
            ("quran_ngrams_count", str(len(hashes))),
        )
        conn.commit()
    finally:
        conn.close()

    n4 = sum(1 for n, _ in hashes.values() if n == 4)
    n5 = sum(1 for n, _ in hashes.values() if n == 5)
    return {"total_hashes": len(hashes), "ngram_4_uthmani_plain": n4, "ngram_5_search": n5}


def main() -> None:
    parser = argparse.ArgumentParser(description="Build MAQAM Quranic n-gram guard table")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--datasets-dir", type=Path, default=DEFAULT_DATASETS)
    args = parser.parse_args()
    stats = build_quran_ngrams(db_path=args.db, datasets_dir=args.datasets_dir)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
