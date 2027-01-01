"""Production OpenXML (`.docx`) extraction and Track Changes exporter for Lisan_MCP.

Pure Python stdlib (`zipfile` + `xml.etree.ElementTree`, zero external dependencies).
- `extract_docx_paragraphs(docx_path)`: extracts ordered non-empty paragraphs.
- `export_track_changes(...)`: produces a NEW `.docx` (never mutates source!) with
  native `<w:del>/<w:ins>`, `<w:trackRevisions/>`, Arabic sidebar comments with ALMOR
  morphological breakdown & citations, preserves `<w:footnoteReference>` / `<w:endnoteReference>`
  / bookmarks, and enforces a hard ZIP CRC + XML + paragraph parity + comment-ID gate.
"""

from __future__ import annotations

import html
import json
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from pipeline.mcp_client import McpStdioClient

ROOT = Path(__file__).resolve().parent.parent
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
COMMENTS_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments"
COMMENTS_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"
AUTHOR = "Lisan_MCP"


def extract_docx_paragraphs(docx_path: Path) -> list[str]:
    """Extract ordered non-empty plain-text paragraphs from a `.docx` file."""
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


def _xml_esc(s: str) -> str:
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _find_rpr(para_xml: str, char_pos: int) -> str:
    """Grab run properties `<w:rPr>...</w:rPr>` enclosing `char_pos` inside `<w:p>` for style continuity."""
    r_rx = re.compile(r"<w:r(?:\s[^>]*)?>(.*?)</w:r>", re.DOTALL)
    t_rx = re.compile(r"<w:t(?:\s+[^>]*)?>(.*?)</w:t>", re.DOTALL)
    rpr_rx = re.compile(r"<w:rPr>.*?</w:rPr>", re.DOTALL)
    cursor = 0
    for rm in r_rx.finditer(para_xml):
        body = rm.group(1)
        t_parts = [html.unescape(tm.group(1)) for tm in t_rx.finditer(body)]
        r_len = sum(len(x) for x in t_parts)
        if r_len > 0 and cursor <= char_pos < cursor + r_len:
            m = rpr_rx.search(body)
            return m.group(0) if m else ""
        cursor += r_len
    return ""


