"""Unit tests for Lisan_MCP Python normalizer, QA gate, quarantine, conflicts, and SQLite FTS5."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from pipeline.build_db import build_database, ingest_lexicon_csv
from pipeline.normalize import normalize_plain, normalize_search, normalize_vocalized
from pipeline.qa_gate import check_license_for_core, validate_lexicon_record

ROOT = Path(__file__).resolve().parent.parent


class TestNormalizerParity(unittest.TestCase):
    def test_golden_vectors(self) -> None:
        vectors = json.loads((ROOT / "tests" / "golden_norm.json").read_text(encoding="utf-8"))
        for case in vectors:
            with self.subTest(case=case["name"]):
                self.assertEqual(normalize_vocalized(case["input"]), case["vocalized"])
                self.assertEqual(normalize_plain(case["input"]), case["plain"])
                self.assertEqual(normalize_search(case["input"]), case["search"])


class TestQaGate(unittest.TestCase):
    def test_license_allowlist_blocks_nc_and_gpl(self) -> None:
        self.assertTrue(check_license_for_core("CC-BY-4.0")[0])
        self.assertTrue(check_license_for_core("MPL-1.1")[0])
        self.assertFalse(check_license_for_core("CC-BY-NC-SA-4.0")[0])
        self.assertFalse(check_license_for_core("GPL-3.0")[0])
        self.assertFalse(check_license_for_core("UNKNOWN")[0])

    def test_rejects_conflicting_harakat_and_bad_root(self) -> None:
        ok, issue = validate_lexicon_record(
            "test_src",
            {"lemma_vocalized": "كَِتب", "pos": "noun", "root_spaced": "ك ت ب"},
        )
        self.assertFalse(ok)
        assert issue is not None
        self.assertEqual(issue.reason_code, "CONFLICTING_HARAKAT")

        ok2, issue2 = validate_lexicon_record(
            "test_src",
            {"lemma_vocalized": "مدرسة", "pos": "noun", "root_spaced": "د ر"},
        )
        self.assertFalse(ok2)
        assert issue2 is not None
        self.assertEqual(issue2.reason_code, "BAD_ROOT_LEN")

    def test_build_quarantine_conflicts_and_fts5_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "test.db"
            rep_path = tmp_path / "report.json"
            report = build_database(out_path=db_path, report_path=rep_path)
            self.assertGreaterEqual(report["rules_loaded"], 25)

            # Test CSV ingestion using clearly synthetic test fixtures (never bundled!).
            csv_a = tmp_path / "src_a.csv"
            csv_a.write_text(
                "lemma_vocalized,root_spaced,pattern_wazn,pos,gloss_ar\n"
                "مَدْرَسَةٌ,د ر س,مَفْعَلَة,noun,مكان يتعلم فيه الطلاب\n"
                "إِسْلَام,س ل م,إِفْعَال,noun,دين الإسلام\n"
                "BAD_LATIN,ك ت ب,فَعَلَ,noun,غير صالح\n"
                "كَِتب,ك ت ب,فَعَلَ,noun,حركات متضاربة\n",
                encoding="utf-8",
            )
            csv_b = tmp_path / "src_b.csv"
            csv_b.write_text(
                "lemma_vocalized,root_spaced,pattern_wazn,pos,gloss_ar\n"
                "مَدْرَسَةٌ,ر د س,مَفْعَلَة,noun,جذر مختلف للاختبار\n",
                encoding="utf-8",
            )

            conn = sqlite3.connect(str(db_path))
            try:
                stats_a = ingest_lexicon_csv(
                    conn, csv_a, "synth_a", "أ", "A", "Test", "1.0", "https://example.invalid", "CC-BY-4.0", "primary_academic"
                )
                stats_b = ingest_lexicon_csv(
                    conn, csv_b, "synth_b", "ب", "B", "Test", "1.0", "https://example.invalid", "CC-BY-4.0", "community_wiki"
                )
                conn.commit()

                self.assertEqual(stats_a["accepted"], 2)
                self.assertEqual(stats_a["quarantined"], 2)
                self.assertEqual(stats_b["conflicts"], 1)

                # Verify pre-normalized FTS5 finds vocalized/hamza variants!
                q_madrasa = normalize_search("مدرسة")
                rows = conn.execute(
                    """
                    SELECT l.lemma_vocalized FROM lexicon_fts f
                    JOIN lexicon_entries l ON l.entry_id = f.rowid
                    WHERE lexicon_fts MATCH ?
                    """,
                    (q_madrasa,),
                ).fetchall()
                self.assertGreaterEqual(len(rows), 1)
                self.assertEqual(rows[0][0], "مَدْرَسَةٌ")

                q_islam = normalize_search("اسلام")
                rows2 = conn.execute(
                    """
                    SELECT l.lemma_vocalized FROM lexicon_fts f
                    JOIN lexicon_entries l ON l.entry_id = f.rowid
                    WHERE lexicon_fts MATCH ?
                    """,
                    (q_islam,),
                ).fetchall()
                self.assertEqual(len(rows2), 1)
                self.assertEqual(rows2[0][0], "إِسْلَام")
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
