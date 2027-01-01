"""Build isolated Non-Commercial classical pack: `data/packs/pack_openiti_nc.db`.

Strictly separated from `lisan_core.db` (`core_permissive`), `pack_classical.db`
(`GPL-3.0`), and `pack_arwiktionary.db` (`CC-BY-SA-4.0`) because OpenITI carries
`CC-BY-NC-SA-4.0` (`user_nc`).

Performs structure-aware paragraph/section chunking across all 8 classical Arabic
lexicons (preserving book title, section heading, and `PageV..P..` citation) and
indexes both headings and full Arabic body text into FTS5 (`gloss_ar_search`).
NEVER used for automated L1–L4 orthography rules.
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from pipeline.normalize import is_arabic_letter, normalize_plain, normalize_search, normalize_vocalized
from pipeline.qa_gate import sha256_file, utc_now_iso

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA = ROOT / "schema" / "lisan_schema.sql"
DEFAULT_DIR = ROOT / "data" / "downloads" / "colab_bundle" / "openiti_nc"
DEFAULT_OUT = ROOT / "data" / "packs" / "pack_openiti_nc.db"
DEFAULT_REPORT = ROOT / "data" / "packs" / "openiti_nc_qa_report.json"

BOOKS: list[tuple[str, str, str, str, str, str]] = [
    ("openiti_lisan_al_arab", "0711IbnManzur_LisanAlArab.mARkdown.gz", "لسان العرب", "Lisan al-Arab", "Ibn Manzur (d. 711 AH)", "https://github.com/OpenITI/0725AH"),
    ("openiti_taj_al_arus", "1205Zabidi_TajAlArus.txt.gz", "تاج العروس", "Taj al-Arus", "Murtada al-Zabidi (d. 1205 AH)", "https://github.com/OpenITI/1225AH"),
    ("openiti_qamus_muhit", "0817Firuzabadi_QamusMuhit.txt.gz", "القاموس المحيط", "al-Qamus al-Muhit", "al-Fayruzabadi (d. 817 AH)", "https://github.com/OpenITI/0825AH"),
    ("openiti_sihah", "0393Jawhari_Sihah.txt.gz", "تاج اللغة وصحاح العربية", "al-Sihah (Taj al-Lugha)", "al-Jawhari (d. 393 AH)", "https://github.com/OpenITI/0400AH"),
    ("openiti_muntakhab_sihah", "0393Jawhari_MuntakhabSihah.txt.gz", "المنتخب من صحاح الجوهري", "Muntakhab min Sihah al-Jawhari", "al-Jawhari (d. 393 AH)", "https://github.com/OpenITI/0400AH"),
    ("openiti_maqayis", "0395IbnFaris_MaqayisAlLugha.txt.gz", "معجم مقاييس اللغة", "Mu'jam Maqayis al-Lugha", "Ibn Faris (d. 395 AH)", "https://github.com/OpenITI/0400AH"),
    ("openiti_ayn", "0170Khalil_KitabAlAyn.txt.gz", "كتاب العين", "Kitab al-Ayn", "al-Khalil ibn Ahmad (d. 170 AH)", "https://github.com/OpenITI/0175AH"),
    ("openiti_asas_balagha", "0538Zamakhshari_AsasAlBalagha.txt.gz", "أساس البلاغة", "Asas al-Balagha", "al-Zamakhshari (d. 538 AH)", "https://github.com/OpenITI/0550AH"),
]

RE_PAGE = re.compile(r"PageV\d+P\d+")
RE_WS = re.compile(r"\s+")
RE_OPENITI_MARK = re.compile(r"(?:^|\s)(?:###\s*\|+|~~|#|\(\*\)|ms\d+|@\s*\d+\s*@)")
RE_AR_HEAD = re.compile(r"[\u0621-\u064A][\u0621-\u065F\u0670]{1,25}")


def clean_openiti_text(text: str) -> str:
    txt = RE_PAGE.sub(" ", text)
    txt = RE_OPENITI_MARK.sub(" ", txt)
    txt = txt.replace("¶", " ").replace("~~~", " ").replace("~~", " ").replace("\ufffd", "")
    txt = RE_WS.sub(" ", txt).strip(" -_:;،.")
    return txt


def iter_book_chunks(gz_path: Path, max_chunk_chars: int = 900) -> list[tuple[str, str, str]]:
    """Yield `(heading_or_lead, cleaned_paragraph, location_tag)` tuples."""
    chunks: list[tuple[str, str, str]] = []
    seen_header = False
    cur_section = ""
    cur_page = ""
    cur_buf: list[str] = []

    def flush() -> None:
        if not cur_buf:
            return
        raw = " ".join(cur_buf)
        cur_buf.clear()
        for pm in RE_PAGE.finditer(raw):
            cur_page_local = pm.group(0)
            nonlocal cur_page
            cur_page = cur_page_local
        cleaned = clean_openiti_text(raw)
        if len(cleaned) < 25 or not any(is_arabic_letter(c) for c in cleaned):
            return
        # Cap huge passages cleanly into readable reference snippets
        parts = (
            [cleaned[i : i + max_chunk_chars] for i in range(0, len(cleaned), max_chunk_chars)]
            if len(cleaned) > max_chunk_chars
            else [cleaned]
        )
        for idx, part in enumerate(parts):
            head = cur_section.strip()
            if not head:
                m = RE_AR_HEAD.search(part)
                head = m.group(0) if m else part.split()[0]
            if len(head) > 60:
                head = head[:60].rstrip()
            loc_parts = [p for p in (cur_section[:50].strip(), cur_page, f"part {idx+1}" if len(parts) > 1 else "") if p]
            chunks.append((head, part.strip(), " | ".join(loc_parts)))

    with gzip.open(gz_path, "rt", encoding="utf-8", errors="replace") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not seen_header:
                if "#META#Header#End#" in line:
                    seen_header = True
                continue
            if not line or line.startswith("#META#"):
                continue
            pm = RE_PAGE.search(line)
            if pm:
                cur_page = pm.group(0)
            if line.startswith("###"):
                flush()
                heading = clean_openiti_text(line)
                if heading:
                    cur_section = heading
                continue
            if line.startswith("# "):
                flush()
                cur_buf.append(line[2:])
            elif line.startswith("~~"):
                cur_buf.append(line[2:])
            else:
                cur_buf.append(line)
    flush()
    return chunks


def build_openiti_pack(
    openiti_dir: Path = DEFAULT_DIR,
    out_path: Path = DEFAULT_OUT,
    report_path: Path = DEFAULT_REPORT,
) -> dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    conn = sqlite3.connect(str(out_path))
    try:
        conn.executescript(DEFAULT_SCHEMA.read_text(encoding="utf-8"))
        book_stats: list[dict[str, Any]] = []
        total_chunks = 0

        for source_id, filename, title_ar, title_en, author, repo_url in BOOKS:
            gz_path = openiti_dir / filename
            if not gz_path.exists():
                print(f"[openiti_nc] SKIP missing {filename}", flush=True)
                continue
            digest = sha256_file(gz_path)
            conn.execute(
                """
                INSERT INTO sources
                    (source_id, title_ar, title_en, author_or_org, version_or_ed,
                     upstream_url, license_spdx, redistribution_tier, trust_tier, sha256, imported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'user_nc', 'ocr_digitized', ?, ?)
                """,
                (
                    source_id,
                    title_ar,
                    title_en,
                    author,
                    "OpenITI RELEASE",
                    repo_url,
                    "CC-BY-NC-SA-4.0",
                    digest,
                    utc_now_iso(),
                ),
            )
            print(f"[openiti_nc] Chunking {title_en} ({filename}) ...", flush=True)
            chunks = iter_book_chunks(gz_path)
            rows = []
            for head, body, loc in chunks:
                voc = normalize_vocalized(head)
                plain = normalize_plain(voc)
                search = normalize_search(voc)
                body_search = normalize_search(body)
                if not body_search:
                    continue
                citation = f"{title_ar} — {loc}" if loc else title_ar
                rows.append(
                    (
                        voc,
                        plain,
                        search or plain or voc,
                        "noun",
                        body,
                        body_search,
                        citation,
                        source_id,
                    )
                )
            conn.executemany(
                """
                INSERT INTO lexicon_entries
                    (lemma_vocalized, lemma_plain, lemma_search, root_id, root_spaced,
                     pattern_wazn, pos, gender, number_cat, gloss_ar, gloss_ar_search,
                     gloss_en, examples_json, citation_loc, source_id)
                VALUES (?, ?, ?, NULL, NULL, NULL, ?, NULL, NULL, ?, ?, NULL, NULL, ?, ?)
                """,
                rows,
            )
            conn.commit()
            total_chunks += len(rows)
            book_stats.append(
                {
                    "source_id": source_id,
                    "title_ar": title_ar,
                    "filename": filename,
                    "sha256": digest,
                    "chunks": len(rows),
                }
            )
            print(f"[openiti_nc]   -> {len(rows):,} structured passages", flush=True)

        print("[openiti_nc] Rebuilding FTS5 index ...", flush=True)
        conn.execute("INSERT INTO lexicon_fts(lexicon_fts) VALUES('rebuild')")
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("pack_type", "openiti_classical_user_nc"))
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
            "license_spdx": "CC-BY-NC-SA-4.0",
            "redistribution_tier": "user_nc",
            "trust_tier": "ocr_digitized",
            "books_ingested": len(book_stats),
            "total_passages": total_chunks,
            "books": book_stats,
            "note": (
                "Strictly isolated Non-Commercial classical reference pack (digitized printed editions). "
                "NEVER used to train or drive L1–L4 orthography rules."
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
    parser = argparse.ArgumentParser(description="Build isolated pack_openiti_nc.db (CC-BY-NC-SA-4.0)")
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args()
    print(json.dumps(build_openiti_pack(args.dir, args.out, args.report), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
