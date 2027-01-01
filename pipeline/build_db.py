"""Build Lisan_MCP's SQLite + FTS5 database from schema/ and rules/*.toml.

Optionally ingests a verified permissive CSV lexicon via --lexicon-csv (running
every record through the mechanical QA gate, quarantining defective rows, and
recording cross-source conflicts instead of silently overwriting).

Usage:
    python -m pipeline.build_db
    python -m pipeline.build_db --out data/lisan_core.db --report data/qa_report.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import tomllib
from pathlib import Path
from typing import Any

from pipeline.normalize import normalize_plain, normalize_search, normalize_vocalized
from pipeline.qa_gate import (
    check_license_for_core,
    insert_quarantine,
    record_conflict,
    sha256_file,
    utc_now_iso,
    validate_lexicon_record,
    validate_rule_record,
)

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMA = ROOT / "schema" / "lisan_schema.sql"
DEFAULT_RULES_DIR = ROOT / "rules"
DEFAULT_OUT = ROOT / "data" / "lisan_core.db"
DEFAULT_REPORT = ROOT / "data" / "qa_report.json"


def _compute_rules_sha256(rule_files: list[Path]) -> str:
    import hashlib

    h = hashlib.sha256()
    for p in sorted(rule_files):
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()


def ingest_lexicon_csv(
    conn: sqlite3.Connection,
    csv_path: Path,
    source_id: str,
    title_ar: str,
    title_en: str,
    author_or_org: str,
    version_or_ed: str,
    upstream_url: str,
    license_spdx: str,
    trust_tier: str,
) -> dict[str, int]:
    """Ingest a CSV lexicon through the mechanical QA gate + conflict detector."""
    ok, reason = check_license_for_core(license_spdx)
    if not ok:
        raise ValueError(reason)

    digest = sha256_file(csv_path)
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

    stats = {"read": 0, "accepted": 0, "quarantined": 0, "conflicts": 0}
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            stats["read"] += 1
            valid, issue = validate_lexicon_record(source_id, row)
            if not valid and issue is not None:
                insert_quarantine(conn, issue)
                stats["quarantined"] += 1
                continue

            voc = normalize_vocalized(row["lemma_vocalized"].strip())
            plain = normalize_plain(voc)
            search = normalize_search(voc)
            root_spaced = (row.get("root_spaced") or "").strip() or None
            pattern_wazn = (row.get("pattern_wazn") or "").strip() or None
            pos = row["pos"].strip()
            gloss_ar = (row.get("gloss_ar") or "").strip() or None
            gloss_ar_search = normalize_search(gloss_ar) if gloss_ar else None
            gloss_en = (row.get("gloss_en") or "").strip() or None
            citation_loc = (row.get("citation_loc") or "").strip() or None

            # Cross-source conflict check on root_spaced for identical lemma_plain + pos.
            if root_spaced:
                existing = conn.execute(
                    """
                    SELECT source_id, root_spaced FROM lexicon_entries
                    WHERE lemma_plain = ? AND pos = ? AND root_spaced IS NOT NULL
                    LIMIT 1
                    """,
                    (plain, pos),
                ).fetchone()
                if existing and existing[1] != root_spaced and existing[0] != source_id:
                    record_conflict(
                        conn,
                        plain,
                        "root_spaced",
                        existing[0],
                        existing[1],
                        source_id,
                        root_spaced,
                    )
                    stats["conflicts"] += 1

            root_id = None
            if root_spaced:
                radicals = root_spaced.split()
                root_compact = "".join(radicals)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO roots
                        (root_spaced, root_compact, radical_count, source_id)
                    VALUES (?, ?, ?, ?)
                    """,
                    (root_spaced, root_compact, len(radicals), source_id),
                )
                row_id = conn.execute(
                    "SELECT root_id FROM roots WHERE root_spaced = ?", (root_spaced,)
                ).fetchone()
                root_id = row_id[0] if row_id else None

            cur = conn.execute(
                """
                INSERT INTO lexicon_entries
                    (lemma_vocalized, lemma_plain, lemma_search, root_id, root_spaced,
                     pattern_wazn, pos, gender, number_cat, gloss_ar, gloss_ar_search,
                     gloss_en, examples_json, citation_loc, source_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    voc,
                    plain,
                    search,
                    root_id,
                    root_spaced,
                    pattern_wazn,
                    pos,
                    (row.get("gender") or "").strip() or None,
                    (row.get("number_cat") or "").strip() or None,
                    gloss_ar,
                    gloss_ar_search,
                    gloss_en,
                    None,
                    citation_loc,
                    source_id,
                ),
            )
            entry_id = cur.lastrowid
            conn.execute(
                """
                INSERT INTO lexicon_fts(rowid, lemma_search, root_spaced, gloss_ar_search)
                VALUES (?, ?, ?, ?)
                """,
                (entry_id, search, root_spaced or "", gloss_ar_search or ""),
            )
            stats["accepted"] += 1

    return stats


def build_database(
    out_path: Path = DEFAULT_OUT,
    report_path: Path = DEFAULT_REPORT,
    schema_path: Path = DEFAULT_SCHEMA,
    rules_dir: Path = DEFAULT_RULES_DIR,
    with_downloads: bool = False,
    downloads_dir: Path = ROOT / "data" / "downloads",
) -> dict[str, Any]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.exists():
        out_path.unlink()

    rule_files = sorted(rules_dir.glob("*.toml"))
    conn = sqlite3.connect(str(out_path))
    try:
        conn.executescript(schema_path.read_text(encoding="utf-8"))

        rules_sha = _compute_rules_sha256(rule_files)
        conn.execute(
            """
            INSERT INTO sources
                (source_id, title_ar, title_en, author_or_org, version_or_ed,
                 upstream_url, license_spdx, redistribution_tier, trust_tier, sha256, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'core_permissive', 'authored_rules', ?, ?)
            """,
            (
                "lisan_rules_v1",
                "قواعد Lisan_MCP الإملائية والأسلوبية (clean-room)",
                "Lisan_MCP Clean-Room Orthography & Style Rules",
                "Lisan_MCP Contributors",
                "0.1.0",
                "https://github.com/lisan-mcp/lisan-mcp",
                "Apache-2.0",
                rules_sha,
                utc_now_iso(),
            ),
        )

        rules_loaded = 0
        rule_errors: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        for rf in rule_files:
            data = tomllib.loads(rf.read_text(encoding="utf-8"))
            for rule in data.get("rule", []):
                rid = str(rule.get("rule_id") or "")
                errs = validate_rule_record(rule)
                if rid in seen_ids:
                    errs.append(f"Duplicate rule_id: {rid}")
                if errs:
                    rule_errors.append({"file": rf.name, "rule_id": rid, "errors": errs})
                    continue
                seen_ids.add(rid)

                payload = {
                    "wrong": rule.get("wrong", []),
                    "right": rule.get("right"),
                    "right_map": rule.get("right_map", {}),
                    "regex": rule.get("regex"),
                    "capture_group": rule.get("capture_group", 1),
                }
                conn.execute(
                    """
                    INSERT INTO rules
                        (rule_id, category, areta_tag, arabigee_path, level, severity,
                         orthography_school, rule_title_ar, rule_explanation_ar,
                         pattern_type, pattern_payload, examples_json, source_id, source_ref_note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rid,
                        rule["category"],
                        rule["areta_tag"],
                        rule["arabigee_path"],
                        rule["level"],
                        rule["severity"],
                        rule.get("orthography_school", "general"),
                        rule["rule_title_ar"],
                        rule["rule_explanation_ar"],
                        rule["pattern_type"],
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(rule.get("examples", []), ensure_ascii=False),
                        rule["source_id"],
                        rule["source_ref_note"],
                    ),
                )
                rules_loaded += 1

        if rule_errors:
            raise ValueError(f"Rule validation failed: {rule_errors}")

        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("schema_version", "1.0"))
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("built_at", utc_now_iso()))
        conn.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("lexicon_pack_status", "empty_awaiting_verified_sources"))
        conn.commit()

        ingest_summary: dict[str, Any] = {"sources_ingested": []}
        if with_downloads:
            from pipeline.ingest_sources import ingest_all_downloads

            ingest_summary = ingest_all_downloads(conn, downloads_dir=downloads_dir)

        conn.execute("ANALYZE")
        conn.execute("VACUUM")

        sources_count = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        roots_count = conn.execute("SELECT COUNT(*) FROM roots").fetchone()[0]
        lex_count = conn.execute("SELECT COUNT(*) FROM lexicon_entries").fetchone()[0]
        surface_count = conn.execute("SELECT COUNT(*) FROM surface_forms").fetchone()[0]
        quarantine_count = conn.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0]
        conflicts_count = conn.execute("SELECT COUNT(*) FROM conflicts").fetchone()[0]
        q_reasons = dict(
            conn.execute(
                "SELECT reason_code, COUNT(*) FROM quarantine GROUP BY reason_code ORDER BY COUNT(*) DESC"
            ).fetchall()
        )
        conn.close()

        report: dict[str, Any] = {
            "built_at": utc_now_iso(),
            "db_path": str(out_path),
            "db_size_bytes": out_path.stat().st_size,
            "db_sha256": sha256_file(out_path),
            "rules_loaded": rules_loaded,
            "rule_files": [p.name for p in rule_files],
            "sources_count": sources_count,
            "roots_count": roots_count,
            "lexicon_entries": lex_count,
            "surface_forms": surface_count,
            "quarantine_count": quarantine_count,
            "quarantine_by_reason": q_reasons,
            "conflicts_count": conflicts_count,
            "ingest_details": ingest_summary["sources_ingested"],
            "note": (
                "All core permissive packs ingested locally via mechanical QA gate. "
                "AWN4 carries trust_tier='translated_lexicon' (AI-assisted translation). "
                "Qabas remains excluded until its dataset license is directly verified."
                if with_downloads
                else (
                    "No third-party dictionary rows bundled in this build. Pass --with-downloads "
                    "to ingest verified permissive packs from data/downloads/."
                )
            ),
        }
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        try:
            conn.close()
        except Exception:
            pass