def _inject_annotations_into_para(
    para_xml: str,
    actions: list[dict[str, Any]],
    next_rev_id: list[int],
    now_iso: str,
) -> tuple[str, int, int]:
    """Rewrite a paragraph's `<w:t>` runs with `<w:del>/<w:ins>` and `<w:commentRange*>`."""
    t_rx = re.compile(r"(<w:t(?:\s+[^>]*)?>)(.*?)(</w:t>)", re.DOTALL)
    matches = list(t_rx.finditer(para_xml))
    if not matches:
        return para_xml, 0, 0

    decoded_runs = [html.unescape(m.group(2)) for m in matches]
    full_text = "".join(decoded_runs)

    resolved: list[tuple[int, int, dict[str, Any]]] = []
    search_from = 0
    for act in sorted(actions, key=lambda a: (a.get("start_char", 0), a.get("end_char", 0))):
        orig = act["original"]
        s = act.get("start_char")
        e = act.get("end_char")
        if isinstance(s, int) and isinstance(e, int) and 0 <= s < e <= len(full_text) and full_text[s:e] == orig:
            rs, re_ = s, e
        else:
            pos = full_text.find(orig, search_from)
            if pos == -1:
                pos = full_text.find(orig)
            if pos == -1:
                continue
            rs, re_ = pos, pos + len(orig)
        if any(not (re_ <= xs or rs >= xe) for xs, xe, _ in resolved):
            continue
        resolved.append((rs, re_, act))
        search_from = re_

    if not resolved:
        return para_xml, 0, 0
    resolved.sort(key=lambda x: x[0])

    rpr_default = _find_rpr(para_xml, 0)
    ppr_m = re.search(r"<w:pPr>.*?</w:pPr>", para_xml, re.DOTALL)
    ppr_xml = ppr_m.group(0) if ppr_m else ""
    open_p_m = re.match(r"<w:p(?:\s[^>]*)?>", para_xml)
    open_p = open_p_m.group(0) if open_p_m else "<w:p>"

    out: list[str] = [open_p, ppr_xml]
    cursor = 0
    tracked_count = 0
    comment_only_count = 0

    def emit_plain_run(txt: str, rpr: str) -> None:
        if not txt:
            return
        sp = ' xml:space="preserve"' if (txt.startswith(" ") or txt.endswith(" ") or "  " in txt) else ""
        out.append(f"<w:r>{rpr}<w:t{sp}>{_xml_esc(txt)}</w:t></w:r>")

    for rs, re_, act in resolved:
        if rs > cursor:
            emit_plain_run(full_text[cursor:rs], _find_rpr(para_xml, cursor) or rpr_default)
        rpr = _find_rpr(para_xml, rs) or rpr_default
        cid = str(act["comment_id"])
        out.append(f'<w:commentRangeStart w:id="{cid}"/>')
        if act["mode"] == "track_change":
            rid_del = str(next_rev_id[0]); next_rev_id[0] += 1
            rid_ins = str(next_rev_id[0]); next_rev_id[0] += 1
            orig = act["original"]
            new = act["suggestion"]
            out.append(
                f'<w:del w:id="{rid_del}" w:author="{AUTHOR}" w:date="{now_iso}">'
                f'<w:r>{rpr}<w:delText xml:space="preserve">{_xml_esc(orig)}</w:delText></w:r>'
                f'</w:del>'
            )
            out.append(
                f'<w:ins w:id="{rid_ins}" w:author="{AUTHOR}" w:date="{now_iso}">'
                f'<w:r>{rpr}<w:t xml:space="preserve">{_xml_esc(new)}</w:t></w:r>'
                f'</w:ins>'
            )
            tracked_count += 1
        else:
            emit_plain_run(full_text[rs:re_], rpr)
            comment_only_count += 1
        out.append(f'<w:commentRangeEnd w:id="{cid}"/>')
        out.append(f'<w:r><w:rPr><w:rStyle w:val="CommentReference"/></w:rPr><w:commentReference w:id="{cid}"/></w:r>')
        cursor = re_

    if cursor < len(full_text):
        emit_plain_run(full_text[cursor:], _find_rpr(para_xml, cursor) or rpr_default)
    # Preserve non-text structural markers (footnotes, endnotes, bookmarks)
    for special_rx in (
        r"<w:r>(?:(?!<w:t[\s>]).)*?<w:footnoteReference[^>]*/?>.*?</w:r>",
        r"<w:r>(?:(?!<w:t[\s>]).)*?<w:endnoteReference[^>]*/?>.*?</w:r>",
        r"<w:bookmarkStart[^>]*/?>",
        r"<w:bookmarkEnd[^>]*/?>",
    ):
        for sm in re.finditer(special_rx, para_xml, re.DOTALL):
            out.append(sm.group(0))
    out.append("</w:p>")
    return "".join(out), tracked_count, comment_only_count


