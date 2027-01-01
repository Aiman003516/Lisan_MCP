"""Build `data/packs/pack_heritage_core.db` (`core_permissive` Layer 7 Heritage RAG index).

Contains strictly commercially safe, verified, verbatim Arabic evidence:
1. All clean-room rules & Cairo/Damascus Academy decisions (`rules/*.toml`, `Apache-2.0`).
2. All 5,866 vocalized Imla'i Quranic verses (`MAQAM Q_All_imlaay.csv`, `CC-BY-4.0`)
   with exact `surah_index`, `verse_index`, verbatim text, and normalized FTS5 index.

Zero NC/GPL/unverified content is included. Optional `wiktionary` (`CC-BY-SA-4.0`),
`classical` (`GPL-3.0`), and `openiti_nc` (`CC-BY-NC-SA-4.0` with OCR warning) are
queried dynamically from their isolated sidecars inside `src/layers/l7_rag.rs`.
"""

from __future__ import annotations

import csv
import sqlite3
import sys
import tomllib
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.normalize import normalize_plain, normalize_search  # noqa: E402

RULES_DIR = ROOT / "rules"
MAQAM_IMLAAY = ROOT / "data" / "packs" / "wave1_raw" / "maqam_full" / "data" / "Q_All_imlaay.csv"
OUT_DB = ROOT / "data" / "packs" / "pack_heritage_core.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS passages (
    doc_id          INTEGER PRIMARY KEY,
    kind            TEXT NOT NULL,          -- 'rule' | 'quran_imlaay'
    ref_key         TEXT NOT NULL,          -- rule_id or 'Q<surah>:<ayah>'
    work_title_ar   TEXT NOT NULL,
    author_ar       TEXT NOT NULL,
    volume_page     TEXT NOT NULL,          -- e.g. 'سورة 2، آية 255' or rule_id
    excerpt_ar      TEXT NOT NULL,          -- verbatim text (NEVER synthesized)
    excerpt_search  TEXT NOT NULL,          -- pre-normalized Arabic search text
    roots_hint      TEXT NOT NULL DEFAULT '',
    source_id       TEXT NOT NULL,
    license_spdx    TEXT NOT NULL,
    trust_tier      TEXT NOT NULL,
    ocr_warning     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_hp_ref ON passages(ref_key);
