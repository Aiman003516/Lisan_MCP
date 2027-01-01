"""Compile CALIMA-GLF-01 (`CC-BY-4.0`) pickle cache into a compact, zero-pickle SQLite sidecar.

Output: `data/packs/pack_gulf_dialect.db` (strictly `core_permissive`, `commercial_ok: true`).
"""

from __future__ import annotations

import pickle
import sqlite3
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_ZIP = (
    ROOT
    / "data"
    / "packs"
    / "wave1_raw"
    / "calima_glf_01"
    / "disambig_ranking_cache_calima-glf-01-1.1.0.zip"
)
OUT_DB = ROOT / "data" / "packs" / "pack_gulf_dialect.db"

sys.path.insert(0, str(ROOT))
from pipeline.normalize import normalize_plain  # noqa: E402


def build_gulf_pack(src_zip: Path = SRC_ZIP, out_db: Path = OUT_DB) -> dict[str, int]:
    if not src_zip.exists():
        raise FileNotFoundError(f"Missing CALIMA-GLF-01 cache at {src_zip}")

    with zipfile.ZipFile(src_zip) as zf:
        with zf.open("default_cache.pickle") as f:
            cache_obj = pickle.load(f)
    raw_data = getattr(cache_obj, "_Cache__data", cache_obj)

    rows_by_key: dict[tuple[str, str, str], tuple[str, str, str, str, str, str]] = {}
    for key, val in raw_data.items():
        if not isinstance(key, tuple) or not key or not isinstance(key[0], str):
            continue
        surface_raw = key[0].strip()
        surface_plain = normalize_plain(surface_raw)
        if not surface_plain or len(surface_plain) < 2:
            continue
        if not val or not isinstance(val, list):
            continue
        top = val[0]
        an = getattr(top, "analysis", None)
        if not isinstance(an, dict):
            continue
        lex = str(an.get("lex") or "").strip()
        pos = str(an.get("pos") or (key[1][0] if len(key) > 1 and isinstance(key[1], tuple) and key[1] else "")).strip()
        gloss = str(an.get("gloss") or "").strip()[:160]
        prc0 = str(an.get("prc0") or "").strip()
        diac = str(an.get("diac") or surface_raw).strip()
        dedup_key = (surface_plain, lex, pos)
        if dedup_key not in rows_by_key:
            rows_by_key[dedup_key] = (surface_plain, diac, lex, pos, gloss, prc0)

    out_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = out_db.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    con = sqlite3.connect(tmp_db)
    con.execute("PRAGMA journal_mode = OFF;")
    con.execute("PRAGMA synchronous = OFF;")
    con.execute(
        """
        CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)
        """
    )
    con.execute(
        """
        CREATE TABLE gulf_forms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            surface_plain TEXT NOT NULL,
            diac TEXT NOT NULL,
            lemma TEXT,
            pos TEXT,
            gloss TEXT,
            prc0 TEXT,
            source_id TEXT NOT NULL DEFAULT 'calima_glf_01'
        )
        """
    )
    con.executemany(
        """
        INSERT INTO gulf_forms (surface_plain, diac, lemma, pos, gloss, prc0)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        rows_by_key.values(),
    )
    con.execute("CREATE INDEX idx_gulf_plain ON gulf_forms(surface_plain);")
    unique_surfaces = con.execute("SELECT COUNT(DISTINCT surface_plain) FROM gulf_forms").fetchone()[0]
    con.executemany(
        "INSERT INTO meta (k, v) VALUES (?, ?)",
        [
            ("source_id", "calima_glf_01"),
            ("license_spdx", "CC-BY-4.0"),
            ("commercial_ok", "true"),
            ("rows", str(len(rows_by_key))),
            ("unique_surfaces", str(unique_surfaces)),
        ],
    )
    con.commit()
    con.execute("VACUUM;")
    con.close()

    if out_db.exists():
        out_db.unlink()
    tmp_db.rename(out_db)
    return {
        "rows": len(rows_by_key),
        "unique_surfaces": int(unique_surfaces),
        "size_bytes": out_db.stat().st_size,
    }


if __name__ == "__main__":
    stats = build_gulf_pack()
    print(f"Built {OUT_DB}: {stats}")
