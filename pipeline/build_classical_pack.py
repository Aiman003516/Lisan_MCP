"""Build optional sidecar classical pack: `data/packs/pack_classical.db`.

Strictly separate from permissive `data/lisan_core.db` because Lane's Lexicon DB
carries GPL-3.0 (copyleft_pack) and Kaikki Arabic Wiktionary carries CC-BY-SA-4.0
(sharealike_pack). Loaded at runtime via read-only `ATTACH DATABASE ... AS classical`.

Sources supported when present in `data/downloads/`:
- `lane_extracted/lexicon.sqlite` (Lane's Arabic-English Lexicon, GPL-3.0)
- `kaikki_arabic.jsonl` (optional future ingestion, CC-BY-SA-4.0)
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from pipeline.normalize import (
    is_arabic_letter,
    normalize_plain,
    normalize_search,
    normalize_vocalized,
)
from pipeline.qa_gate import sha256_file, utc_now_iso

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA = ROOT / "schema" / "lisan_schema.sql"
DEFAULT_LANE = ROOT / "data" / "downloads" / "lane_extracted" / "lexicon.sqlite"
DEFAULT_OUT = ROOT / "data" / "packs" / "pack_classical.db"
DEFAULT_REPORT = ROOT / "data" / "packs" / "classical_qa_report.json"

RE_XML_TAG = re.compile(r"<[^>]+>")
RE_WS = re.compile(r"\s+")


def xml_to_plain_gloss(xml_text: str | None, max_len: int = 800) -> str | None:
    if not xml_text:
        return None
    cleaned = RE_XML_TAG.sub(" ", xml_text)
    cleaned = html.unescape(cleaned)
    cleaned = RE_WS.sub(" ", cleaned).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def format_root_spaced(raw_root: str | None) -> tuple[str | None, str | None, int | None]:
    if not raw_root:
        return None, None, None
    letters = [c for c in normalize_plain(raw_root) if is_arabic_letter(c)]
    if not (3 <= len(letters) <= 5):
        return None, None, None
    return " ".join(letters), "".join(letters), len(letters)


def infer_pos(itype: str | None) -> str:
    s = (itype or "").lower()
    if "verb" in s or re.search(r"\b(form|[1-9])\b", s) or "r. q." in s:
        return "verb"
    if "adj" in s or "part." in s:
        return "adj"
    if "prep" in s or "conj" in s or "particle" in s:
        return "func"
    return "noun"


def ingest_lane(dst: sqlite3.Connection, lane_path: Path) -> dict[str, Any]:
    source_id = "lane_lexicon_v1"
    digest = sha256_file(lane_path)
    dst.execute(
        """
        INSERT OR REPLACE INTO sources
            (source_id, title_ar, title_en, author_or_org, version_or_ed,
             upstream_url, license_spdx, redistribution_tier, trust_tier, sha256, imported_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'copyleft_pack', 'primary_academic', ?, ?)
        """,
        (
            source_id,
            "معجم لين العربي-الإنجليزي (Lane's Arabic-English Lexicon)",
            "Lane's Arabic-English Lexicon (Perseus / laneslexicon SQLite)",
            "Edward William Lane (1863-1893); digitized by Perseus & laneslexicon",
            "v1.0 (LexiconDatabase)",
            "https://github.com/laneslexicon/LexiconDatabase",
            "GPL-3.0",
            digest,
            utc_now_iso(),
        ),
    )

    src = sqlite3.connect(str(lane_path))
    root_cache: dict[str, int] = {}
    batch: list[tuple[Any, ...]] = []
    read_count = 0
    accepted = 0
    skipped = 0

    try:
        rows = src.execute(
            "SELECT root, word, headword, bareword, itype, xml, page, nodeid FROM entry"
        )
        for raw_root, word, headword, bareword, itype, xml_text, page, nodeid in rows:
            read_count += 1
            raw_lemma = (headword or word or bareword or "").strip()
            if not raw_lemma or not any(is_arabic_letter(c) for c in raw_lemma):
                skipped += 1
                continue

            voc = normalize_vocalized(raw_lemma)
            plain = normalize_plain(voc)
            search = normalize_search(voc)
            if not search:
                skipped += 1
                continue

            root_spaced, root_compact, rad_count = format_root_spaced(raw_root)
            root_id = None
            if root_spaced and root_compact and rad_count:
                root_id = root_cache.get(root_spaced)
                if root_id is None:
                    dst.execute(
                        """
                        INSERT OR IGNORE INTO roots (root_spaced, root_compact, radical_count, source_id)
                        VALUES (?, ?, ?, ?)
                        """,
                        (root_spaced, root_compact, rad_count, source_id),
                    )
                    r = dst.execute(
                        "SELECT root_id FROM roots WHERE root_spaced = ?", (root_spaced,)
                    ).fetchone()
                    root_id = int(r[0]) if r else None
                    if root_id is not None:
                        root_cache[root_spaced] = root_id

            pos = infer_pos(itype)
            gloss_en = xml_to_plain_gloss(xml_text)
            citation = f"Lane's Lexicon, p. {page}, node={nodeid}" if page else f"Lane's Lexicon, node={nodeid}"
            batch.append(
                (
                    voc,
                    plain,
                    search,
                    root_id,
                    root_spaced,
                    itype or None,
                    pos,
                    None,
                    None,
                    None,
                    None,
                    gloss_en,
                    None,
                    citation,
                    source_id,
                )
            )
            accepted += 1
            if len(batch) >= 5000:
                dst.executemany(
                    """
                    INSERT INTO lexicon_entries
                        (lemma_vocalized, lemma_plain, lemma_search, root_id, root_spaced,
                         pattern_wazn, pos, gender, number_cat, gloss_ar, gloss_ar_search,
                         gloss_en, examples_json, citation_loc, source_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    batch,
                )
                batch.clear()

        if batch:
            dst.executemany(
                """
                INSERT INTO lexicon_entries
                    (lemma_vocalized, lemma_plain, lemma_search, root_id, root_spaced,
                     pattern_wazn, pos, gender, number_cat, gloss_ar, gloss_ar_search,
                     gloss_en, examples_json, citation_loc, source_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                batch,
            )
        dst.commit()
    finally:
        src.close()

    return {
        "source_id": source_id,
        "license_spdx": "GPL-3.0",
        "redistribution_tier": "copyleft_pack",
        "sha256": digest,
        "rows_read": read_count,
        "accepted": accepted,
        "skipped": skipped,
        "roots_indexed": len(root_cache),
    }


def build_classical_pack(
    out_path: Path = DEFAULT_OUT,
    report_path: Path = DEFAULT_REPORT,
    lane_path: Path = DEFAULT_LANE,
) -> dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    conn = sqlite3.connect(str(out_path))
    try:
        conn.executescript(DEFAULT_SCHEMA.read_text(encoding="utf-8"))
        sources_ingested: list[dict[str, Any]] = []

        if lane_path.exists():
            print(f"[classical] Ingesting {lane_path.name} ...", flush=True)
            rep = ingest_lane(conn, lane_path)
            sources_ingested.append(rep)
            print(
                f"[classical] Lane done: {rep['accepted']:,} entries, {rep['roots_indexed']:,} roots",
                flush=True,
            )
        else:
            raise FileNotFoundError(f"Lane SQLite DB not found at {lane_path}")

        print("[classical] Rebuilding FTS5 index ...", flush=True)
        conn.execute("INSERT INTO lexicon_fts(lexicon_fts) VALUES('rebuild')")
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("pack_type", "classical_copyleft_sharealike"))
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("built_at", utc_now_iso()))
        conn.commit()
        conn.execute("ANALYZE")
        conn.execute("VACUUM")
        lex_count = conn.execute("SELECT COUNT(*) FROM lexicon_entries").fetchone()[0]
        roots_count = conn.execute("SELECT COUNT(*) FROM roots").fetchone()[0]
        conn.close()

        report = {
            "built_at": utc_now_iso(),
            "db_path": str(out_path),
            "db_size_bytes": out_path.stat().st_size,
            "db_sha256": sha256_file(out_path),
            "roots_count": roots_count,
            "lexicon_entries": lex_count,
            "sources_ingested": sources_ingested,
            "note": (
                "Optional sidecar pack isolated from permissive lisan_core.db. "
                "OpenITI (CC-BY-NC-SA-4.0) is intentionally excluded to keep this pack free of NC restrictions."
            ),
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        try:
            conn.close()
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Build optional pack_classical.db sidecar")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--lane", type=Path, default=DEFAULT_LANE)
    args = parser.parse_args()
    print(json.dumps(build_classical_pack(args.out, args.report, args.lane), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
