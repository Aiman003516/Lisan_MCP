"""Build optional ShareAlike pack: `data/packs/pack_arwiktionary.db` (`CC-BY-SA-4.0`).

Streams `kaikki_arabic.jsonl.gz` (English Wiktionary structured Arabic dictionary
from kaikki.org) into the canonical `lisan_schema.sql` format for read-only
`ATTACH DATABASE ... AS wiktionary` lookup.
"""

from __future__ import annotations

import argparse
import gzip
import json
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
DEFAULT_INPUT = ROOT / "data" / "downloads" / "colab_bundle" / "sharealike" / "kaikki_arabic.jsonl.gz"
DEFAULT_OUT = ROOT / "data" / "packs" / "pack_arwiktionary.db"
DEFAULT_REPORT = ROOT / "data" / "packs" / "arwiktionary_qa_report.json"

POS_MAP: dict[str, str] = {
    "noun": "noun",
    "name": "prop_noun",
    "verb": "verb",
    "adj": "adj",
    "adv": "adv",
    "pron": "func",
    "prep": "func",
    "conj": "func",
    "particle": "func",
    "intj": "func",
    "det": "func",
    "num": "noun",
    "phrase": "noun",
    "proverb": "noun",
    "prefix": "func",
    "suffix": "func",
    "affix": "func",
    "root": "noun",
}


def _extract_canonical_arabic(obj: dict[str, Any]) -> str | None:
    for form in obj.get("forms") or []:
        tags = form.get("tags") or []
        val = (form.get("form") or "").strip()
        if "canonical" in tags and val and any(is_arabic_letter(c) for c in val):
            return val
    w = (obj.get("word") or "").strip()
    if w and any(is_arabic_letter(c) for c in w):
        return w
    return None


def _extract_root(obj: dict[str, Any]) -> str | None:
    for tpl in obj.get("etymology_templates") or []:
        name = tpl.get("name")
        if name in ("ar-root", "ar-rootbox", "root"):
            args = tpl.get("args") or {}
            if name in ("ar-root", "ar-rootbox"):
                # Both formats exist: args={"1": "ر ت ب"} OR args={"1": "ر", "2": "ت", "3": "ب"}
                arg1 = str(args.get("1") or "").strip()
                rads = [c for c in arg1 if is_arabic_letter(c)]
                if 3 <= len(rads) <= 5:
                    return " ".join(rads)
                rads2 = [str(args[k]).strip() for k in ("1", "2", "3", "4", "5") if k in args]
                rads2 = [r for r in rads2 if len(r) == 1 and is_arabic_letter(r)]
                if 3 <= len(rads2) <= 5:
                    return " ".join(rads2)
            else:
                cand = str(args.get("2") or "").strip()
                rads = [c for c in cand if is_arabic_letter(c)]
                if 3 <= len(rads) <= 5:
                    return " ".join(rads)
    return None


