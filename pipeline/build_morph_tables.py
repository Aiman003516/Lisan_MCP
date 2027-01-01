"""Import full CAMeL Morph MSA v1.0 ALMOR tables into `data/lisan_core.db`.

Creates compact, indexed tables enabling a 100% deterministic Rust ALMOR
morphological analyzer (Layer 3):
- `morph_cats`     (category name -> compact integer ID)
- `morph_prefixes` (bare key, cat_id, diac, prc3/2/1/0, gloss)
- `morph_suffixes` (bare key, cat_id, diac, form_gen, form_num, stt, cas, enc0, gloss)
- `morph_stems`    (bare key, cat_id, diac, lex, root_spaced, pattern, pos, gen, num, per, asp, vox, mod, stt, cas, gloss, cm_src)
- `morph_table_ab` (p_cat_id, x_cat_id)
- `morph_table_bc` (x_cat_id, s_cat_id)
- `morph_table_ac` (p_cat_id, s_cat_id)

Source: CAMeL Morph MSA v1.0 (`CC-BY-4.0`, primary_academic).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from pipeline.normalize import normalize_vocalized

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CAMEL = ROOT / "data" / "downloads" / "camel_morph_msa_v1.0.db"
DEFAULT_DB = ROOT / "data" / "lisan_core.db"

SCHEMA_SQL = """
DROP TABLE IF EXISTS morph_table_ac;
DROP TABLE IF EXISTS morph_table_bc;
DROP TABLE IF EXISTS morph_table_ab;
DROP TABLE IF EXISTS morph_stems;
DROP TABLE IF EXISTS morph_suffixes;
DROP TABLE IF EXISTS morph_prefixes;
DROP TABLE IF EXISTS morph_cats;

CREATE TABLE morph_cats (
    cat_id   INTEGER PRIMARY KEY,
    cat_name TEXT NOT NULL UNIQUE
);

CREATE TABLE morph_prefixes (
    key    TEXT NOT NULL,
    cat_id INTEGER NOT NULL,
    diac   TEXT NOT NULL,
    bw     TEXT,
    gloss  TEXT,
    prc    TEXT
);
CREATE INDEX idx_morph_pref_key ON morph_prefixes(key);

CREATE TABLE morph_suffixes (
    key      TEXT NOT NULL,
    cat_id   INTEGER NOT NULL,
    diac     TEXT NOT NULL,
    bw       TEXT,
    gloss    TEXT,
    form_gen TEXT,
    form_num TEXT,
    stt      TEXT,
    cas      TEXT,
    enc0     TEXT
);
CREATE INDEX idx_morph_suff_key ON morph_suffixes(key);

CREATE TABLE morph_stems (
    key         TEXT NOT NULL,
    cat_id      INTEGER NOT NULL,
    diac        TEXT NOT NULL,
    lex         TEXT NOT NULL,
    root_spaced TEXT,
    pattern     TEXT,
    pos         TEXT,
    gen         TEXT,
    num         TEXT,
    per         TEXT,
    asp         TEXT,
    vox         TEXT,
    mood        TEXT,
    stt         TEXT,
    cas         TEXT,
    gloss       TEXT,
    cm_src      TEXT
);
CREATE INDEX idx_morph_stems_key ON morph_stems(key);

CREATE TABLE morph_table_ab (
    p_cat_id INTEGER NOT NULL,
    x_cat_id INTEGER NOT NULL,
    PRIMARY KEY (p_cat_id, x_cat_id)
) WITHOUT ROWID;

CREATE TABLE morph_table_bc (
    x_cat_id INTEGER NOT NULL,
    s_cat_id INTEGER NOT NULL,
    PRIMARY KEY (x_cat_id, s_cat_id)
) WITHOUT ROWID;