def refresh_rules_only(
    db_path: Path = DEFAULT_OUT,
    report_path: Path = DEFAULT_REPORT,
    rules_dir: Path = DEFAULT_RULES_DIR,
) -> dict[str, Any]:
    """Reload rules/*.toml into an existing database without re-ingesting lexicons."""
    if not db_path.exists():
        raise FileNotFoundError(f"Database not found: {db_path}")
    rule_files = sorted(rules_dir.glob("*.toml"))
    conn = sqlite3.connect(str(db_path))
    try:
        rules_sha = _compute_rules_sha256(rule_files)
        conn.execute("DELETE FROM rules")
        conn.execute(
            """
            INSERT OR REPLACE INTO sources
                (source_id, title_ar, title_en, author_or_org, version_or_ed,
                 upstream_url, license_spdx, redistribution_tier, trust_tier, sha256, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'core_permissive', 'authored_rules', ?, ?)
            """,
            (
                "lisan_rules_v1",
                "قواعد Lisan_MCP الإملائية والأسلوبية (clean-room)",
                "Lisan_MCP Clean-Room Orthography & Style Rules",
                "Lisan_MCP Contributors",
                "0.1.0",
                "https://github.com/lisan-mcp/lisan-mcp",
                "Apache-2.0",
                rules_sha,
                utc_now_iso(),
            ),
        )
        rules_loaded = 0
        rule_errors: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for rf in rule_files:
            data = tomllib.loads(rf.read_text(encoding="utf-8"))
            for rule in data.get("rule", []):
                rid = str(rule.get("rule_id") or "")
                errs = validate_rule_record(rule)
                if rid in seen_ids:
                    errs.append(f"Duplicate rule_id: {rid}")
                if errs:
                    rule_errors.append({"file": rf.name, "rule_id": rid, "errors": errs})
                    continue
                seen_ids.add(rid)
                payload = {
                    "wrong": rule.get("wrong", []),
                    "right": rule.get("right"),
                    "right_map": rule.get("right_map", {}),
                    "regex": rule.get("regex"),
                    "capture_group": rule.get("capture_group", 1),
                }
                conn.execute(
                    """
                    INSERT INTO rules
                        (rule_id, category, areta_tag, arabigee_path, level, severity,
                         orthography_school, rule_title_ar, rule_explanation_ar,
                         pattern_type, pattern_payload, examples_json, source_id, source_ref_note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rid,
                        rule["category"],
                        rule["areta_tag"],
                        rule["arabigee_path"],
                        rule["level"],
                        rule["severity"],
                        rule.get("orthography_school", "general"),
                        rule["rule_title_ar"],
                        rule["rule_explanation_ar"],
                        rule["pattern_type"],
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(rule.get("examples", []), ensure_ascii=False),
                        rule["source_id"],
                        rule["source_ref_note"],
                    ),
                )
                rules_loaded += 1
        if rule_errors:
            raise ValueError(f"Rule validation failed: {rule_errors}")
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", ("rules_refreshed_at", utc_now_iso()))
        conn.commit()
        conn.close()

        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
        report["rules_loaded"] = rules_loaded
        report["rules_refreshed_at"] = utc_now_iso()
        report["db_size_bytes"] = db_path.stat().st_size
        report["db_sha256"] = sha256_file(db_path)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        try:
            conn.close()
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Lisan_MCP SQLite + FTS5 database")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument(
        "--with-downloads",
        action="store_true",
        help="Ingest verified permissive lexicons from data/downloads/",
    )
    parser.add_argument(
        "--rules-only",
        action="store_true",
        help="Reload rules/*.toml into an existing DB without re-ingesting lexicons",
    )
    parser.add_argument(
        "--downloads-dir",
        type=Path,
        default=ROOT / "data" / "downloads",
    )
    args = parser.parse_args()
    if args.rules_only:
        report = refresh_rules_only(db_path=args.out, report_path=args.report)
    else:
        report = build_database(
            out_path=args.out,
            report_path=args.report,
            with_downloads=args.with_downloads,
            downloads_dir=args.downloads_dir,
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