def build_arwiktionary_pack(
    input_path: Path = DEFAULT_INPUT,
    out_path: Path = DEFAULT_OUT,
    report_path: Path = DEFAULT_REPORT,
) -> dict[str, Any]:
    if not input_path.exists():
        raise FileNotFoundError(f"Kaikki Arabic file not found: {input_path}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    digest = sha256_file(input_path)
    source_id = "kaikki_arwiktionary_v1"

    conn = sqlite3.connect(str(out_path))
    try:
        conn.executescript(DEFAULT_SCHEMA.read_text(encoding="utf-8"))
        conn.execute(
            """
            INSERT INTO sources
                (source_id, title_ar, title_en, author_or_org, version_or_ed,
                 upstream_url, license_spdx, redistribution_tier, trust_tier, sha256, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'sharealike_pack', 'community_wiki', ?, ?)
            """,
            (
                source_id,
                "ويكاموس العربي عبر Kaikki (Wiktionary)",
                "Arabic Dictionary from English Wiktionary (kaikki.org)",
                "Wiktionary Contributors / Tatu Ylonen (wiktextract)",
                "2026-10-30",
                "https://kaikki.org/dictionary/Arabic/",
                "CC-BY-SA-4.0",
                digest,
                utc_now_iso(),
            ),
        )

        root_cache: dict[str, int] = {}
        batch: list[tuple[Any, ...]] = []
        lines_read = 0
        accepted = 0
        skipped_no_ar = 0
        skipped_no_gloss = 0
        deduped = 0
        seen: set[tuple[str, str, str]] = set()

        def flush() -> None:
            if batch:
                conn.executemany(
                    """
                    INSERT INTO lexicon_entries
                        (lemma_vocalized, lemma_plain, lemma_search, root_id, root_spaced,
                         pattern_wazn, pos, gender, number_cat, gloss_ar, gloss_ar_search,
                         gloss_en, examples_json, citation_loc, source_id)
                    VALUES (?, ?, ?, ?, ?, NULL, ?, NULL, NULL, NULL, NULL, ?, ?, ?, ?)
                    """,
                    batch,
                )
                batch.clear()

        with gzip.open(input_path, "rt", encoding="utf-8", errors="replace") as f:
            for line in f:
                lines_read += 1
                s = line.strip()
                if not s:
                    continue
                try:
                    obj = json.loads(s)
                except json.JSONDecodeError:
                    continue

                if obj.get("lang_code") and obj.get("lang_code") != "ar":
                    skipped_no_ar += 1
                    continue

                raw_lemma = _extract_canonical_arabic(obj)
                if not raw_lemma:
                    skipped_no_ar += 1
                    continue

                glosses: list[str] = []
                examples: list[str] = []
                for sense in obj.get("senses") or []:
                    for g in sense.get("glosses") or []:
                        gt = str(g).strip()
                        if gt and gt not in glosses and len(glosses) < 5:
                            glosses.append(gt)
                    for ex in sense.get("examples") or []:
                        if isinstance(ex, dict) and ex.get("text") and len(examples) < 3:
                            examples.append(str(ex["text"]).strip())

                if not glosses:
                    skipped_no_gloss += 1
                    continue

                voc = normalize_vocalized(raw_lemma)
                plain = normalize_plain(voc)
                search = normalize_search(voc)
                if not search:
                    skipped_no_ar += 1
                    continue

                pos = POS_MAP.get(str(obj.get("pos") or "").lower(), "noun")
                gloss_en = "; ".join(glosses)
                if len(gloss_en) > 700:
                    gloss_en = gloss_en[:699].rstrip() + "…"

                dk = (plain, pos, gloss_en[:80])
                if dk in seen:
                    deduped += 1
                    continue
                seen.add(dk)

                root_spaced = _extract_root(obj)
                root_id = None
                if root_spaced:
                    root_id = root_cache.get(root_spaced)
                    if root_id is None:
                        rads = root_spaced.split()
                        conn.execute(
                            "INSERT OR IGNORE INTO roots (root_spaced, root_compact, radical_count, source_id) VALUES (?, ?, ?, ?)",
                            (root_spaced, "".join(rads), len(rads), source_id),
                        )
                        r = conn.execute(
                            "SELECT root_id FROM roots WHERE root_spaced = ?", (root_spaced,)
                        ).fetchone()
                        root_id = int(r[0]) if r else None
                        if root_id is not None:
                            root_cache[root_spaced] = root_id

                examples_json = json.dumps(examples, ensure_ascii=False) if examples else None
                citation = f"kaikki.org Arabic Wiktionary: {obj.get('word', raw_lemma)} ({pos})"

                batch.append(
                    (
                        voc,
                        plain,
                        search,
                        root_id,
                        root_spaced,
                        pos,
                        gloss_en,
                        examples_json,
                        citation,
                        source_id,
                    )
                )
                accepted += 1
                if len(batch) >= 10000:
                    flush()

        flush()
        conn.commit()
        print("[wiktionary] Rebuilding FTS5 index ...", flush=True)
        conn.execute("INSERT INTO lexicon_fts(lexicon_fts) VALUES('rebuild')")
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("pack_type", "arwiktionary_sharealike"))
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("built_at", utc_now_iso()))
        conn.commit()
        conn.execute("ANALYZE")
        conn.execute("VACUUM")
        conn.close()

        report = {
            "built_at": utc_now_iso(),
            "db_path": str(out_path),
            "db_size_bytes": out_path.stat().st_size,
            "db_sha256": sha256_file(out_path),
            "source_id": source_id,
            "license_spdx": "CC-BY-SA-4.0",
            "redistribution_tier": "sharealike_pack",
            "trust_tier": "community_wiki",
            "lines_read": lines_read,
            "accepted": accepted,
            "skipped_no_ar": skipped_no_ar,
            "skipped_no_gloss": skipped_no_gloss,
            "deduped": deduped,
            "roots_indexed": len(root_cache),
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        try:
            conn.close()
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Build pack_arwiktionary.db from Kaikki Arabic JSONL.gz")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    print(json.dumps(build_arwiktionary_pack(args.input, args.out, args.report), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
