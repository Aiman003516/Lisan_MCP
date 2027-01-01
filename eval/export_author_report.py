"""Generate an author-friendly Arabic RTL HTML + Markdown final proofread report.

Designed specifically for authors who do NOT want technical NLP jargon:
every item shows:
- Paragraph number & short context with the flagged phrase highlighted
- Exact suggested correction
- Plain one-sentence everyday Arabic explanation
Grouped clearly into:
1. أخطاء إملائية وترقيمية مؤكدة (صحّحها بثقة)
2. أخطاء نحوية واضحة (صحّحها بثقة)
3. كلمات تحتاج مراجعة سريعة (قد تكون خطأً مطبعياً أو اسماً خاصاً)
4. توحيد الكتابة عبر الرواية كاملةً (اتساق الأسماء والهمزات)

Read-only: NEVER modifies the original .docx manuscript.
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

from eval_runner import McpStdioClient  # noqa: E402
from proofread_docx import extract_docx_paragraphs  # noqa: E402


def _highlight(ctx: str, needle: str) -> str:
    esc_ctx = html.escape(ctx)
    esc_n = html.escape(needle)
    if esc_n and esc_n in esc_ctx:
        return esc_ctx.replace(esc_n, f"<mark>{esc_n}</mark>", 1)
    return esc_ctx


def export_reports(
    docx_path: Path,
    exe_path: Path,
    db_path: Path,
    out_html: Path,
    out_md: Path,
    glossary_path: Path | None = None,
) -> dict[str, Any]:
    paragraphs = extract_docx_paragraphs(docx_path)
    full_text = "\n".join(paragraphs)
    total_words = sum(len(p.split()) for p in paragraphs)

    extra = ["--no-nc"]
    if glossary_path and glossary_path.exists():
        extra.extend(["--glossary", str(glossary_path)])

    client = McpStdioClient(exe_path, db_path, extra_args=extra)
    sec_ortho: list[dict[str, Any]] = []
    sec_grammar: list[dict[str, Any]] = []
    sec_oov: list[dict[str, Any]] = []
    sec_style: list[dict[str, Any]] = []
    protected_count = 0
    protected_kinds: dict[str, int] = defaultdict(int)

    try:
        client.initialize()
        for idx, para in enumerate(paragraphs, start=1):
            sp = client.call_tool(
                "check_spelling",
                {"text": para, "protect_quotes": True, "protect_quran_and_poetry": True, "include_oov": True, "include_grammar": False},
            )
            st = client.call_tool(
                "check_style",
                {"text": para, "protect_quotes": True, "protect_quran_and_poetry": True, "include_oov": False, "include_grammar": True},
            )
            for ps in sp.get("text_stats", {}).get("protected_spans", []):
                protected_count += 1
                protected_kinds[ps.get("kind", "other")] += 1

            for fd in sp.get("findings", []) + st.get("findings", []):
                rid = fd["rule_id"]
                if rid.startswith("CONS."):
                    continue
                item = {
                    "para": idx,
                    "original": fd["original"],
                    "suggestion": fd.get("suggestion") or "",
                    "title": fd["rule_title_ar"],
                    "reason": fd["rule_explanation_ar"],
                    "context": para[:220] + ("…" if len(para) > 220 else ""),
                    "rule_id": rid,
                }
                if rid == "OOV.UNKNOWN_WORD":
                    sec_oov.append(item)
                elif rid.startswith("GR.") and fd["level"] == "L2":
                    sec_grammar.append(item)
                elif fd["level"] == "L1":
                    sec_ortho.append(item)
                else:
                    sec_style.append(item)

        glob = client.call_tool(
            "check_style",
            {"text": full_text, "protect_quotes": True, "protect_quran_and_poetry": True, "include_oov": False, "include_grammar": False},
        )
        sec_cons = [
            {
                "original": fd["original"],
                "suggestion": fd.get("suggestion") or "",
                "title": fd["rule_title_ar"],
                "reason": fd["rule_explanation_ar"],
            }
            for fd in glob.get("findings", [])
            if fd["rule_id"].startswith("CONS.")
        ]
    finally:
        client.close()

    # Build clean RTL HTML report
    def html_table(items: list[dict[str, Any]], show_para: bool = True) -> str:
        if not items:
            return '<p class="empty">لا توجد ملاحظات في هذا القسم — ممتاز!</p>'
        rows = []
        for it in items:
            pcol = f'<td class="num">{it["para"]}</td>' if show_para else ""
            ctx_col = f'<td class="ctx">{_highlight(it["context"], it["original"])}</td>' if show_para else ""
            sug = html.escape(it["suggestion"]) if it["suggestion"] else "— راجع يدوياً"
            rows.append(
                f'<tr>{pcol}'
                f'<td class="bad">{html.escape(it["original"])}</td>'
                f'<td class="good">{sug}</td>'
                f'<td class="why"><strong>{html.escape(it["title"])}</strong><br><small>{html.escape(it["reason"])}</small></td>'
                f'{ctx_col}</tr>'
            )
        ph = "<th>الفقرة</th>" if show_para else ""
        ch = "<th>الجملة</th>" if show_para else ""
        return f'<table><thead><tr>{ph}<th>الخطأ / الكلمة</th><th>المقترح</th><th>السبب المبسط</th>{ch}</tr></thead><tbody>{"".join(rows)}</tbody></table>'

    html_doc = f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<title>تقرير تدقيق الرواية — {html.escape(docx_path.name)}</title>
<style>
  body {{ font-family: "Segoe UI", Tahoma, Arial, sans-serif; background:#f7f8fa; color:#1f2937; margin:0; padding:24px; line-height:1.65; }}
  .wrap {{ max-width: 1180px; margin: 0 auto; }}
  header {{ background:#1e3a5f; color:#fff; padding:24px 28px; border-radius:14px; margin-bottom:20px; }}
  header h1 {{ margin:0 0 8px 0; font-size:24px; }}
  header p {{ margin:0; opacity:.9; font-size:14px; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:12px; margin-bottom:20px; }}
  .card {{ background:#fff; border-radius:12px; padding:16px; border:1px solid #e5e7eb; text-align:center; }}
  .card .n {{ font-size:28px; font-weight:700; color:#1e3a5f; }}
  .card .l {{ font-size:13px; color:#6b7280; }}
  section {{ background:#fff; border-radius:14px; padding:20px 24px; border:1px solid #e5e7eb; margin-bottom:18px; overflow-x:auto; }}
  h2 {{ margin:0 0 6px 0; font-size:19px; color:#111827; }}
  .sub {{ margin:0 0 14px 0; color:#6b7280; font-size:13px; }}
  table {{ width:100%; border-collapse:collapse; font-size:14px; }}
  th, td {{ border-bottom:1px solid #edf2f7; padding:10px 8px; text-align:right; vertical-align:top; }}
  th {{ background:#f1f5f9; font-weight:600; white-space:nowrap; }}
  td.num {{ font-weight:600; color:#475569; white-space:nowrap; width:64px; }}
  td.bad {{ color:#b91c1c; font-weight:700; white-space:nowrap; }}
  td.good {{ color:#15803d; font-weight:700; white-space:nowrap; }}
  td.why small {{ color:#4b5563; display:block; margin-top:2px; }}
  td.ctx {{ color:#374151; min-width:260px; }}
  mark {{ background:#fef08a; padding:0 3px; border-radius:3px; }}
  .empty {{ color:#15803d; font-weight:600; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <h1>تقرير تدقيق الرواية — {html.escape(docx_path.name)}</h1>
    <p>فحص قراءة فقط (لم يتغير أي حرف في ملفك الأصلي). عدد الفقرات: {len(paragraphs):,} | عدد الكلمات: {total_words:,} | المقاطع المحمية تلقائياً (اقتباسات/آيات): {protected_count}</p>
  </header>
  <div class="cards">
    <div class="card"><div class="n">{len(sec_ortho)}</div><div class="l">أخطاء إملائية وترقيمية مؤكدة</div></div>
    <div class="card"><div class="n">{len(sec_grammar)}</div><div class="l">أخطاء نحوية واضحة</div></div>
    <div class="card"><div class="n">{len(sec_oov)}</div><div class="l">كلمات تحتاج مراجعة</div></div>
    <div class="card"><div class="n">{len(sec_style)}</div><div class="l">تنبيهات أسلوبية</div></div>
    <div class="card"><div class="n">{len(sec_cons)}</div><div class="l">مواضع توحيد واتساق</div></div>
  </div>

  <section>
    <h2>1. أخطاء إملائية وترقيمية مؤكدة — صحّحها بثقة</h2>
    <p class="sub">أخطاء متفق عليها لا خلاف فيها (مثل واو العطف المنفصلة، الهمزات الثابتة، والألف الزائدة في «ذالك»).</p>
    {html_table(sec_ortho)}
  </section>

  <section>
    <h2>2. أخطاء نحوية واضحة — صحّحها بثقة</h2>
    <p class="sub">أخطاء في القواعد النحوية الظاهرة مثل جزم الفعل المعتل بعد «لم» وتمييز العدد «ألف/آلاف».</p>
    {html_table(sec_grammar)}
  </section>

  <section>
    <h2>3. كلمات تحتاج مراجعة سريعة</h2>
    <p class="sub">كلمات لم توجد في المعاجم العربية بعد تجريد السوابق واللواحق؛ أغلبها أخطاء مطبعية أو همزات ناقصة.</p>
    {html_table(sec_oov)}
  </section>

  <section>
    <h2>4. تنبيهات أسلوبية وتكرار</h2>
    <p class="sub">يُترك القرار فيها للكاتب حسب السياق والأسلوب الأدبي.</p>
    {html_table(sec_style)}
  </section>

  <section>
    <h2>5. توحيد الكتابة عبر الرواية كاملةً (الاتساق)</h2>
    <p class="sub">كلمات ظهرت بأكثر من رسم داخل الرواية (مع عدد مرات كل رسم)؛ يُنصح بتوحيدها لنسق واحد.</p>
    {html_table(sec_cons, show_para=False)}
  </section>
</div>
</body>
</html>
"""
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(html_doc, encoding="utf-8")

    # Also write clean Markdown version
    md = [
        f"# تقرير تدقيق الرواية النهائي — `{docx_path.name}`",
        "",
        f"> **ملاحظة:** فحص قراءة فقط — لم يُعدَّل أي حرف في الملف الأصلي.",
        f"> - الفقرات: **{len(paragraphs):,}** | الكلمات: **{total_words:,}** | المقاطع المحمية: **{protected_count}** (`{dict(protected_kinds)}`)",
        f"> - أخطاء إملائية مؤكدة: **{len(sec_ortho)}** | نحوية واضحة: **{len(sec_grammar)}** | كلمات للمراجعة: **{len(sec_oov)}** | أسلوبية: **{len(sec_style)}** | اتساق: **{len(sec_cons)}**",
        "",
    ]

    def add_md_sec(title: str, items: list[dict[str, Any]], show_para: bool = True) -> None:
        md.append(f"## {title} ({len(items)})")
        md.append("")
        if not items:
            md.append("لا توجد ملاحظات في هذا القسم.")
            md.append("")
            return
        if show_para:
            md.append("| الفقرة | الأصل | المقترح | السبب المبسط | السياق |")
            md.append("| :---: | :--- | :--- | :--- | :--- |")
            for it in items:
                ctx = it["context"].replace("|", "\\|").replace("\n", " ")
                md.append(f"| {it['para']} | `{it['original']}` | `{it['suggestion'] or 'راجع يدوياً'}` | **{it['title']}:** {it['reason']} | {ctx} |")
        else:
            md.append("| الأشكال داخل الرواية | المقترح الموحَّد | السبب |")
            md.append("| :--- | :--- | :--- |")
            for it in items:
                md.append(f"| `{it['original']}` | `{it['suggestion']}` | {it['title']} |")
        md.append("")

    add_md_sec("1. أخطاء إملائية وترقيمية مؤكدة", sec_ortho)
    add_md_sec("2. أخطاء نحوية واضحة", sec_grammar)
    add_md_sec("3. كلمات تحتاج مراجعة سريعة", sec_oov)
    add_md_sec("4. تنبيهات أسلوبية وتكرار", sec_style)
    add_md_sec("5. توحيد الكتابة عبر الرواية كاملةً", sec_cons, show_para=False)
    out_md.write_text("\n".join(md), encoding="utf-8")

    return {
        "paragraphs": len(paragraphs),
        "total_words": total_words,
        "protected_count": protected_count,
        "ortho": len(sec_ortho),
        "grammar": len(sec_grammar),
        "oov": len(sec_oov),
        "style": len(sec_style),
        "consistency": len(sec_cons),
        "html": str(out_html),
        "md": str(out_md),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export clean RTL HTML + MD author proofread report")
    parser.add_argument("--docx", type=Path, required=True)
    parser.add_argument("--exe", type=Path, default=ROOT / "target" / "release" / "lisan-mcp.exe")
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "lisan_core.db")
    parser.add_argument("--out-html", type=Path, default=ROOT / "eval" / "novel_report_final.html")
    parser.add_argument("--out-md", type=Path, default=ROOT / "eval" / "novel_report_final.md")
    parser.add_argument("--glossary", type=Path, default=None)
    args = parser.parse_args()
    print(json.dumps(export_reports(args.docx, args.exe, args.db, args.out_html, args.out_md, args.glossary), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
