"""Ingest verified permissive Arabic lexicons into Lisan_MCP's SQLite + FTS5 DB.

Supported downloaded sources (see data/downloads/manifest.json):
1. CAMeL Morph MSA v1.0 (`camel_morph_msa_v1.0.db`) — CC-BY-4.0, primary_academic
2. Arabic WordNet 4.1 (`awn4.xml.gz`) — CC-BY-4.0, translated_lexicon (AI-assisted disclosure preserved)
3. Ayaspell (`ayaspell_arb_alias.dic`) — MPL-1.1 (elected from GPL/LGPL/MPL tri-license), primary_academic

All entries pass through `pipeline.qa_gate` mechanical validation. Defective
entries are written to `quarantine` (never silently dropped), and cross-source
disagreements are recorded in `conflicts`.
"""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from pipeline.normalize import (
    is_arabic_letter,
    normalize_plain,
    normalize_search,
    normalize_vocalized,
)
from pipeline.qa_gate import (
    QaIssue,
    check_license_for_core,
    insert_quarantine,
    record_conflict,
    sha256_file,
    utc_now_iso,
    validate_lexicon_record,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DOWNLOADS = ROOT / "data" / "downloads"

CAMEL_POS_MAP: dict[str, str] = {
    "noun": "noun",
    "noun_num": "noun",
    "noun_quant": "noun",
    "noun_prop": "prop_noun",
    "verb": "verb",
    "verb_nom": "verb",
    "verb_pseudo": "verb",
    "adj": "adj",
    "adj_comp": "adj",
    "adj_num": "adj",
    "adv": "adv",
    "adv_rel": "adv",
    "abbrev": "noun",
    "conj": "func",
    "conj_sub": "func",
    "interj": "func",
    "part": "func",
    "part_connect": "func",
    "part_det": "func",
    "part_focus": "func",
    "part_fut": "func",
    "part_interrog": "func",
    "part_neg": "func",
    "part_restrict": "func",
    "part_verb": "func",
    "part_voc": "func",
    "prep": "func",
    "pron": "func",
    "pron_dem": "func",
    "pron_exclam": "func",
    "pron_rel": "func",
}

AWN_POS_MAP: dict[str, str] = {
    "n": "noun",
    "v": "verb",
    "a": "adj",
    "s": "adj",
    "r": "adv",
}

GENDER_MAP: dict[str, str] = {"m": "m", "f": "f", "mf": "mf"}
NUM_MAP: dict[str, str] = {"s": "sg", "d": "du", "p": "pl", "sg": "sg", "du": "du", "pl": "pl"}


def _register_source(
    conn: sqlite3.Connection,
    source_id: str,
    title_ar: str,
    title_en: str,
    author_or_org: str,
    version_or_ed: str,
    upstream_url: str,
    license_spdx: str,
    trust_tier: str,
    file_path: Path,
) -> str:
    ok, reason = check_license_for_core(license_spdx)
    if not ok:
        raise ValueError(reason)
    digest = sha256_file(file_path)
    conn.execute(
        """
        INSERT OR REPLACE INTO sources
            (source_id, title_ar, title_en, author_or_org, version_or_ed,
             upstream_url, license_spdx, redistribution_tier, trust_tier, sha256, imported_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'core_permissive', ?, ?, ?)
        """,
        (
            source_id,
            title_ar,
            title_en,
            author_or_org,
            version_or_ed,
            upstream_url,
            license_spdx,
            trust_tier,
            digest,
            utc_now_iso(),
        ),
    )
    return digest


def _get_or_create_root(
    conn: sqlite3.Connection,
    root_cache: dict[str, int],
    root_spaced: str,
    source_id: str,
) -> int:
    rid = root_cache.get(root_spaced)
    if rid is not None:
        return rid
    radicals = root_spaced.split()
    root_compact = "".join(radicals)
    conn.execute(
        """
        INSERT OR IGNORE INTO roots (root_spaced, root_compact, radical_count, source_id)
        VALUES (?, ?, ?, ?)
        """,
        (root_spaced, root_compact, len(radicals), source_id),
    )
    row = conn.execute("SELECT root_id FROM roots WHERE root_spaced = ?", (root_spaced,)).fetchone()
    rid = int(row[0])
    root_cache[root_spaced] = rid
    return rid


def _parse_camel_root(raw_root: str | None) -> str | None:
    if not raw_root or raw_root in ("NTWS", "NONE", "-", "0"):
        return None
    parts = [p.strip() for p in raw_root.split(".") if p.strip()]
    if not parts:
        return None
    return " ".join(parts)


def ingest_camel_morph(
    conn: sqlite3.Connection,
    db_path: Path,
    root_cache: dict[str, int],
    existing_roots_by_key: dict[tuple[str, str], tuple[str, str]],
) -> dict[str, Any]:
    """Parse ###STEMS### from CAMeL Morph MSA v1.0 ALMOR database."""
    source_id = "camel_morph_msa_v1"
    digest = _register_source(
        conn,
        source_id=source_id,
        title_ar="قاعدة صرفية CAMeL Morph للفصحى المعاصرة (v1.0)",
        title_en="CAMeL Morph MSA Morphological Database v1.0",
        author_or_org="CAMeL Lab (NYU Abu Dhabi)",
        version_or_ed="1.0 (LREC-COLING 2024)",
        upstream_url="https://github.com/CAMeL-Lab/camel_morph",
        license_spdx="CC-BY-4.0",
        trust_tier="primary_academic",
        file_path=db_path,
    )

    stats: dict[str, Any] = {
        "source_id": source_id,
        "sha256": digest,
        "license_spdx": "CC-BY-4.0",
        "trust_tier": "primary_academic",
        "rows_read": 0,
        "skipped_backoff": 0,
        "deduped_lemmas": 0,
        "lexicon_accepted": 0,
        "surface_accepted": 0,
        "quarantined": 0,
        "conflicts": 0,
    }

    seen_lemmas: set[tuple[str, str, str | None]] = set()
    seen_surfaces: set[str] = set()
    lex_batch: list[tuple[Any, ...]] = []
    surf_batch: list[tuple[Any, ...]] = []

    def flush() -> None:
        if lex_batch:
            conn.executemany(
                """
                INSERT INTO lexicon_entries
                    (lemma_vocalized, lemma_plain, lemma_search, root_id, root_spaced,
                     pattern_wazn, pos, gender, number_cat, gloss_ar, gloss_ar_search,
                     gloss_en, examples_json, citation_loc, source_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                lex_batch,
            )
            lex_batch.clear()
        if surf_batch:
            conn.executemany(
                """
                INSERT INTO surface_forms
                    (form_vocalized, form_plain, form_search, entry_id, proclitic,
                     stem_plain, enclitic, morph_tags_json, freq_rank, source_id)
                VALUES (?, ?, ?, NULL, NULL, ?, NULL, ?, NULL, ?)
                """,
                surf_batch,
            )
            surf_batch.clear()

    with db_path.open("r", encoding="utf-8") as f:
        in_stems = False
        for line in f:
            line = line.rstrip("\r\n")
            if line.startswith("###STEMS###"):
                in_stems = True
                continue
            if in_stems and line.startswith("###"):
                break
            if not in_stems or not line:
                continue

            stats["rows_read"] += 1
            parts = line.split("\t")
            if len(parts) < 3:
                insert_quarantine(
                    conn,
                    QaIssue(source_id, "MALFORMED_ROW", "Expected 3 tab-separated columns", {"line": line[:200]}),
                )
                stats["quarantined"] += 1
                continue

            stem_bare, _cat, feat_str = parts[0], parts[1], parts[2]
            kv: dict[str, str] = {}
            for tok in feat_str.split():
                if ":" in tok:
                    k, v = tok.split(":", 1)
                    kv[k] = v

            cm_src = kv.get("source", "lex")
            if cm_src == "backoff" or kv.get("lex") == "NOAN":
                stats["skipped_backoff"] += 1
                continue

            raw_pos = kv.get("pos", "")
            pos = CAMEL_POS_MAP.get(raw_pos)
            if pos is None:
                insert_quarantine(
                    conn,
                    QaIssue(source_id, "INVALID_POS", f"Unmapped CAMeL POS '{raw_pos}'", {"stem": stem_bare, "pos": raw_pos}),
                )
                stats["quarantined"] += 1
                continue

            raw_lex = kv.get("lex") or kv.get("diac") or stem_bare
            root_spaced = _parse_camel_root(kv.get("root"))
            raw_gloss_en = kv.get("gloss")
            gloss_en = raw_gloss_en.replace("_", " ").replace(";", "; ") if raw_gloss_en and raw_gloss_en != "NO_GLOSS" else None
            pattern = kv.get("pattern")
            if pattern in (None, "-", "0", ""):
                pattern = None
            gender = GENDER_MAP.get(kv.get("gen") or kv.get("form_gen") or "")
            number_cat = NUM_MAP.get(kv.get("num") or kv.get("form_num") or "")

            # Also track surface stem form in surface_forms (for spelling validation).
            stem_voc = normalize_vocalized(kv.get("diac") or stem_bare)
            stem_plain = normalize_plain(stem_bare)
            if stem_plain and stem_plain not in seen_surfaces and any(is_arabic_letter(c) for c in stem_plain):
                seen_surfaces.add(stem_plain)
                surf_batch.append(
                    (
                        stem_voc,
                        stem_plain,
                        normalize_search(stem_plain),
                        stem_plain,
                        json.dumps({"pos": raw_pos, "cm_src": cm_src}, ensure_ascii=False),
                        source_id,
                    )
                )
                stats["surface_accepted"] += 1

            record = {
                "lemma_vocalized": raw_lex,
                "pos": pos,
                "root_spaced": root_spaced or "",
                "gloss_en": gloss_en or "",
            }
            valid, issue = validate_lexicon_record(source_id, record)
            if not valid and issue is not None:
                insert_quarantine(conn, issue)
                stats["quarantined"] += 1
                continue

            voc = normalize_vocalized(raw_lex)
            plain = normalize_plain(voc)
            search = normalize_search(voc)

            dedup_key = (plain, pos, root_spaced)
            if dedup_key in seen_lemmas:
                stats["deduped_lemmas"] += 1
                continue
            seen_lemmas.add(dedup_key)

            # Track/detect cross-source root conflicts on (lemma_plain, pos).
            if root_spaced:
                ck = (plain, pos)
                prev = existing_roots_by_key.get(ck)
                if prev is None:
                    existing_roots_by_key[ck] = (source_id, root_spaced)
                elif prev[0] != source_id and prev[1] != root_spaced:
                    record_conflict(conn, plain, "root_spaced", prev[0], prev[1], source_id, root_spaced)
                    stats["conflicts"] += 1

            root_id = _get_or_create_root(conn, root_cache, root_spaced, source_id) if root_spaced else None
            citation_loc = f"camel_morph_msa_v1.0.db#STEMS(source={cm_src},pos={raw_pos})"

            lex_batch.append(
                (
                    voc,
                    plain,
                    search,
                    root_id,
                    root_spaced,
                    pattern,
                    pos,
                    gender,
                    number_cat,
                    None,
                    None,
                    gloss_en,
                    None,
                    citation_loc,
                    source_id,
                )
            )
            stats["lexicon_accepted"] += 1
            if len(lex_batch) >= 10000 or len(surf_batch) >= 10000:
                flush()

    flush()
    return stats


def ingest_awn4(
    conn: sqlite3.Connection,
    xml_gz_path: Path,
    existing_roots_by_key: dict[tuple[str, str], tuple[str, str]],
) -> dict[str, Any]:
    """Stream-parse Arabic WordNet 4.1 (WN-LMF XML.gz) into lexicon_entries."""
    source_id = "awn4_v4_1"
    digest = _register_source(
        conn,
        source_id=source_id,
        title_ar="الشبكة الدلالية العربية 4.1 (AWN4 - مترجمة بمساعدة ذكاء اصطناعي)",
        title_en="Arabic WordNet 4.1 (AI-assisted translation of OEWN 2024)",
        author_or_org="Salah Abdo (derived from Open English WordNet 2024)",
        version_or_ed="4.1 (2026-03-04)",
        upstream_url="https://github.com/Salah-Sal/arabic-wordnet-v4",
        license_spdx="CC-BY-4.0",
        trust_tier="translated_lexicon",
        file_path=xml_gz_path,
    )

    stats: dict[str, Any] = {
        "source_id": source_id,
        "sha256": digest,
        "license_spdx": "CC-BY-4.0",
        "trust_tier": "translated_lexicon",
        "synsets_read": 0,
        "entries_read": 0,
        "skipped_non_arabic_or_digit": 0,
        "deduped_lemmas": 0,
        "lexicon_accepted": 0,
        "quarantined": 0,
        "conflicts": 0,
    }

    # Pass 1: collect Synset -> (definition, examples[:3])
    synsets: dict[str, tuple[str | None, list[str]]] = {}
    with gzip.open(xml_gz_path, "rb") as gz:
        for _event, elem in ET.iterparse(gz, events=("end",)):
            tag = elem.tag.split("}")[-1]
            if tag == "Synset":
                stats["synsets_read"] += 1
                sid = elem.attrib.get("id", "")
                defn = None
                examples: list[str] = []
                for child in elem:
                    ctag = child.tag.split("}")[-1]
                    if ctag == "Definition" and child.text and defn is None:
                        defn = child.text.strip()
                    elif ctag == "Example" and child.text and len(examples) < 3:
                        examples.append(child.text.strip())
                if sid and (defn or examples):
                    synsets[sid] = (defn, examples)
                elem.clear()

    # Pass 2: stream LexicalEntry elements
    seen_keys: set[tuple[str, str, str]] = set()
    lex_batch: list[tuple[Any, ...]] = []

    def flush() -> None:
        if lex_batch:
            conn.executemany(
                """
                INSERT INTO lexicon_entries
                    (lemma_vocalized, lemma_plain, lemma_search, root_id, root_spaced,
                     pattern_wazn, pos, gender, number_cat, gloss_ar, gloss_ar_search,
                     gloss_en, examples_json, citation_loc, source_id)
                VALUES (?, ?, ?, NULL, NULL, NULL, ?, NULL, NULL, ?, ?, NULL, ?, ?, ?)
                """,
                lex_batch,
            )
            lex_batch.clear()

    with gzip.open(xml_gz_path, "rb") as gz:
        for _event, elem in ET.iterparse(gz, events=("end",)):
            tag = elem.tag.split("}")[-1]
            if tag != "LexicalEntry":
                continue
            stats["entries_read"] += 1
            lemma_form = ""
            raw_pos = ""
            synset_id = ""
            for child in elem:
                ctag = child.tag.split("}")[-1]
                if ctag == "Lemma":
                    lemma_form = (child.attrib.get("writtenForm") or "").strip()
                    raw_pos = (child.attrib.get("partOfSpeech") or "").strip()
                elif ctag == "Sense" and not synset_id:
                    synset_id = (child.attrib.get("synset") or "").strip()
            elem.clear()

            # Skip digit-leading calendar/number entries (e.g. "1 أغسطس") and Latin-only items.
            if not lemma_form or lemma_form[0].isdigit() or not any(is_arabic_letter(c) for c in lemma_form):
                stats["skipped_non_arabic_or_digit"] += 1
                continue

            pos = AWN_POS_MAP.get(raw_pos)
            if pos is None:
                insert_quarantine(
                    conn,
                    QaIssue(source_id, "INVALID_POS", f"Unmapped AWN4 POS '{raw_pos}'", {"lemma": lemma_form}),
                )
                stats["quarantined"] += 1
                continue

            defn, examples = synsets.get(synset_id, (None, []))
            record = {
                "lemma_vocalized": lemma_form,
                "pos": pos,
                "gloss_ar": defn or "",
            }
            valid, issue = validate_lexicon_record(source_id, record)
            if not valid and issue is not None:
                insert_quarantine(conn, issue)
                stats["quarantined"] += 1
                continue

            voc = normalize_vocalized(lemma_form)
            plain = normalize_plain(voc)
            search = normalize_search(voc)

            # Deduplicate identical (plain, pos, synset_id) while preserving distinct senses.
            dk = (plain, pos, synset_id)
            if dk in seen_keys:
                stats["deduped_lemmas"] += 1
                continue
            seen_keys.add(dk)

            # Keep reference in existing_roots_by_key untouched (AWN4 carries no root field).
            _ = existing_roots_by_key

            gloss_ar_search = normalize_search(defn) if defn else None
            examples_json = json.dumps(examples, ensure_ascii=False) if examples else None
            citation_loc = f"awn4.xml.gz#{synset_id}" if synset_id else "awn4.xml.gz"

            lex_batch.append(
                (
                    voc,
                    plain,
                    search,
                    pos,
                    defn,
                    gloss_ar_search,
                    examples_json,
                    citation_loc,
                    source_id,
                )
            )
            stats["lexicon_accepted"] += 1
            if len(lex_batch) >= 10000:
                flush()

    flush()
    return stats


def ingest_ayaspell(conn: sqlite3.Connection, dic_path: Path) -> dict[str, Any]:
    """Parse Ayaspell arb_alias.dic (MPL-1.1) into surface_forms."""
    source_id = "ayaspell_v3_5"
    digest = _register_source(
        conn,
        source_id=source_id,
        title_ar="معجم آية سبيل للتدقيق الإملائي العربي (Ayaspell)",
        title_en="Ayaspell Arabic Spellcheck Dictionary (arb_alias.dic)",
        author_or_org="Taha Zerrouki / Linuxscout (Ayaspell Project)",
        version_or_ed="3.5 (master)",
        upstream_url="https://github.com/linuxscout/ayaspell",
        license_spdx="MPL-1.1",
        trust_tier="primary_academic",
        file_path=dic_path,
    )

    stats: dict[str, Any] = {
        "source_id": source_id,
        "sha256": digest,
        "license_spdx": "MPL-1.1",
        "trust_tier": "primary_academic",
        "lines_read": 0,
        "skipped_markers_or_headers": 0,
        "deduped": 0,
        "surface_accepted": 0,
        "quarantined": 0,
    }

    seen_plain: set[str] = set()
    batch: list[tuple[Any, ...]] = []
    current_section = "unknown"
    in_header = False

    def flush() -> None:
        if batch:
            conn.executemany(
                """
                INSERT INTO surface_forms
                    (form_vocalized, form_plain, form_search, entry_id, proclitic,
                     stem_plain, enclitic, morph_tags_json, freq_rank, source_id)
                VALUES (?, ?, ?, NULL, NULL, ?, NULL, ?, NULL, ?)
                """,
                batch,
            )
            batch.clear()

    with dic_path.open("r", encoding="utf-8", errors="replace") as f:
        for line_no, raw_line in enumerate(f, start=1):
            stats["lines_read"] += 1
            s = raw_line.strip()
            if not s or line_no == 1:
                stats["skipped_markers_or_headers"] += 1
                continue
            if s.startswith(":::"):
                in_header = not in_header
                stats["skipped_markers_or_headers"] += 1
                continue
            if in_header:
                current_section = s
                stats["skipped_markers_or_headers"] += 1
                continue
            if s.startswith("#") or s.endswith(".dic") or s.isdigit():
                stats["skipped_markers_or_headers"] += 1
                continue

            # Strip trailing Hunspell metadata tabs and affix alias flags (e.g. "word/229\t10").
            token = s.split("\t", 1)[0].split("/", 1)[0].strip()
            if not token or "\ufffd" in token:
                if "\ufffd" in token:
                    insert_quarantine(
                        conn,
                        QaIssue(source_id, "INVALID_UNICODE", "Replacement char U+FFFD", {"line": line_no, "raw": s[:80]}),
                    )
                    stats["quarantined"] += 1
                else:
                    stats["skipped_markers_or_headers"] += 1
                continue

            plain = normalize_plain(token)
            if not plain or not any(is_arabic_letter(c) for c in plain):
                stats["skipped_markers_or_headers"] += 1
                continue
            if plain in seen_plain:
                stats["deduped"] += 1
                continue
            seen_plain.add(plain)

            batch.append(
                (
                    normalize_vocalized(token),
                    plain,
                    normalize_search(plain),
                    plain,
                    json.dumps({"section": current_section}, ensure_ascii=False),
                    source_id,
                )
            )
            stats["surface_accepted"] += 1
            if len(batch) >= 20000:
                flush()

    flush()
    return stats


def ingest_all_downloads(
    conn: sqlite3.Connection,
    downloads_dir: Path = DEFAULT_DOWNLOADS,
) -> dict[str, Any]:
    """Ingest all present permissive downloaded sources and rebuild lexicon_fts."""
    root_cache: dict[str, int] = {}
    for row in conn.execute("SELECT root_spaced, root_id FROM roots"):
        root_cache[row[0]] = int(row[1])

    existing_roots_by_key: dict[tuple[str, str], tuple[str, str]] = {}
    for row in conn.execute(
        "SELECT lemma_plain, pos, source_id, root_spaced FROM lexicon_entries WHERE root_spaced IS NOT NULL"
    ):
        existing_roots_by_key.setdefault((row[0], row[1]), (row[2], row[3]))

    source_reports: list[dict[str, Any]] = []

    camel_path = downloads_dir / "camel_morph_msa_v1.0.db"
    if camel_path.exists():
        print(f"[ingest] Parsing {camel_path.name} ...", flush=True)
        rep = ingest_camel_morph(conn, camel_path, root_cache, existing_roots_by_key)
        conn.commit()
        source_reports.append(rep)
        print(
            f"[ingest] CAMeL Morph done: {rep['lexicon_accepted']:,} lemmas, "
            f"{rep['surface_accepted']:,} stems, {rep['quarantined']:,} quarantined",
            flush=True,
        )

    awn_path = downloads_dir / "awn4.xml.gz"
    if awn_path.exists():
        print(f"[ingest] Parsing {awn_path.name} ...", flush=True)
        rep = ingest_awn4(conn, awn_path, existing_roots_by_key)
        conn.commit()
        source_reports.append(rep)
        print(
            f"[ingest] AWN4 done: {rep['lexicon_accepted']:,} entries, "
            f"{rep['synsets_read']:,} synsets, {rep['quarantined']:,} quarantined",
            flush=True,
        )

    aya_path = downloads_dir / "ayaspell_arb_alias.dic"
    if aya_path.exists():
        print(f"[ingest] Parsing {aya_path.name} ...", flush=True)
        rep = ingest_ayaspell(conn, aya_path)
        conn.commit()
        source_reports.append(rep)
        print(
            f"[ingest] Ayaspell done: {rep['surface_accepted']:,} surface forms, "
            f"{rep['quarantined']:,} quarantined",
            flush=True,
        )

    # Rebuild FTS5 index cleanly from populated lexicon_entries.
    print("[ingest] Rebuilding FTS5 index ...", flush=True)
    conn.execute("INSERT INTO lexicon_fts(lexicon_fts) VALUES('rebuild')")
    conn.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)",
        ("lexicon_pack_status", "populated_core_permissive" if source_reports else "empty_awaiting_verified_sources"),
    )
    conn.commit()

    return {"sources_ingested": source_reports}
