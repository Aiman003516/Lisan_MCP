"""Thin CLI wrapper delegating to `pipeline.docx_engine.export_track_changes`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.docx_engine import export_track_changes  # noqa: E402, F401


def main() -> None:
    parser = argparse.ArgumentParser(description="Export publisher-grade Word Track Changes + Comments")
    parser.add_argument("--src", type=Path, default=Path("book.docx"))
    parser.add_argument("--dst", type=Path, default=Path("book_tracked.docx"))
    parser.add_argument("--exe", type=Path, default=ROOT / "target" / "release" / "lisan-mcp.exe")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "lisan_core.db")
    parser.add_argument("--glossary", type=Path, default=ROOT / "book_glossary.toml")
    parser.add_argument("--summary", type=Path, default=ROOT / "eval" / "track_changes_summary.json")
    parser.add_argument("--min-auto-conf", type=float, default=0.95)
    parser.add_argument("--max-paras", type=int, default=0)
    parser.add_argument("--brain-b", type=str, default="mini", choices=["mini", "medium", "none"])
    args = parser.parse_args()
    print(
        json.dumps(
            export_track_changes(
                args.src,
                args.dst,
                args.exe,
                args.db,
                args.glossary,
                args.summary,
                args.min_auto_conf,
                args.max_paras,
                True,
                args.brain_b,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
