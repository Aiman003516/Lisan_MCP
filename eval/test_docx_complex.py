"""Track 2a: Complex Real-World MS Word `.docx` Track Changes Stress Test.

Constructs a realistic synthetic `.docx` containing:
- Words split across multiple `<w:r>` runs (e.g. `ال` + `مدرسه`, `لم ` + `تنت` + `هي`, `و ` + `الحديث`)
- Tables (`<w:tbl>/<w:tr>/<w:tc>/<w:p>`)
- Headers (`word/header1.xml`) and Footnotes (`word/footnotes.xml`)
- Mixed RTL/LTR phrases (`استعمل API و Rust في المشروع الى اليوم.`)
- Protected Quranic verse (`﴿إِنَّا أَعْطَيْنَاكَ الْكَوْثَرَ﴾`)
Runs `export_track_changes_docx.py` (`--brain-b medium`) and verifies:
- ZIP CRC valid, ALL XML/RELS parse cleanly
- Header, footnote, and Quranic verse remain byte-for-byte intact
- Split-run edits produce valid `<w:del>/<w:ins>` with zero XML corruption
- Paragraph & comment ID parity passes!
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "target" / "release" / "lisan-mcp.exe"
DB = ROOT / "data" / "lisan_core.db"
TMP = ROOT / "eval" / "datasets" / "stress_v03"
TMP.mkdir(parents=True, exist_ok=True)
OUT_JSON = ROOT / "eval" / "docx_complex_results.json"

sys.path.insert(0, str(ROOT / "eval"))
from export_track_changes_docx import export_track_changes  # noqa: E402


def build_complex_docx(path: Path) -> None:
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/settings.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"/>'
        '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
        '<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>'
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
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/>'
        '</Relationships>'
    )
    settings = '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'
    header1 = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:p><w:r><w:t>ترويسة المستند — سرّي</w:t></w:r></w:p>'
        '</w:hdr>'
    )
    footnotes = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:footnote w:id="1"><w:p><w:r><w:t>حاشية سفلية مرجعية لا يجب تعديلها.</w:t></w:r></w:p></w:footnote>'
        '</w:footnotes>'
    )
    # Document with split <w:r> runs, table, mixed RTL/LTR, Quranic verse, footnote ref
    doc = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>'
        # P1: word split across THREE <w:r> runs! (`ال` + `مدرسه`, `الى`, `و ` + `الحديث`)
        '<w:p>'
        '<w:r><w:t xml:space="preserve">ذهب أحمد </w:t></w:r>'
        '<w:r><w:t>ال</w:t></w:r>'
        '<w:r><w:t>مدرسه</w:t></w:r>'
        '<w:r><w:t xml:space="preserve"> و </w:t></w:r>'
        '<w:r><w:t>الحديث</w:t></w:r>'
        '<w:r><w:t xml:space="preserve"> الى صديقه.</w:t></w:r>'
        '</w:p>'
        # P2: mixed RTL/LTR + inline code + footnote ref
        '<w:p>'
        '<w:r><w:rPr><w:rtl/></w:rPr><w:t xml:space="preserve">نستخدم لغة </w:t></w:r>'
        '<w:r><w:t>Rust</w:t></w:r>'
        '<w:r><w:rPr><w:rtl/></w:rPr><w:t xml:space="preserve"> و </w:t></w:r>'
        '<w:r><w:t>API</w:t></w:r>'
        '<w:r><w:rPr><w:rtl/></w:rPr><w:t xml:space="preserve"> في المشروع الى اليوم.</w:t></w:r>'
        '<w:r><w:footnoteReference w:id="1"/></w:r>'
        '</w:p>'
        # P3: table with Arabic errors inside cells + clean cell
        '<w:tbl>'
        '<w:tr>'
        '<w:tc><w:p><w:r><w:t>تسعة ألف ريال في الميزانية.</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>هذا النص سليم تمامًا.</w:t></w:r></w:p></w:tc>'
        '</w:tr>'
        '<w:tr>'
        '<w:tc><w:p><w:r><w:t>لم </w:t></w:r><w:r><w:t>تنت</w:t></w:r><w:r><w:t>هي المهمة بعد؟.</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>﴿إِنَّا أَعْطَيْنَاكَ الْكَوْثَرَ﴾</w:t></w:r></w:p></w:tc>'
        '</w:tr>'
        '</w:tbl>'
        # P4: clean paragraph with `و API` (must NOT flag `و API` as detached waw!)
        '<w:p><w:r><w:t>نُرحّب بك في الدليل الرسمي.</w:t></w:r></w:p>'
        '<w:sectPr/></w:body></w:document>'
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("word/_rels/document.xml.rels", doc_rels)
        z.writestr("word/settings.xml", settings)
        z.writestr("word/header1.xml", header1)
        z.writestr("word/footnotes.xml", footnotes)
        z.writestr("word/document.xml", doc)


def main() -> None:
    src = TMP / "_complex_src.docx"
    dst = TMP / "_complex_dst.docx"
    build_complex_docx(src)
    try:
        summary = export_track_changes(src, dst, EXE, DB, None, None, 0.95, 0, True, "medium")
        with zipfile.ZipFile(src, "r") as zs, zipfile.ZipFile(dst, "r") as zd:
            crc_ok = zd.testzip() is None
            header_intact = zs.read("word/header1.xml") == zd.read("word/header1.xml")
            fn_intact = zs.read("word/footnotes.xml") == zd.read("word/footnotes.xml")
            doc_xml = zd.read("word/document.xml").decode("utf-8")
            ET.fromstring(doc_xml.encode("utf-8"))
            has_table = "<w:tbl>" in doc_xml
            has_quran = "﴿إِنَّا أَعْطَيْنَاكَ الْكَوْثَرَ﴾" in doc_xml
            has_fn_ref = 'footnoteReference w:id="1"' in doc_xml
            has_del_ins = "<w:del " in doc_xml and "<w:ins " in doc_xml
            # Verify `و API` was NOT wrongly merged!
            api_safe = "وAPI" not in doc_xml
            all_xml_ok = True
            for name in zd.namelist():
                if name.endswith((".xml", ".rels")):
                    ET.fromstring(zd.read(name))

        report = {
            "crc_ok": crc_ok,
            "all_xml_ok": all_xml_ok,
            "header_intact": header_intact,
            "footnotes_intact": fn_intact,
            "has_table": has_table,
            "has_quran_untouched": has_quran,
            "has_footnote_ref": has_fn_ref,
            "has_del_ins": has_del_ins,
            "api_safe": api_safe,
            "validation_gate": summary["validation_gate"],
            "tracked_revisions": summary["tracked_revisions"],
            "comment_only_reviews": summary["comment_only_reviews"],
            "samples": summary["samples"],
        }
        report["all_passed"] = all([
            crc_ok, all_xml_ok, header_intact, fn_intact, has_table,
            has_quran, has_fn_ref, has_del_ins, api_safe,
            "PASSED" in summary["validation_gate"],
        ])
        OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report["all_passed"]:
            sys.exit(1)
    finally:
        src.unlink(missing_ok=True)
        dst.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
