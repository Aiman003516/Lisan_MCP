"""Harsh Adversarial & Edge-Case Stress Suite for Lisan_MCP (zero panics, zero protected corruption).

Tests:
1. Heavy kashida / tatweel (`الــمــدرســه`, `إلــــى`, `مســـؤول`)
2. Stacked / reversed / conflicting partial diacritics
3. Hidden BiDi & zero-width marks (LRM, RLM, LRE, RLE, PDF, LRI, RLI, FSI, PDI, BOM, ZWSP, ZWJ)
4. Mixed Arabic/English with Markdown code fences, inline code, URLs, emails, and HTML tags
5. Unbracketed Quranic verses (Al-Fatiha / Al-Ikhlas / Ayat al-Kursi snippets)
6. Huge single paragraph (`60 KB+` Arabic prose) — ensures no regex backtracking hang or panic
7. Word Track Changes DOCX full roundtrip on a synthetic `.docx` (ZIP CRC + XML/RELS + comment IDs + parity)
8. Malformed / extreme inputs (empty string, whitespace-only, emoji/surrogate pairs, lone harakat)
"""

from __future__ import annotations

import json
import sys
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"
TMP_DIR = ROOT / "eval" / "datasets" / "stress_v03"
TMP_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(ROOT / "eval"))
from eval_runner import McpStdioClient  # noqa: E402
from export_track_changes_docx import export_track_changes  # noqa: E402