CREATE TABLE morph_table_ac (
    p_cat_id INTEGER NOT NULL,
    s_cat_id INTEGER NOT NULL,
    PRIMARY KEY (p_cat_id, s_cat_id)
) WITHOUT ROWID;
"""


def _parse_kv(feat_str: str) -> dict[str, str]:
    kv: dict[str, str] = {}
    for tok in feat_str.split():
        if ":" in tok:
            k, v = tok.split(":", 1)
            kv[k] = v
    return kv


def _clean_root(raw: str | None) -> str | None:
    if not raw or raw in ("NTWS", "NONE", "-", "0"):
        return None
    parts = [p.strip() for p in raw.split(".") if p.strip()]
    if not (3 <= len(parts) <= 5):
        return None
    return " ".join(parts)


def _clean_opt(val: str | None) -> str | None:
    if val in (None, "", "-", "0", "na", "NO_GLOSS"):
        return None
    return val


def build_morph_tables(camel_path: Path = DEFAULT_CAMEL, db_path: Path = DEFAULT_DB) -> dict[str, Any]:
    if not camel_path.exists():
        raise FileNotFoundError(f"CAMeL Morph DB not found: {camel_path}")
    if not db_path.exists():
        raise FileNotFoundError(f"Lisan DB not found: {db_path}")

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_SQL)

        cat_map: dict[str, int] = {}

        def get_cat_id(name: str) -> int:
            cid = cat_map.get(name)
            if cid is not None:
                return cid
            cid = len(cat_map) + 1
            cat_map[name] = cid
            return cid

        pref_rows: list[tuple[Any, ...]] = []
        suff_rows: list[tuple[Any, ...]] = []
        stem_rows: list[tuple[Any, ...]] = []
        ab_rows: set[tuple[int, int]] = set()
        bc_rows: set[tuple[int, int]] = set()
        ac_rows: set[tuple[int, int]] = set()

        # Also deduplicate exact duplicate prefixes/suffixes/stems to keep DB lean
        seen_pref: set[tuple[str, int, str, str | None]] = set()
        seen_suff: set[tuple[str, int, str, str | None]] = set()

        cur_section: str | None = None
        skipped_backoff = 0

        with camel_path.open("r", encoding="utf-8") as f:
            for line in f:
                s = line.rstrip("\r\n")
                if s.startswith("###") and s.endswith("###"):
                    cur_section = s
                    continue
                if not s or not cur_section:
                    continue

                if cur_section == "###PREFIXES###":
                    parts = s.split("\t")
                    if len(parts) < 3:
                        continue
                    key, cat, feat = parts[0], parts[1], parts[2]
                    kv = _parse_kv(feat)
                    if kv.get("source") == "backoff":
                        continue
                    cid = get_cat_id(cat)
                    diac = normalize_vocalized(kv.get("diac", ""))
                    bw = _clean_opt(kv.get("bw"))
                    dk = (key, cid, diac, bw)
                    if dk in seen_pref:
                        continue
                    seen_pref.add(dk)
                    gloss = kv.get("gloss", "").replace("_", " ") or None
                    prc = ",".join(
                        f"{k}={kv[k]}"
                        for k in ("prc3", "prc2", "prc1", "prc0")
                        if kv.get(k) not in (None, "", "0", "na")
                    ) or None
                    pref_rows.append((key, cid, diac, bw, gloss, prc))

                elif cur_section == "###SUFFIXES###":
                    parts = s.split("\t")
                    if len(parts) < 3:
                        continue
                    key, cat, feat = parts[0], parts[1], parts[2]
                    kv = _parse_kv(feat)
                    if kv.get("source") == "backoff":
                        continue
                    cid = get_cat_id(cat)
                    diac = normalize_vocalized(kv.get("diac", ""))
                    bw = _clean_opt(kv.get("bw"))
                    dk = (key, cid, diac, bw)
                    if dk in seen_suff:
                        continue
                    seen_suff.add(dk)
                    gloss = kv.get("gloss", "").replace("_", " ") or None
                    suff_rows.append(
                        (
                            key,
                            cid,
                            diac,
                            bw,
                            gloss,
                            _clean_opt(kv.get("form_gen")),
                            _clean_opt(kv.get("form_num")),
                            _clean_opt(kv.get("stt")),
                            _clean_opt(kv.get("cas")),
                            _clean_opt(kv.get("enc0")),
                        )
                    )

                elif cur_section == "###STEMS###":
                    parts = s.split("\t")
                    if len(parts) < 3:
                        continue
                    key, cat, feat = parts[0], parts[1], parts[2]
                    kv = _parse_kv(feat)
                    cm_src = kv.get("source", "lex")
                    if cm_src == "backoff" or kv.get("lex") == "NOAN":
                        skipped_backoff += 1
                        continue
                    cid = get_cat_id(cat)
                    diac = normalize_vocalized(kv.get("diac") or key)
                    lex = normalize_vocalized(kv.get("lex") or diac)
                    gloss = _clean_opt(kv.get("gloss"))
                    if gloss:
                        gloss = gloss.replace("_", " ").replace(";", "; ")
                    stem_rows.append(
                        (
                            key,
                            cid,
                            diac,
                            lex,
                            _clean_root(kv.get("root")),
                            _clean_opt(kv.get("pattern")),
                            _clean_opt(kv.get("pos")),
                            _clean_opt(kv.get("gen") or kv.get("form_gen")),
                            _clean_opt(kv.get("num") or kv.get("form_num")),
                            _clean_opt(kv.get("per")),
                            _clean_opt(kv.get("asp")),
                            _clean_opt(kv.get("vox")),
                            _clean_opt(kv.get("mod")),
                            _clean_opt(kv.get("stt")),
                            _clean_opt(kv.get("cas")),
                            gloss,
                            cm_src,
                        )
                    )

                elif cur_section == "###TABLE AB###":
                    toks = s.split()
                    if len(toks) == 2:
                        ab_rows.add((get_cat_id(toks[0]), get_cat_id(toks[1])))
                elif cur_section == "###TABLE BC###":
                    toks = s.split()
                    if len(toks) == 2:
                        bc_rows.add((get_cat_id(toks[0]), get_cat_id(toks[1])))
                elif cur_section == "###TABLE AC###":
                    toks = s.split()
                    if len(toks) == 2:
                        ac_rows.add((get_cat_id(toks[0]), get_cat_id(toks[1])))

        conn.executemany(
            "INSERT INTO morph_cats (cat_id, cat_name) VALUES (?, ?)",
            [(cid, name) for name, cid in cat_map.items()],
        )
        conn.executemany(
            "INSERT INTO morph_prefixes (key, cat_id, diac, bw, gloss, prc) VALUES (?, ?, ?, ?, ?, ?)",
            pref_rows,
        )
        conn.executemany(
            """INSERT INTO morph_suffixes
               (key, cat_id, diac, bw, gloss, form_gen, form_num, stt, cas, enc0)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            suff_rows,
        )
        conn.executemany(
            """INSERT INTO morph_stems
               (key, cat_id, diac, lex, root_spaced, pattern, pos, gen, num, per, asp, vox, mood, stt, cas, gloss, cm_src)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            stem_rows,
        )
        conn.executemany("INSERT OR IGNORE INTO morph_table_ab VALUES (?, ?)", list(ab_rows))
        conn.executemany("INSERT OR IGNORE INTO morph_table_bc VALUES (?, ?)", list(bc_rows))
        conn.executemany("INSERT OR IGNORE INTO morph_table_ac VALUES (?, ?)", list(ac_rows))
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
            ("morph_almor_status", "camel_morph_msa_v1_full"),
        )
        conn.commit()
        conn.execute("ANALYZE")

        return {
            "cats": len(cat_map),
            "prefixes": len(pref_rows),
            "suffixes": len(suff_rows),
            "stems": len(stem_rows),
            "skipped_backoff": skipped_backoff,
            "table_ab": len(ab_rows),
            "table_bc": len(bc_rows),
            "table_ac": len(ac_rows),
            "db_size_bytes": db_path.stat().st_size,
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build full ALMOR morphological tables in lisan_core.db")
    parser.add_argument("--camel", type=Path, default=DEFAULT_CAMEL)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    print(json.dumps(build_morph_tables(args.camel, args.db), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
