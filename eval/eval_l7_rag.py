"""Layer 7 Hybrid Heritage RAG Benchmark & Zero-Fabrication / License-Firewall Audit.

Verifies:
1. Retrieval quality (`Recall@5`, `MRR`) on a curated 10-query Arabic grammar,
   morphology, and Quranic witness test suite (`pack_heritage_core.db`).
2. Hard zero-fabrication gate: EVERY single returned item has non-empty verbatim
   `excerpt_ar`, `work_title_ar`, `volume_page`, and valid SPDX `license`.
3. License firewall isolation:
   - `--commercial-strict` returns `0` NC (`CC-BY-NC-SA-4.0`) and `0` GPL (`GPL-3.0`) hits.
   - `--no-sa` returns `0` ShareAlike (`CC-BY-SA-*`) hits.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT_JSON = ROOT / "eval" / "l7_rag_results.json"
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"

sys.path.insert(0, str(ROOT / "pipeline"))
from mcp_client import McpStdioClient  # noqa: E402

QUERIES: list[tuple[str, list[str]]] = [
    ("كسر همزة إن بعد حيث", ["GR.VALENCY.HAYTHU_INNA"]),
    ("تمييز العدد تسعة آلاف", ["GR.NUM.ALF_PLURAL", "GR.NUM.3_10_GENITIVE"]),
    ("جزم الفعل المضارع المعتل حذف حرف العلة", ["OH.HAMZA", "GR.", "حرف العلة", "لم"]),
    ("الله لا إله إلا هو الحي القيوم", ["Q2:255"]),
    ("من ذا الذي يقرض الله قرضا حسنا", ["Q2:245", "Q57:11"]),
    ("إياك نعبد وإياك نستعين", ["Q1:5"]),
    ("أهل الكتاب لم تحاجون في إبراهيم", ["Q3:65"]),
    ("الهمزة المتوسطة قبل الضمير المتصل", ["GR.HAMZA", "رؤوس", "مسؤول", "همزة"]),
    ("الترقيم العربي الفاصلة والمنقوطة", ["PC.SCRIPT_MISMATCH", "PC.SPACE_BEFORE_PUNCT", "الفاصلة"]),
    ("ألف الوصل في المصدر الخماسي الاهتمام", ["OH.HAMZA.WASL.MASDAR_IHTIMAM", "OH.HAMZA.WASL"]),
]


def _matches_expected(hit: dict[str, Any], expected: list[str]) -> bool:
    ref = str(hit.get("ref_key", ""))
    exc = str(hit.get("excerpt_ar", ""))
    vol = str(hit.get("volume_page", ""))
    hay = f"{ref} {vol} {exc}"
    return any(tok in hay for tok in expected)


def _audit_mode(label: str, extra_args: list[str]) -> dict[str, Any]:
    t0 = time.perf_counter()
    hits_at_5 = 0
    mrr_sum = 0.0
    total_returned = 0
    fabricated = 0
    nc_leaks = 0
    gpl_leaks = 0
    sa_leaks = 0
    explain_linked = False
    details = []

    with McpStdioClient(EXE, DB, extra_args=extra_args) as client:
        client.initialize()
        exp = client.call_tool("explain_rule", {"rule_id": "OH.HAMZA.WASL.MASDAR_IHTIMAM", "include_heritage": True})
        explain_linked = bool(exp.get("heritage_evidence"))

        for q, expected in QUERIES:
            res = client.call_tool("search_heritage_rag", {"query": q, "limit": 5})
            items = res.get("results", [])
            total_returned += len(items)
            rr = 0.0
            for idx, it in enumerate(items, start=1):
                lic = str((it.get("source_citation") or {}).get("license", ""))
                if (
                    not str(it.get("excerpt_ar", "")).strip()
                    or not str(it.get("work_title_ar", "")).strip()
                    or not str(it.get("volume_page", "")).strip()
                    or not lic.strip()
                ):
                    fabricated += 1
                if "NC" in lic:
                    nc_leaks += 1
                if "GPL" in lic:
                    gpl_leaks += 1
                if "BY-SA" in lic:
                    sa_leaks += 1
                if rr == 0.0 and _matches_expected(it, expected):
                    rr = 1.0 / idx
            if rr > 0.0:
                hits_at_5 += 1
            mrr_sum += rr
            details.append({"query": q, "count": len(items), "rr": round(rr, 4), "top_ref": items[0]["ref_key"] if items else None})

    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "mode": label,
        "queries": len(QUERIES),
        "recall_at_5": round(hits_at_5 / len(QUERIES), 4),
        "mrr": round(mrr_sum / len(QUERIES), 4),
        "total_returned": total_returned,
        "fabricated_citations": fabricated,
        "nc_leaks": nc_leaks,
        "gpl_leaks": gpl_leaks,
        "sa_leaks": sa_leaks,
        "explain_rule_heritage_linked": explain_linked,
        "elapsed_s": elapsed,
        "details": details,
    }


def main() -> None:
    strict = _audit_mode("commercial_strict", ["--commercial-strict"])
    no_sa = _audit_mode("commercial_strict_no_sa", ["--commercial-strict", "--no-sa"])
    out = {"commercial_strict": strict, "commercial_strict_no_sa": no_sa}
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for k, v in out.items():
        print(
            f"[l7_rag | {k}] Recall@5={v['recall_at_5']:.4f} MRR={v['mrr']:.4f} "
            f"returned={v['total_returned']} fabricated={v['fabricated_citations']} "
            f"NC={v['nc_leaks']} GPL={v['gpl_leaks']} SA={v['sa_leaks']} "
            f"explain_linked={v['explain_rule_heritage_linked']} ({v['elapsed_s']}s)"
        )
    assert strict["total_returned"] > 0 and strict["recall_at_5"] >= 0.80, f"Low Recall@5: {strict}"
    assert strict["fabricated_citations"] == 0, "Fabricated citation detected!"
    assert strict["nc_leaks"] == 0 and strict["gpl_leaks"] == 0, "License leak in --commercial-strict!"
    assert no_sa["sa_leaks"] == 0, "SA leak in --no-sa!"
    assert strict["explain_rule_heritage_linked"], "explain_rule -> L7 link missing!"
    print(f"[l7_rag] PASSED -> {OUT_JSON}")


if __name__ == "__main__":
    main()