def make_synthetic_docx(path: Path, paragraphs: list[str]) -> None:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        '</Relationships>'
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/settings" Target="settings.xml"/>'
        '</Relationships>'
    )
    settings = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'
    )
    body_ps = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{p.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")}</w:t></w:r></w:p>'
        for p in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f'<w:body>{body_ps}<w:sectPr/></w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/settings.xml", settings)
        z.writestr("word/document.xml", document)


def main() -> None:
    c = McpStdioClient(EXE, DB, extra_args=["--no-nc"])
    c.initialize()
    checks: list[dict] = []

    def run_case(name: str, text: str, assert_fn) -> None:
        t0 = time.perf_counter()
        sp = c.call_tool("check_spelling", {"text": text, "include_oov": True, "include_grammar": True})
        st = c.call_tool("check_style", {"text": text, "include_oov": False, "include_grammar": True})
        ms = round((time.perf_counter() - t0) * 1000, 1)
        all_f = sp.get("findings", []) + st.get("findings", [])
        ok, detail = assert_fn(all_f, sp, st)
        checks.append({"case": name, "ok": ok, "ms": ms, "findings": len(all_f), "detail": detail})

    try:
        # 1) Heavy kashida / tatweel
        run_case(
            "kashida_tatweel",
            "ذهب إلى الــمــدرســه الــــجــــديــــدة، وبقي هناك حــــتــــى المساء.",
            lambda fs, *_: (
                any(f["original"] == "الــمــدرســه" for f in fs) or any("مدرس" in f["original"] for f in fs),
                [(f["rule_id"], f["original"], f.get("suggestion")) for f in fs],
            ),
        )

        # 2) Stacked / reversed / conflicting diacritics
        run_case(
            "stacked_corrupt_diacritics",
            "كِتَاُبٌ مَُْحَمَّدٌ عَِلىُّ ذَهَبَ إِلىَ الْمَدْرَسَةِ \u064e\u064f\u0650\u0651.",
            lambda fs, *_: (True, [(f["rule_id"], f["original"]) for f in fs[:8]]),
        )

        # 3) Hidden BiDi & zero-width marks
        bidi_txt = "\uFEFF\u202Bذهب\u200E \u200Fإلى\u200B المدرسة\u200D و\u2066\u2067البيت\u2069، ثم\u202C عاد إلى\u200E المانيا."
        run_case(
            "hidden_bidi_zero_width",
            bidi_txt,
            lambda fs, *_: (
                any("المانيا" in f["original"] or "المانيا" in (f.get("suggestion") or "") or "ألمانيا" in (f.get("suggestion") or "") for f in fs),
                [(f["rule_id"], repr(f["original"]), f.get("suggestion")) for f in fs],
            ),
        )

        # 4) Mixed AR/EN + Markdown code fence + inline code + URL + email
        mixed_txt = (
            "نستخدم مكتبة `المدرسه الى فى` داخل `src/main.rs`:\n"
            "```rust\n"
            "// الى المدرسه و البيت?\n"
            "let x = \"انشاء الله\";\n"
            "```\n"
            "للتواصل راسل `test@example.org` أو زر https://example.org/الى/المدرسه?foo=1&bar=2 ثم اذهب الى البيت."
        )
        run_case(
            "mixed_ar_en_protected_spans",
            mixed_txt,
            lambda fs, *_: (
                # ONLY the final `الى` outside protected spans should fire!
                all(f["span"]["start_char"] >= mixed_txt.rfind("الى") for f in fs if f["original"] in ("الى", "المدرسه", "فى", "انشاء الله")),
                [(f["rule_id"], f["original"], f["span"]["start_char"]) for f in fs],
            ),
        )

        # 5) Unbracketed Quranic verses (Al-Fatiha & Al-Ikhlas)
        quran_txt = (
            "بسم الله الرحمن الرحيم الحمد لله رب العالمين الرحمن الرحيم مالك يوم الدين "
            "إياك نعبد وإياك نستعين اهدنا الصراط المستقيم صراط الذين أنعمت عليهم غير المغضوب عليهم ولا الضالين. "
            "قل هو الله أحد الله الصمد لم يلد ولم يولد ولم يكن له كفوا أحد."
        )
        run_case(
            "unbracketed_quran",
            quran_txt,
            lambda fs, *_: (
                len([f for f in fs if f["level"] in ("L1", "L2")]) == 0,
                [(f["rule_id"], f["original"], f["level"]) for f in fs],
            ),
        )

        # 6) Huge 60KB+ single paragraph (regex DoS / panic check!)
        base_para = "يذهب الطالب إلى الجامعة كل صباح ليتعلم العلوم الحديثة واللغة العربية السليمة دون أخطاء. "
        huge_para = base_para * 450  # ~60+ KB UTF-8!
        assert len(huge_para.encode("utf-8")) > 60_000
        run_case(
            "huge_60kb_paragraph",
            huge_para,
            lambda fs, *_: (len(fs) == 0, f"utf8_bytes={len(huge_para.encode('utf-8'))}, fps={len(fs)}"),
        )

        # 7) Extreme inputs (empty, whitespace, lone harakat, emoji surrogates)
        for label, payload in [
            ("empty", ""),
            ("whitespace", "   \r\n\t  "),
            ("lone_harakat", "\u064e\u064f\u0650\u0651\u0652"),
            ("emoji_surrogates", "مرحبا 🎉🚀🔥 ذهب الى المدرسه 😊 و عاد."),
        ]:
            run_case(
                f"extreme_{label}",
                payload,
                lambda fs, *_, lb=label: (
                    (len(fs) >= 2) if lb == "emoji_surrogates" else (len(fs) == 0),
                    [(f["rule_id"], f["original"], f["span"]) for f in fs],
                ),
            )
    finally:
        c.close()

    # 8) Synthetic Track Changes DOCX roundtrip
    src_docx = TMP_DIR / "_adv_src.docx"
    dst_docx = TMP_DIR / "_adv_dst.docx"
    paras = [
        "ذهب أحمد الى المدرسة و الحديث مع صديقه.",
        "قال تعالى: ﴿إِنَّا أَعْطَيْنَاكَ الْكَوْثَرَ﴾.",
        "لم تنتهي المشكلة بعد؟. لدينا تسعة ألف فكرة جديدة.",
        "سافر ابراهيم إلى المانيا، وعمره خمسة عشر عامًا.",
        "التواصل عبر https://example.org/ar أو البريد `help@example.org`.",
    ]
    make_synthetic_docx(src_docx, paras)
    tc_summary = export_track_changes(
        src_docx, dst_docx, EXE, DB, None, None, 0.95, 0, True, "medium"
    )
    with zipfile.ZipFile(dst_docx, "r") as z:
        crc_ok = z.testzip() is None
        doc_xml = z.read("word/document.xml").decode("utf-8")
        has_rev = "<w:del " in doc_xml and "<w:ins " in doc_xml
        quran_untouched = "﴿إِنَّا أَعْطَيْنَاكَ الْكَوْثَرَ﴾" in doc_xml
        ET.fromstring(z.read("word/comments.xml"))
    src_docx.unlink(missing_ok=True)
    dst_docx.unlink(missing_ok=True)
    checks.append({
        "case": "track_changes_docx_roundtrip",
        "ok": crc_ok and has_rev and quran_untouched and "PASSED" in tc_summary["validation_gate"],
        "ms": 0,
        "findings": tc_summary["tracked_revisions"] + tc_summary["comment_only_reviews"],
        "detail": {
            "tracked": tc_summary["tracked_revisions"],
            "comments": tc_summary["comment_only_reviews"],
            "crc_ok": crc_ok,
            "has_rev": has_rev,
            "quran_untouched": quran_untouched,
            "gate": tc_summary["validation_gate"],
        },
    })

    passed = sum(1 for x in checks if x["ok"])
    out = {"passed": passed, "total": len(checks), "all_ok": passed == len(checks), "checks": checks}
    (ROOT / "eval" / "adversarial_results.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if passed != len(checks):
        sys.exit(1)


if __name__ == "__main__":
    main()
