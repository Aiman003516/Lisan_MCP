"""Layer 7 Prototype: Hybrid Structure-Aware Arabic RAG across ALL 4 local databases.

Combines:
- FTS5 BM25 ranking across `lisan_core.db`, `pack_classical.db` (Lane),
  `pack_arwiktionary.db` (Kaikki), and `pack_openiti_nc.db` (8 OpenITI lexicons,
  opt-out via `--no-nc`) — 874,766 entries & structured classical passages.
- Arabic root boosting using `lisan-mcp.exe` Layer 3 ALMOR `analyze_word` roots.
- Source trust-tier weighting (`primary_academic` > `community_wiki` >
  `translated_lexicon` > `ocr_digitized`) so authoritative lexicons rank clearly
  while preserving verbatim classical citations (book + section + page).

Zero hallucination: returns ONLY verbatim retrieved passages with exact citations.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

from eval_runner import McpStdioClient  # noqa: E402
from pipeline.normalize import is_arabic_letter, normalize_search  # noqa: E402

TRUST_WEIGHT: dict[str, float] = {
    "primary_academic": 1.35,
    "authored_rules": 1.25,
    "community_wiki": 1.15,
    "translated_lexicon": 1.05,
    "ocr_digitized": 1.0,
}

STOPWORDS = frozenset({"في", "من", "الى", "على", "عن", "ما", "مع", "هو", "هي", "ان", "او", "لا", "كل", "هذا", "هذه", "الفرق", "بين", "معنى", "كلمه", "كلمة"})


def _extract_query_roots(query: str, exe: Path, db: Path) -> list[str]:
    roots: list[str] = []
    words = [w for w in query.split() if any(is_arabic_letter(c) for c in w) and normalize_search(w) not in STOPWORDS]
    if not words or not exe.exists():
        return roots
    client = McpStdioClient(exe, db, extra_args=["--no-nc"])
    try:
        client.initialize()
        for w in words[:4]:
            res = client.call_tool("analyze_word", {"word": w})
            for a in res.get("morph_analyses", [])[:2]:
                rt = a.get("root_spaced")
                if rt and rt not in roots:
                    roots.append(rt)
    except Exception:
        pass
    finally:
        client.close()
    return roots


def _ro_uri(path: Path) -> str:
    return f"file:{str(path).replace(chr(92), '/').replace(' ', '%20')}?mode=ro"


def rag_search(
    query: str,
    top_k: int = 8,
    include_nc: bool = True,
    db_path: Path = ROOT / "data" / "lisan_core.db",
    exe_path: Path = ROOT / "target" / "release" / "lisan-mcp.exe",
) -> dict[str, Any]:
    t0 = time.perf_counter()
    terms = [normalize_search(w) for w in query.split() if any(is_arabic_letter(c) for c in w)]
    terms = [t for t in terms if t and t not in STOPWORDS]
    if not terms:
        terms = [normalize_search(query)]
    fts_expr = " AND ".join(f'"{t.replace(chr(34), "")}"' for t in terms[:5] if t)
    roots = _extract_query_roots(query, exe_path, db_path)

    packs: list[tuple[str, Path]] = [("core", db_path)]
    packs_dir = db_path.parent / "packs"
    for alias, fname in (
        ("classical", "pack_classical.db"),
        ("wiktionary", "pack_arwiktionary.db"),
        ("openiti_nc", "pack_openiti_nc.db"),
    ):
        if alias == "openiti_nc" and not include_nc:
            continue
        p = packs_dir / fname
        if p.exists():
            packs.append((alias, p))

    hits: list[dict[str, Any]] = []
    for alias, p in packs:
        conn = sqlite3.connect(_ro_uri(p), uri=True)
        try:
            # BM25 lower is better in SQLite FTS5 -> negate to make higher = better.
            sql = """
                SELECT l.lemma_vocalized, l.root_spaced, l.pos, l.gloss_ar, l.gloss_en,
                       l.citation_loc, s.source_id, s.title_ar, s.license_spdx,
                       s.trust_tier, -bm25(lexicon_fts) AS bm25_score
                FROM lexicon_fts f
                JOIN lexicon_entries l ON l.entry_id = f.rowid
                JOIN sources s ON s.source_id = l.source_id
                WHERE lexicon_fts MATCH ?
                ORDER BY bm25(lexicon_fts)
                LIMIT ?
            """
            rows = conn.execute(sql, (fts_expr, max(6, top_k * 2))).fetchall()
            for row in rows:
                lem, rt, pos, gar, gen, cit, sid, title_ar, lic, trust, bm = row
                w = TRUST_WEIGHT.get(trust, 1.0)
                root_boost = 1.4 if (rt and rt in roots) else 1.0
                score = max(0.01, float(bm)) * w * root_boost
                body = (gar or gen or "").strip()
                if len(body) > 420:
                    body = body[:419].rstrip() + "…"
                hits.append(
                    {
                        "score": round(score, 4),
                        "pack": alias,
                        "source_id": sid,
                        "source_title_ar": title_ar,
                        "license_spdx": lic,
                        "trust_tier": trust,
                        "lemma": lem,
                        "root_spaced": rt,
                        "pos": pos,
                        "citation": cit or title_ar,
                        "snippet": body,
                    }
                )
        finally:
            conn.close()

    # Diverse top-K: sort by score, keeping max 3 hits per single source_id so multiple lexicons appear.
    hits.sort(key=lambda h: h["score"], reverse=True)
    selected: list[dict[str, Any]] = []
    per_src: dict[str, int] = {}
    for h in hits:
        sid = h["source_id"]
        if per_src.get(sid, 0) >= 3:
            continue
        per_src[sid] = per_src.get(sid, 0) + 1
        selected.append(h)
        if len(selected) >= top_k:
            break

    return {
        "query": query,
        "fts_expr": fts_expr,
        "detected_roots": roots,
        "packs_searched": [a for a, _ in packs],
        "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        "results": selected,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Hybrid structure-aware Arabic RAG search (Layer 7)")
    parser.add_argument("--query", type=str, required=True)
    parser.add_argument("--top-k", type=int, default=8)
    parser.add_argument("--no-nc", action="store_true")
    args = parser.parse_args()
    print(json.dumps(rag_search(args.query, top_k=args.top_k, include_nc=not args.no_nc), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