CREATE INDEX IF NOT EXISTS idx_hp_kind ON passages(kind);
CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
    work_title_ar,
    excerpt_search,
    roots_hint,
    ref_key,
    content='passages',
    content_rowid='doc_id',
    tokenize='unicode61 remove_diacritics 0'
);
"""


def _extract_surah_lemmas(rows: list[dict[str, str]]) -> str:
    seen = []
    seen_set = set()
    for r in rows:
        lex = (r.get("lex") or "").strip()
        if lex and lex not in seen_set:
            lp = normalize_search(lex)
            if lp and len(lp) >= 2:
                seen_set.add(lex)
                seen.append(lp)
    return " ".join(seen[:40])


def build_heritage_core(out_db: Path = OUT_DB) -> dict[str, int]:
    out_db.parent.mkdir(parents=True, exist_ok=True)
    if out_db.exists():
        out_db.unlink()

    conn = sqlite3.connect(str(out_db))
    conn.executescript(SCHEMA_SQL)

    rule_docs = 0
    for rf in sorted(RULES_DIR.glob("*.toml")):
        data = tomllib.loads(rf.read_text(encoding="utf-8"))
        for rule in data.get("rule", []):
            rid = str(rule.get("rule_id") or "")
            title = str(rule.get("rule_title_ar") or "")
            expl = str(rule.get("rule_explanation_ar") or "")
            ref_note = str(rule.get("source_ref_note") or rf.name)
            exs = rule.get("examples", [])
            ex_txt = " ".join(f"{e.get('wrong','')} -> {e.get('right','')}" for e in exs[:2])
            excerpt = f"{title}: {expl}" + (f" (مثال: {ex_txt})" if ex_txt else "")
            if not excerpt.strip():
                continue
            search_txt = normalize_search(f"{title} {expl} {ref_note} {ex_txt}")
            conn.execute(
                """
                INSERT INTO passages
                    (kind, ref_key, work_title_ar, author_ar, volume_page,
                     excerpt_ar, excerpt_search, roots_hint, source_id, license_spdx,
                     trust_tier, ocr_warning)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    "rule",
                    rid,
                    "قواعد Lisan_MCP المعيارية وقرارات المجامع اللغوية",
                    "مساهمو Lisan_MCP / قرارات القاهرة ودمشق",
                    f"{rid} — {ref_note}",
                    excerpt,
                    search_txt,
                    normalize_search(rid.replace(".", " ")),
                    "lisan_rules_v1",
                    "Apache-2.0",
                    "authored_rules",
                ),
            )
            rule_docs += 1

    quran_docs = 0
    if MAQAM_IMLAAY.exists():
        by_sv: dict[tuple[int, int], list[dict[str, str]]] = defaultdict(list)
        with MAQAM_IMLAAY.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                s = int(row["surah_index"])
                v = int(row["verse_index"])
                by_sv[(s, v)].append(row)

        # Enrich Quranic verses with true vocalized `tanzil_diac_imlaay` from tanzil_words.csv when present
        diac_by_sv: dict[tuple[int, int], str] = {}
        tanzil_csv = MAQAM_IMLAAY.parent / "tanzil_words.csv"
        if tanzil_csv.exists():
            tmp_sv: dict[tuple[int, int], list[str]] = defaultdict(list)
            with tanzil_csv.open(encoding="utf-8-sig", newline="") as tf:
                for tr in csv.DictReader(tf):
                    tw = (tr.get("tanzil_diac_imlaay") or "").strip()
                    if tw:
                        tmp_sv[(int(tr["surah_index"]), int(tr["verse_index"]))].append(tw)
            diac_by_sv = {k: " ".join(v) for k, v in tmp_sv.items()}

        for (s_idx, v_idx), rows in sorted(by_sv.items()):
            words = [(r.get("word") or "").strip() for r in rows if (r.get("word") or "").strip()]
            if not words:
                continue
            verse_text = diac_by_sv.get((s_idx, v_idx)) or " ".join(words)
            search_txt = normalize_search(verse_text)
            plain_lemmas = _extract_surah_lemmas(rows)
            # Also include plain tokens to maximize exact unvocalized recall
            plain_toks = normalize_plain(verse_text)
            conn.execute(
                """
                INSERT INTO passages
                    (kind, ref_key, work_title_ar, author_ar, volume_page,
                     excerpt_ar, excerpt_search, roots_hint, source_id, license_spdx,
                     trust_tier, ocr_warning)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    "quran_imlaay",
                    f"Q{s_idx}:{v_idx}",
                    "القرآن الكريم (الرسم الإملائي — MAQAM)",
                    "مصدر MAQAM الأكاديمي",
                    f"سورة {s_idx}، الآية {v_idx}",
                    verse_text,
                    f"{search_txt} {normalize_search(plain_toks)}",
                    plain_lemmas,
                    "maqam_quranic_corpus",
                    "CC-BY-4.0",
                    "primary_academic",
                ),
            )
            quran_docs += 1

    conn.execute("INSERT INTO passages_fts(passages_fts) VALUES('rebuild')")
    conn.execute("ANALYZE")
    conn.commit()
    conn.close()
    return {"rule_docs": rule_docs, "quran_docs": quran_docs, "total": rule_docs + quran_docs}


if __name__ == "__main__":
    stats = build_heritage_core()
    size_mb = round(OUT_DB.stat().st_size / (1024 * 1024), 2)
    print(f"[heritage_core] Built {OUT_DB.name} ({size_mb} MB): {stats}")
