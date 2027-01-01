"""Strict Quranic Imla'i Arabic Grammar False-Positive Probe (MAQAM CC-BY-4.0).

Loads all 5,866 vocalized Imla'i verses from `Q_All_imlaay.csv` and runs `Lisan_MCP`
with `protect_quran_and_poetry=False` (STRICTLY inside this test probe) so we can
audit whether ANY `L4` grammar rule (`GR.*`) triggers a false alarm against
authentic classical Arabic syntax.

Note: Production document proofreading always shields Quranic text 100% via
ornate brackets `﴿...﴾` and `121,239` `MAQAM` n-gram hashes.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MAQAM_IMLAAY = ROOT / "data" / "packs" / "wave1_raw" / "maqam_full" / "data" / "Q_All_imlaay.csv"
OUT_JSON = ROOT / "eval" / "quran_nahw_probe_results.json"
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"

sys.path.insert(0, str(ROOT / "pipeline"))
from mcp_client import McpStdioClient  # noqa: E402


def load_verses(csv_path: Path) -> list[tuple[int, int, str]]:
    """Return list of `(surah_index, verse_index, vocalized_text)`."""
    by_sv: dict[tuple[int, int], list[str]] = defaultdict(list)
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            s = int(row["surah_index"])
            v = int(row["verse_index"])
            w = (row.get("word") or "").strip()
            if w:
                by_sv[(s, v)].append(w)
    return [(s, v, " ".join(words)) for (s, v), words in sorted(by_sv.items())]


def main() -> None:
    if not MAQAM_IMLAAY.exists():
        print(f"[quran_probe] SKIP: {MAQAM_IMLAAY} not found.")
        return

    verses = load_verses(MAQAM_IMLAAY)
    print(f"[quran_probe] Loaded {len(verses)} vocalized Imla'i verses from MAQAM (CC-BY-4.0).", flush=True)

    t0 = time.perf_counter()
    by_rule: Counter[str] = Counter()
    samples: dict[str, list[dict[str, Any]]] = defaultdict(list)
    total_words = 0

    with McpStdioClient(EXE, DB, extra_args=["--commercial-strict"]) as client:
        client.initialize()
        for s_idx, v_idx, text in verses:
            total_words += len(text.split())
            res = client.call_tool("check_style", {
                "text": text,
                "include_style_advisories": False,
                "protect_quotes": False,
                "protect_quran_and_poetry": False,
                "include_oov": False,
                "include_grammar": True,
            })
            for f in res.get("findings", []):
                rid = f.get("rule_id", "")
                if not rid.startswith("GR."):
                    continue
                by_rule[rid] += 1
                if len(samples[rid]) < 8:
                    samples[rid].append({
                        "surah": s_idx,
                        "ayah": v_idx,
                        "original": f.get("original"),
                        "suggestion": f.get("suggestion"),
                        "level": f.get("level"),
                        "origin": f.get("origin"),
                        "verse_excerpt": text[:160],
                    })

    elapsed = round(time.perf_counter() - t0, 2)
    total_gr = sum(by_rule.values())
    report = {
        "corpus": "MAQAM Q_All_imlaay.csv (CC-BY-4.0)",
        "verses": len(verses),
        "words": total_words,
        "elapsed_s": elapsed,
        "total_gr_hits": total_gr,
        "hits_per_1k_words": round(total_gr * 1000.0 / max(total_words, 1), 4),
        "by_rule": dict(by_rule.most_common()),
        "samples": dict(samples),
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[quran_probe] Done in {elapsed}s | words={total_words:,} | GR.* hits={total_gr} ({report['hits_per_1k_words']}/1k)", flush=True)
    for rid, cnt in by_rule.most_common():
        ex = samples[rid][0]
        print(f"  {rid}: {cnt} (e.g. Q{ex['surah']}:{ex['ayah']} {ex['original']} -> {ex['suggestion']})", flush=True)
    print(f"[quran_probe] Saved -> {OUT_JSON}")


if __name__ == "__main__":
    main()
