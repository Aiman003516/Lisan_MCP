"""Read-only Arabic novel proofreader using the live Lisan_MCP stdio server.

Extracts paragraphs from a .docx manuscript using pure Python stdlib
(zipfile + ElementTree — zero external dependencies), runs Lisan_MCP
chapter/paragraph checks AND whole-document consistency checks, and writes
a structured Markdown report WITHOUT altering the original .docx file.
"""

from __future__ import annotations

import argparse
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

# Allow importing McpStdioClient from eval/eval_runner.py
sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_runner import McpStdioClient  # noqa: E402

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def extract_docx_paragraphs(docx_path: Path) -> list[str]:
    paragraphs: list[str] = []
    with zipfile.ZipFile(docx_path, "r") as zf:
        with zf.open("word/document.xml") as f:
            tree = ET.parse(f)
    root = tree.getroot()
    for p in root.iter(f"{W_NS}p"):
        parts: list[str] = []
        for elem in p.iter():
            if elem.tag == f"{W_NS}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{W_NS}tab":
                parts.append("\t")
            elif elem.tag == f"{W_NS}br":
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)
    return paragraphs


def proofread_novel(
    docx_path: Path,
    exe_path: Path,
    db_path: Path,
    out_report: Path,
    protect_quotes: bool = True,
    glossary_file: Path | None = None,
    include_oov: bool = True,
) -> dict[str, Any]:
    paragraphs = extract_docx_paragraphs(docx_path)
    full_text = "\n".join(paragraphs)
    total_words = sum(len(p.split()) for p in paragraphs)

    extra_args = ["--glossary", str(glossary_file)] if glossary_file and glossary_file.exists() else []
    client = McpStdioClient(exe_path, db_path, extra_args=extra_args)
    by_rule: Counter[str] = Counter()
    by_level: Counter[str] = Counter()
    protected_by_kind: Counter[str] = Counter()
    findings_log: list[dict[str, Any]] = []
    rule_meta: dict[str, dict[str, str]] = {}
    protected_total = 0

    try:
        client.initialize()
        for idx, para in enumerate(paragraphs, start=1):
            sp = client.call_tool(
                "check_spelling",
                {
                    "text": para,
                    "protect_quotes": protect_quotes,
                    "protect_quran_and_poetry": True,
                    "include_oov": include_oov,
                    "include_style_advisories": True,
                },
            )
            st = client.call_tool(
                "check_style",
                {
                    "text": para,
                    "protect_quotes": protect_quotes,
                    "protect_quran_and_poetry": True,
                    "include_oov": False,
                    "include_style_advisories": True,
                },
            )
            for ps in sp.get("text_stats", {}).get("protected_spans", []):
                protected_total += 1
                protected_by_kind[ps.get("kind", "unknown")] += 1
            for fd in sp.get("findings", []) + st.get("findings", []):
                # Whole-book consistency is aggregated globally below.
                if fd["rule_id"].startswith("CONS."):
                    continue
                by_rule[fd["rule_id"]] += 1
                by_level[fd["level"]] += 1
                rule_meta.setdefault(
                    fd["rule_id"],
                    {
                        "title": fd["rule_title_ar"],
                        "explanation": fd["rule_explanation_ar"],
                        "severity": fd["severity"],
                        "level": fd["level"],
                    },
                )
                findings_log.append(
                    {
                        "para": idx,
                        "rule_id": fd["rule_id"],
                        "level": fd["level"],
                        "severity": fd["severity"],
                        "original": fd["original"],
                        "suggestion": fd.get("suggestion"),
                        "context": para[:140] + ("…" if len(para) > 140 else ""),
                    }
                )

        # Whole-novel consistency pass (hamza doublets, quote style, name hamza drift)
        global_style = client.call_tool(
            "check_style",
            {
                "text": full_text,
                "protect_quotes": protect_quotes,
                "protect_quran_and_poetry": True,
                "include_oov": False,
                "include_style_advisories": True,
            },
        )
        consistency_findings = [
            fd for fd in global_style.get("findings", []) if fd["rule_id"].startswith("CONS.")
        ]
    finally:
        client.close()

    # Build Markdown report for the author.
    lines: list[str] = []
    lines.append(f"# تقرير تدقيق الرواية — `{docx_path.name}`")
    lines.append("")
    lines.append("> **ملاحظة:** تم الفحص بوضع **القراءة فقط** ولم يُعدَّل حرف واحد في ملف الرواية الأصلي.")
    lines.append("> هذا التقرير ناتج عن **الطبقة 0 + نواة الطبقة 1** من `Lisan_MCP` (إملاء قطعي، ترقيم، أخطاء شائعة، واتساق عبر كامل الرواية).")
    lines.append("")
    lines.append("## ملخص سريع")
    lines.append(f"- **عدد الفقرات غير الفارغة:** {len(paragraphs):,}")
    lines.append(f"- **عدد الكلمات التقريبي:** {total_words:,}")
    lines.append(f"- **المقاطع المحمية (اقتباسات / حوار / قرآن / شعر):** {protected_total:,} ({dict(protected_by_kind)})")
    lines.append(f"- **إجمالي الملاحظات (داخل الفقرات):** {len(findings_log):,}")
    lines.append(f"  - `L1` (أخطاء إملائية/ترقيمية مؤكدة): **{by_level.get('L1', 0):,}**")
    lines.append(f"  - `L2` (كلمات خارج المعجم المحلي `OOV`): **{by_level.get('L2', 0):,}**")
    lines.append(f"  - `L3` (مراجعات أسلوبية/تكرار): **{by_level.get('L3', 0):,}**")
    lines.append(f"- **ملاحظات اتساق الرواية كاملة (`CONS.*`):** {len(consistency_findings):,}")
    lines.append("")

    if consistency_findings:
        lines.append("## 1. اتساق الرواية كاملةً")
        lines.append("")
        lines.append("| القاعدة | الأشكال المتأرجحة (مع العدد) | المقترح للتوحيد | التفسير |")
        lines.append("| :--- | :--- | :--- | :--- |")
        for fd in consistency_findings:
            lines.append(
                f"| `{fd['rule_id']}` | `{fd['original']}` | `{fd.get('suggestion') or '-'}` | {fd['rule_title_ar']} |"
            )
        lines.append("")

    lines.append("## 2. توزيع الملاحظات حسب القاعدة")
    lines.append("")
    lines.append("| القاعدة | المستوى | النوع | العدد | العنوان والشرح |")
    lines.append("| :--- | :---: | :---: | :---: | :--- |")
    for rid, cnt in by_rule.most_common():
        meta = rule_meta[rid]
        lines.append(
            f"| `{rid}` | `{meta['level']}` | `{meta['severity']}` | **{cnt}** | **{meta['title']}:** {meta['explanation']} |"
        )
    lines.append("")

    # Grouped sample/detail table (up to 40 examples per rule so report stays readable)
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in findings_log:
        grouped[item["rule_id"]].append(item)

    lines.append("## 3. تفاصيل المواضع (مرقّمة حسب الفقرة)")
    lines.append("")
    for rid, cnt in by_rule.most_common():
        meta = rule_meta[rid]
        lines.append(f"### `{rid}` — {meta['title']} ({cnt} موضعاً)")
        lines.append("")
        lines.append("| الفقرة | الأصل | المقترح | سياق مختصر |")
        lines.append("| :---: | :--- | :--- | :--- |")
        items = grouped[rid]
        for item in items[:40]:
            ctx = item["context"].replace("|", "\\|").replace("\n", " ")
            orig = str(item["original"]).replace("|", "\\|")
            sug = str(item["suggestion"] or "-").replace("|", "\\|")
            lines.append(f"| {item['para']} | `{orig}` | `{sug}` | {ctx} |")
        if len(items) > 40:
            lines.append(f"\n*... وعُرضت أول 40 حالة من أصل {len(items)} حالة.*")
        lines.append("")

    out_report.parent.mkdir(parents=True, exist_ok=True)
    out_report.write_text("\n".join(lines), encoding="utf-8")

    return {
        "paragraphs": len(paragraphs),
        "total_words": total_words,
        "protected_spans": protected_total,
        "protected_by_kind": dict(protected_by_kind),
        "findings_total": len(findings_log),
        "by_level": dict(by_level),
        "consistency_count": len(consistency_findings),
        "top_rules": by_rule.most_common(12),
        "report_path": str(out_report),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Proofread an Arabic .docx novel via Lisan_MCP")
    parser.add_argument("--docx", type=Path, required=True)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--glossary", type=Path, default=None, help="Optional book_glossary.toml path")
    parser.add_argument("--no-oov", action="store_true", help="Disable Layer 2 OOV spellchecking")
    parser.add_argument("--check-quotes", action="store_true", help="Also check text inside quotes/dialogue")
    args = parser.parse_args()
    summary = proofread_novel(
        docx_path=args.docx,
        exe_path=args.exe,
        db_path=args.db,
        out_report=args.out,
        protect_quotes=not args.check_quotes,
        glossary_file=args.glossary,
        include_oov=not args.no_oov,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