def _build_comments_xml(comments: list[dict[str, Any]], now_iso: str) -> bytes:
    ns = (
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    )
    parts = [f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments {ns}>']
    for c in comments:
        cid = str(c["comment_id"])
        header_line = f'[{c["badge"]}] {c["rule_id"]}'
        if c.get("suggestion"):
            header_line += f'  |  {c["original"]}  ←  {c["suggestion"]}'
        lines = [header_line, c["explanation"]]
        if c.get("morph_summary"):
            lines.append(c["morph_summary"])
        if c.get("citation"):
            lines.append(f'المرجع: {c["citation"]}')
        parts.append(f'<w:comment w:id="{cid}" w:author="{AUTHOR}" w:date="{now_iso}" w:initials="LM">')
        for ln in lines:
            parts.append(
                f'<w:p><w:pPr><w:bidi/></w:pPr><w:r><w:rPr><w:rtl/></w:rPr>'
                f'<w:t xml:space="preserve">{_xml_esc(ln)}</w:t></w:r></w:p>'
            )
        parts.append("</w:comment>")
    parts.append("</w:comments>")
    return "".join(parts).encode("utf-8")


def _ensure_comments_rel(rels_xml: str) -> str:
    if COMMENTS_REL_TYPE in rels_xml:
        return rels_xml
    ids = [int(m.group(1)) for m in re.finditer(r'Id="rId(\d+)"', rels_xml)]
    next_id = max(ids, default=0) + 1
    rel_tag = f'<Relationship Id="rId{next_id}" Type="{COMMENTS_REL_TYPE}" Target="comments.xml"/>'
    return rels_xml.replace("</Relationships>", f"{rel_tag}</Relationships>", 1)


def _ensure_comments_content_type(ct_xml: str) -> str:
    if "/word/comments.xml" in ct_xml:
        return ct_xml
    ov = f'<Override PartName="/word/comments.xml" ContentType="{COMMENTS_CONTENT_TYPE}"/>'
    return ct_xml.replace("</Types>", f"{ov}</Types>", 1)


def _ensure_track_revisions(settings_xml: str) -> str:
    if "<w:trackRevisions" in settings_xml:
        return settings_xml
    return settings_xml.replace("</w:settings>", "<w:trackRevisions/></w:settings>", 1)


def export_track_changes(
    src_docx: Path,
    dst_docx: Path,
    exe_path: Path,
    db_path: Path,
    glossary_path: Path | None = None,
    summary_path: Path | None = None,
    min_auto_conf: float = 0.95,
    max_paras: int = 0,
    no_nc: bool = True,
    brain_b_variant: str = "mini",
    no_sa: bool = False,
) -> dict[str, Any]:
    """Export a validated Word Track Changes `.docx` without modifying `src_docx`."""
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    paragraphs = extract_docx_paragraphs(src_docx)
    if max_paras > 0:
        paragraphs = paragraphs[:max_paras]

    brain_b = None
    if brain_b_variant != "none":
        try:
            if str(ROOT) not in sys.path:
                sys.path.insert(0, str(ROOT))
            from pipeline.brain_b_runner import BrainBOnnx  # noqa: E402
            brain_b = BrainBOnnx(brain_b_variant)
        except Exception as exc:
            print(f"[warn] Brain B ({brain_b_variant}) unavailable, running Brain A only: {exc}", file=sys.stderr)

    brain_b_agreed = 0
    brain_b_disagreed = 0
    brain_b_cache: dict[int, list[dict[str, Any]]] = {}

    extra = ["--commercial-strict"] if no_nc else []
    if no_sa:
        extra.append("--no-sa")
    if glossary_path and glossary_path.exists():
        extra.extend(["--glossary", str(glossary_path)])

    para_actions: dict[int, list[dict[str, Any]]] = {}
    all_comments: list[dict[str, Any]] = []
    morph_cache: dict[str, str] = {}
    next_cid = 0

    with McpStdioClient(exe_path, db_path, extra_args=extra) as client:
        for idx, para in enumerate(paragraphs, start=1):
            sp = client.call_tool(
                "check_spelling",
                {"text": para, "protect_quotes": True, "protect_quran_and_poetry": True, "include_oov": True, "include_grammar": False},
            )
            st = client.call_tool(
                "check_style",
                {"text": para, "protect_quotes": True, "protect_quran_and_poetry": True, "include_oov": False, "include_grammar": True},
            )
            raw_findings = sp.get("findings", []) + st.get("findings", [])
            if not raw_findings:
                continue

            for fd in raw_findings:
                rid = fd["rule_id"]
                if rid.startswith("CONS."):
                    continue
                sug = (fd.get("suggestion") or "").strip()
                conf = float(fd.get("confidence") or 0.0)
                sev = fd.get("severity", "warning")
                lvl = fd.get("level", "L2")
                orig = fd["original"]

                dual_note = ""
                dual_agree: bool | None = None
                if brain_b is not None and rid in ("GR.JUSSIVE.DEFECTIVE", "GR.HAMZA.CASE_PRONOUN", "GR.PREP.MISSING_HAMZA_NOUN", "GR.FIVE_NOUNS.CASE"):
                    if idx not in brain_b_cache:
                        brain_b_cache[idx] = brain_b.predict(para.split())
                    bb_rows = brain_b_cache[idx]
                    norm_orig = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", orig)
                    hit_row = next(
                        (r for r in bb_rows if re.sub(r"[\u064B-\u065F\u0670\u0640]", "", r["word"].strip("،؛:.!؟«»\"()")) == norm_orig),
                        None,
                    )
                    if hit_row is not None:
                        if rid == "GR.JUSSIVE.DEFECTIVE":
                            dual_agree = hit_row.get("pos") == "verb" and hit_row.get("mod") == "j"
                        elif rid == "GR.PREP.MISSING_HAMZA_NOUN":
                            dual_agree = hit_row.get("pos") in ("noun", "noun_prop", "adj") or hit_row.get("cas") == "g"
                        elif rid == "GR.HAMZA.CASE_PRONOUN":
                            want = "g" if "مجرور" in fd.get("rule_explanation_ar", "") else ("a" if "منصوب" in fd.get("rule_explanation_ar", "") else "n")
                            dual_agree = hit_row.get("cas") == want
                        elif rid == "GR.FIVE_NOUNS.CASE":
                            want = "g" if "الجر" in fd.get("rule_title_ar", "") else "a"
                            dual_agree = hit_row.get("cas") == want
                        if dual_agree:
                            brain_b_agreed += 1
                            dual_note = f" [توافق العقلين A + B ({brain_b_variant}) ✓]"
                        else:
                            brain_b_disagreed += 1
                            dual_note = f" [تعارض A ≠ B ({brain_b_variant}: {hit_row.get('pos')}/{hit_row.get('cas')}/{hit_row.get('mod')}) — مراجعة بشرية!]"

                is_strict_auto = bool(sug) and sug != orig and dual_agree is not False and (
                    (lvl == "L1" and sev == "error")
                    or (
                        lvl == "L2"
                        and sev == "warning"
                        and rid != "OOV.UNKNOWN_WORD"
                        and (
                            (fd.get("origin") != "brain_a_case" and conf >= min_auto_conf)
                            or (dual_agree is True)
                        )
                    )
                )
                mode = "track_change" if is_strict_auto else "comment_only"
                badge = (
                    f"تعديل مؤكّد — تتبّع تغييرات{dual_note}"
                    if is_strict_auto
                    else f"مراجعة بشرية فقط (لم يُعدَّل النص){dual_note}"
                )

                morph_summary = ""
                if rid.startswith(("GR.", "OH.", "OOV.")) and len(orig.split()) == 1:
                    if orig not in morph_cache:
                        an = client.call_tool("analyze_word", {"word": orig, "context": para})
                        bds = an.get("morph_breakdown", [])
                        morph_cache[orig] = bds[0]["summary_ar"] if bds else ""
                    morph_summary = morph_cache[orig]

                cite = fd.get("source_citation") or {}
                cite_str = f'{cite.get("title", "")} — {cite.get("reference", "")}'.strip(" —")

                cid = next_cid
                next_cid += 1
                comment_obj = {
                    "comment_id": cid,
                    "mode": mode,
                    "badge": badge,
                    "rule_id": rid,
                    "original": orig,
                    "suggestion": sug if sug and sug != orig else "",
                    "explanation": f'{fd.get("rule_title_ar", "")}: {fd.get("rule_explanation_ar", "")}',
                    "morph_summary": morph_summary,
                    "citation": cite_str,
                    "start_char": fd["span"]["start_char"],
                    "end_char": fd["span"]["end_char"],
                    "para": idx,
                    "confidence": conf,
                }
                para_actions.setdefault(idx, []).append(comment_obj)
                all_comments.append(comment_obj)

    next_rev_id = [100]
    total_tracked = 0
    total_comment_only = 0
    applied_cids: set[int] = set()

    with zipfile.ZipFile(src_docx, "r") as zin:
        raw_doc = zin.read("word/document.xml").decode("utf-8")
        p_rx = re.compile(r"<w:p(?:\s[^>]*)?>.*?</w:p>|<w:p/>", re.DOTALL)
        t_rx = re.compile(r"<w:t(?:\s+[^>]*)?>(.*?)</w:t>", re.DOTALL)

        out_chunks: list[str] = []
        last = 0
        non_empty_idx = 0
        for pm in p_rx.finditer(raw_doc):
            out_chunks.append(raw_doc[last : pm.start()])
            p_xml = pm.group(0)
            txt = "".join(html.unescape(tm.group(1)) for tm in t_rx.finditer(p_xml))
            if txt.strip() != "":
                non_empty_idx += 1
                acts = para_actions.get(non_empty_idx)
                if acts:
                    updated_p, tc, cc = _inject_annotations_into_para(p_xml, acts, next_rev_id, now_iso)
                    total_tracked += tc
                    total_comment_only += cc
                    if tc + cc > 0:
                        for cm in re.finditer(r'<w:commentRangeStart w:id="(\d+)"/>', updated_p):
                            applied_cids.add(int(cm.group(1)))
                    p_xml = updated_p
            out_chunks.append(p_xml)
            last = pm.end()
        out_chunks.append(raw_doc[last:])
        new_doc_bytes = "".join(out_chunks).encode("utf-8")

        final_comments = [c for c in all_comments if c["comment_id"] in applied_cids]
        comments_bytes = _build_comments_xml(final_comments, now_iso)

        with zipfile.ZipFile(dst_docx, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            wrote_comments = False
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "word/document.xml":
                    zout.writestr(item, new_doc_bytes)
                elif item.filename == "word/comments.xml":
                    zout.writestr(item, comments_bytes)
                    wrote_comments = True
                elif item.filename == "word/_rels/document.xml.rels":
                    zout.writestr(item, _ensure_comments_rel(data.decode("utf-8")).encode("utf-8"))
                elif item.filename == "[Content_Types].xml":
                    zout.writestr(item, _ensure_comments_content_type(data.decode("utf-8")).encode("utf-8"))
                elif item.filename == "word/settings.xml":
                    zout.writestr(item, _ensure_track_revisions(data.decode("utf-8")).encode("utf-8"))
                else:
                    zout.writestr(item, data)
            if not wrote_comments:
                zout.writestr("word/comments.xml", comments_bytes)

    try:
        with zipfile.ZipFile(dst_docx, "r") as zchk:
            if zchk.testzip() is not None:
                raise RuntimeError("ZIP CRC check failed!")
            for name in zchk.namelist():
                if name.endswith((".xml", ".rels")):
                    ET.fromstring(zchk.read(name))
            doc_xml = zchk.read("word/document.xml").decode("utf-8")
            com_xml = zchk.read("word/comments.xml").decode("utf-8")
            doc_cids = set(re.findall(r'<w:commentRangeStart w:id="(\d+)"/>', doc_xml))
            com_cids = set(re.findall(r'<w:comment w:id="(\d+)"', com_xml))
            if doc_cids != com_cids:
                raise RuntimeError(f"Comment ID mismatch: doc={len(doc_cids)} vs comments={len(com_cids)}")
        src_p_count = len(extract_docx_paragraphs(src_docx))
        dst_p_count = len(extract_docx_paragraphs(dst_docx))
        if src_p_count != dst_p_count:
            raise RuntimeError(f"Paragraph count mismatch: src={src_p_count} vs dst={dst_p_count}")
    except Exception:
        dst_docx.unlink(missing_ok=True)
        raise

    summary = {
        "src_docx": str(src_docx),
        "dst_docx": str(dst_docx),
        "dst_bytes": dst_docx.stat().st_size,
        "paragraphs_verified": src_p_count,
        "tracked_revisions": total_tracked,
        "comment_only_reviews": total_comment_only,
        "total_comments": len(final_comments),
        "brain_b_variant": brain_b_variant if brain_b is not None else "none",
        "dual_brain_agreed": brain_b_agreed,
        "dual_brain_disagreed": brain_b_disagreed,
        "min_auto_confidence": min_auto_conf,
        "validation_gate": "PASSED (ZIP CRC, all XML/RELS, paragraph parity, comment IDs)",
        "samples": [
            {
                "para": c["para"],
                "mode": c["mode"],
                "rule_id": c["rule_id"],
                "original": c["original"],
                "suggestion": c["suggestion"],
                "morph_summary": c["morph_summary"],
                "citation": c["citation"],
            }
            for c in final_comments[:12]
        ],
    }
    if summary_path:
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary
