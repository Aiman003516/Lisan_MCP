# Lisan_MCP — Quick Demo (Synthetic Arabic Example)

> **100% synthetic example** illustrating how `Lisan_MCP` catches real Arabic orthography, grammar, punctuation, and consistency issues while strictly protecting URLs, emails, inline code, quotes, and Quranic verses.

---

## Input Text (Before)

```markdown
فى البداية ، أرسل الطلب الى `support@example-guidance.org` عبر https://example-guidance.org/ar و تأكد من رقم `REF-2027-01`.
لم تنتهي مراجعة الملف بعد؟. قال الموظف: تسعة ألف دقيقة، والطلب الغير مكتمل مرفوض انشاء الله.
سافر ابراهيم إلى المانيا، بينما قابل «المسؤول» لاحقًا "المسئول" المالي.
قال تعالى: ﴿إِنَّا أَعْطَيْنَاكَ الْكَوْثَرَ﴾.
```

## Expected Findings (Grouped by Trust Tier)

| Level | Rule ID | Original | Suggestion | Plain-Arabic Reason |
| :---: | :--- | :--- | :--- | :--- |
| **`L1`** | `OA.YEH.FUNCTION_WORDS` | `فى` | `في` | الياء المنقوطة في الحروف والأسماء الموصولة |
| **`L1`** | `PC.SPACE_BEFORE_PUNCT` | ` ،` | `،` | عدم وضع مسافة قبل علامة الترقيم |
| **`L1`** | `OH.HAMZA.QAT.PARTICLE_ILA` | `الى` | `إلى` | همزة القطع في حرف الجر (إلى) |
| **`L1`** | `SP.WAW.DETACHED` | `و تأكد` | `وتأكد` | وصل واو العطف بالكلمة التالية |
| **`L1`** | `PC.QMARK_PERIOD` | `؟.` | `؟` | حذف النقطة الزائدة بعد علامة الاستفهام |
| **`L1`** | `MG.INSHAA_ALLAH` | `انشاء الله` | `إن شاء الله` | فصل «إن شاء الله» ورسم همزتها |
| **`L2`** | `GR.JUSSIVE.DEFECTIVE` | `تنتهي` | `تنتهِ` | حذف حرف العلة من الفعل المعتل بعد (لم) |
| **`L2`** | `GR.NUM.ALF_PLURAL` | `ألف` | `آلاف` | جمع تمييز الألوف بعد الأعداد (3–10) |
| **`L2`** | `OH.HAMZA.PROPER_NOUN` | `ابراهيم` / `المانيا` | `إبراهيم` / `ألمانيا` | همزة القطع في أسماء الأعلام والدول (`Wikidata` + `ALMOR` guard) |
| **`L3`** | `STYLE.AL_GHAYR_MODIFIER` | `الغير مكتمل` | `غير المكتمل` | إدخال (ال) على المضاف إليه لا على (غير) |
| **`L3`** | `CONS.HAMZA_DOUBLET_MIX` | `المسؤول / المسئول` | `المسؤول` | توحيد رسم الهمزة المتوسطة عبر المستند |
| **`L3`** | `CONS.QUOTE_STYLE_MIX` | `«...» / "..."` | `«...»` | توحيد علامات التنصيص عبر المستند |

### Strictly Protected (Zero Modifications!)
- `support@example-guidance.org` (email)
- `https://example-guidance.org/ar` (URL)
- `` `REF-2027-01` `` (inline code)
- `﴿إِنَّا أَعْطَيْنَاكَ الْكَوْثَرَ﴾` (Quranic ornate brackets — **0 violations across all 5,866 `MAQAM` verses**)

---

## Word Track Changes Workflow (`eval/export_track_changes_docx.py`)

```powershell
python eval/export_track_changes_docx.py `
  --src my_book.docx `
  --dst my_book_tracked.docx `
  --glossary book_glossary.toml `
  --brain-b medium
```

- **Auto Track Change (`<w:del>/<w:ins>`):** applied **only** for high-confidence (`>= 0.95`) deterministic `L1`/`L2` rules (or Dual-Brain `A + B Medium` agreement).
- **Comment-Only Review (`word/comments.xml`):** all `L3` advisories, `OOV` items, and Dual-Brain disagreements — showing the exact **`ALMOR` morphological breakdown** (root / pattern / affixes) and Academy/source citation.
- **Built-in Safety Gate:** validates ZIP CRC, every XML/RELS file, paragraph count parity, and comment ID integrity before saving.
