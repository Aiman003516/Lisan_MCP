# Lisan_MCP — External Benchmark Report

> **Honesty & Anti-Circular Validation Policy:**
> All metrics below are measured by running the live compiled `lisan-mcp.exe`
> over `stdio` against external, human-annotated datasets (`Apache-2.0` /
> `CC-BY-4.0`). No rule pack is graded against its own examples, and no
> benchmark score is fabricated or rounded up.

## Build Under Test

- **Date (UTC):** `2026-12-29`
- **Database:** `data/lisan_core.db` (`151,261,184` bytes)
  - **SHA-256:** `c9b26da68fd9f1c33dae5aff8412993cc7e5d52c47777b780fc773cda3dc5447`
  - **Sources (`4`):**
    - `lisan_rules_v1` (`Apache-2.0`, `authored_rules`) — `37` rules (`orthography.toml`, `punctuation_typography.toml`, `common_errors.toml`)
    - `camel_morph_msa_v1` (`CC-BY-4.0`, `primary_academic`) — `101,168` unique lemmas, `96,988` surface stems, `5,055` roots, `4` quarantined (`BAD_ROOT_LEN`)
    - `awn4_v4_1` (`CC-BY-4.0`, `translated_lexicon` — AI-assisted translation disclosed in upstream XML) — `135,924` entries across `120,630` synsets, `0` quarantined
    - `ayaspell_v3_5` (`MPL-1.1`, `primary_academic`) — `294,177` unique surface forms, `0` quarantined
  - **Totals:** `237,092` lexicon entries, `391,165` surface forms, `4` quarantined rows, `0` cross-source conflicts
- **Server Binary:** `target/release/lisan-mcp.exe`
  - **SHA-256:** see `eval/benchmark_results.json` (`exe_sha256`)

## Reproduction Command

```powershell
python -m pipeline.build_db --with-downloads
python eval/run_benchmarks.py
```

---

## 1. `Nahw-Passage.json` (QCRI — `Apache-2.0`)

- **Dataset SHA-256:** `97d4f5e0b75ff5848ffdff113a74676c0de607d0bb877e1f26c1bde1585a2208`
- **Size:** `100` unique passages, `511` human-annotated error items (see `eval/benchmark_results.json` for exact word count)
- **Scope note:** `Nahw-Passage` is predominantly a **syntax, case-inflection, and verb-mood** benchmark (Layer 4). Layer 0/1 intentionally covers only unambiguous deterministic orthography and punctuation errors.

### Overall Raw Metrics (Layer 0 + Layer 1 Rules Only)

| Metric | Value |
| :--- | :---: |
| `TP` (span detected) | **4** |
| `TP` (exact correction match) | **4** (100% of detections) |
| `FP` (unmodified vs. gold) | **3** |
| `FN` | **507** |
| Detection Precision | **0.5714** |
| Recall (all 511 errors) | **0.0078** |
| `F0.5` (all 511 errors) | **0.0371** |
| `FP / 1,000 words` | **0.629** |

### Heuristic Orthography Slice (`105` / `511` items)

- `TP`: **4**, `FN`: **101**, Slice Recall: **0.0381**, `F0.5` (using overall precision): **0.1504**
- Why Layer 1 misses the remaining `101` items: most require **inflectional/syntactic context** (e.g., `رؤسائكم → رؤساءكم` because the word is an object in accusative case) or **attached-pronoun morphology** (`وهيؤها → وهيئوها`), which belong to Layers 3–4.

### Complete Audit of All `4` True Positives & All `3` Unmatched Flags

- **True Positives (`4/4` exact):**
  - `passage 31` (`OH.HAMZA.FINAL.ON_LINE`): `شيئ → شيء`
  - `passage 51` (`OH.HAMZA.QAT.MASDAR_FORM4`): `اتقان → إتقان`
  - `passage 58` (`OH.HAMZA.FINAL.TANWEEN_AFTER_ALEF`): `بناءًا → بناءً`
  - `passage 97` (`OH.HAMZA.QAT.MASDAR_FORM4`): `اتقان → إتقان`
- **Unmatched Flags (`3` raw FPs — all genuine unannotated punctuation spacing errors):**
  - `passage 24` (`PC.SPACE_BEFORE_PUNCT`): `(تعالى) ،` → `،`
  - `passage 25` (`PC.SPACE_BEFORE_PUNCT`): ` :` → `:`
  - `passage 46` (`PC.SPACE_BEFORE_PUNCT`): `الإجازة ،` → `،`
  - *Note:* These remain counted as `FP` in the raw table above because `Nahw-Passage` does not annotate punctuation spacing.

---

## 2. `MAQAM` Quranic Corpus (CAMeL Lab — `CC-BY-4.0`)

- **Uthmani SHA-256:** `3bd2455b4bc91d053e8d2edd167fdb2f1879fee42ea4b28798a8bf4559432796`
- **Imla'i SHA-256:** `7e1b9f6512c810bf5b5d1e566294babcd926ea2123b4fdbeb401c2f8ae2bbcb5`
- **Verses evaluated:** `5,866` verses (`75,883` Uthmani words / `76,246` Imla'i words)

| Script | Bracketed `﴿...﴾` Violations | Unbracketed Triggers | Triggers / 1k Words | Breakdown |
| :--- | :---: | :---: | :---: | :--- |
| **Uthmani** | **0 / 5,866** | `1,498` | `19.741` | `OA.YEH.FUNCTION_WORDS` (`1,478`), `STYLE.REPEAT_WORD` (`10`), `OW.ALIF_FARIQA.FIRST_PERSON` (`8` — likely Uthmani `أدعوا`/`ندعوا` spelling; shielded by `﴿...﴾`), `OH.HAMZA.QAT.PARTICLE_ILA` (`2`) |
| **Imla'i** | **0 / 5,866** | `8` | `0.105` | `STYLE.REPEAT_WORD` (`8` — *0 error-tier false positives!*) |

### Real Defects Caught & Fixed via External Benchmarking

Running `MAQAM` and `Nahw-Passage` immediately exposed four genuine ambiguous homographs in `rules/orthography.toml`, which were removed and verified:

1. `ادعوا` removed from `OW.ALIF_FARIQA.FIRST_PERSON` (valid plural imperative `ٱدْعُوا`, NOT `أدعو` — caught `8` times in Quranic Imla'i!).
2. `ارجوا` removed from `OW.ALIF_FARIQA.FIRST_PERSON` (valid plural imperative `ٱرْجُوا`).
3. `أبدوا` removed from `OW.ALIF_FARIQA.FIRST_PERSON` (valid 3pl past tense `أَبْدَوْا`).
4. `معني` removed from `OA.ALEF_MAQSURA.EXTENDED` (valid active participle `مَعْنِيّ` *"concerned"*).
5. `STYLE.REPEAT_WORD` reclassified from `warning` to `style_advisory` (emphatic repetition / توكيد لفظي such as `اتحدوا اتحدوا` and `هيهات هيهات` is valid in literature and rhetoric).

> **Key Architectural Takeaway:** Unbracketed Quranic Uthmani text triggers `1,478` `OA.YEH.FUNCTION_WORDS` hits (`فى`, `الذى`, `التى`) because Uthmani orthography intentionally uses dotless final `ى`. This empirically confirms why Layer 2 needs a `MAQAM`-derived n-gram hash guard for **unbracketed** Quranic quotes.

---

## Pending External Benchmarks (Not Yet Run)

- `QALB-2014` / `QALB-2015` (Arabic GEC, news comments & L2)
- `ZAEBUC` (Arabic student essays)
- `UD_Arabic-PUD` (POS / morphology)
- `root-extraction-validation-data` (root extraction)

---

## 3. Layer 2 Upgrades (`OOV.UNKNOWN_WORD` + `MAQAM` N-gram Shield + `pack_classical.db`)

Measured after adding:
- `quran_ngrams` table in `data/lisan_core.db` (`121,239` FNV-1a 64-bit hashes: `52,458` Uthmani plain 4-grams + `68,781` Uthmani/Imla'i search 5-grams)
- `OOV.UNKNOWN_WORD` (`L2`, `warning`) against `391,165` `surface_forms` + `lexicon_entries` with Arabic proclitic/enclitic/tanween/double-enclitic backoff and O(1) suggestion engine
- Dictionary-backed 1-vs-1 tie-breaking in `CONS.NAME_HAMZA_DRIFT` (`camel_morph_msa_v1`)
- Dash-prefixed dialogue shield (`—` / `–`) and `--glossary book_glossary.toml`
- Separate optional sidecar `data/packs/pack_classical.db` (`30.6 MB`, `47,919` entries, `4,579` roots, Lane's Lexicon `GPL-3.0`, auto-attached read-only via `ATTACH DATABASE`)

### Comparison Table (Layer 0+1 vs. Layer 2)

| Benchmark | Metric | Layer 0+1 | Layer 2 (before tanween fix) | Layer 2 (refined) |
| :--- | :--- | :---: | :---: | :---: |
| **`Nahw-Passage.json`** (`511` errors) | `TP` / `FP` / `FN` | `4` / `3` / `507` | `89` / `66` / `422` | **`34` / `11` / `477`** |
| **`Nahw-Passage.json`** | Precision (detection) | `0.5714` | `0.5742` | **`0.7556`** |
| **`Nahw-Passage.json`** | Recall (all 511) | `0.0078` | `0.1742` | **`0.0665`** |
| **`Nahw-Passage.json`** | `F0.5` (all 511) | `0.0371` | `0.3935` | **`0.2460`** |
| **`Nahw-Passage.json`** (ortho slice `105`) | `TP` / Recall / `F0.5` | `4` / `0.0381` / `0.1504` | `29` / `0.2762` / `0.4723` | **`28` / `0.2667` / `0.5528`** |
| **`MAQAM` Uthmani** (`5,866` verses) | Bracketed `﴿...﴾` violations | **`0`** | **`0`** | **`0`** |
| **`MAQAM` Uthmani** | Unbracketed triggers (`per 1k`) | `1,498` (`19.741`) | `91` (`1.199`) | **`57` (`0.751`)** |
| **`MAQAM` Imla'i** (`5,866` verses) | Bracketed `﴿...﴾` violations | **`0`** | **`0`** | **`0`** |
| **`MAQAM` Imla'i** | Unbracketed triggers (`per 1k`) | `8` (`0.105`) | `89` (`1.167`) | **`36` (`0.472`)** |
| **Novel (`51,060` words)** | `OOV.UNKNOWN_WORD` hits | `0` (disabled) | `420` | **`64`** |
| **Novel (`51,060` words)** | Auto-protected unbracketed Quran | `0` | **`1`** | **`1`** |

*Note:* The raw `Nahw-Passage` `FP=11` count includes the same `3` genuine unannotated `PC.SPACE_BEFORE_PUNCT` spacing errors (` ،` and ` :`). The `30` `OOV.UNKNOWN_WORD` hits caught real errors such as `الإهتمام`, `وإستعادة`, `فإجلس`, `وإملأ`, `وإمنح`, `وإنطلاقًا`, `تسببو`, `هادىء`, and `أتسألا`. Remaining `MAQAM` unbracketed triggers come mainly from verses shorter than 4 words and Uthmani dotless-ya / Rasm tokens (`كهيعص`, `طسم`, `ءامنين`, `أمرى`).
*Note 2:* Results in section 3 were measured before the 1-line `ؤ`-before-`ئ` ordering tweak in `src/oov.rs` (`confusable_replacements('أ')`), which affects suggestion ordering only (not detection counts).

---

## 4. Layer 3 Upgrades (Full Deterministic ALMOR Morphological Analyzer)

Imported the **full** `CAMeL Morph MSA v1.0` ALMOR database (`CC-BY-4.0`) into `data/lisan_core.db` (`181.2 MB` total):
- `morph_prefixes`: `12,724` rows (loaded into Rust RAM)
- `morph_suffixes`: `15,044` rows (loaded into Rust RAM)
- `morph_stems`: `175,963` rows (`9` `backoff` rows skipped, indexed on `key`)
- Compatibility matrices: `TABLE AB` (`4,332`), `TABLE BC` (`9,059`), `TABLE AC` (`1,432`)
- `analyze_word` runs full prefix + stem + suffix compatibility checking with strict orthography matching (ignoring CAMeL's internal `#` definite-article marker and treating scholarly `ٱ` as matching bare `ا`), returning exact root, lemma, pattern, POS, gender, number, person, aspect, voice, mood, state, case, gloss, and citation in ~`1.6 – 10.5 ms` per word.
- `OOV.UNKNOWN_WORD` now backs off to `MorphAnalyzer::is_valid_word` for words missed by the O(1) `surface_forms` hash set.

### Progression Across Layers (Exact Measured Numbers)

| Benchmark | Metric | Layer 0+1 | Layer 2 (refined) | Layer 3 (ALMOR) |
| :--- | :--- | :---: | :---: | :---: |
| **`Nahw-Passage.json`** (`511` errors) | `TP / FP / FN` | `4 / 3 / 507` | `34 / 11 / 477` | **`30 / 7 / 481`** |
| **`Nahw-Passage.json`** | Precision (detection) | `0.5714` | `0.7556` | **`0.8108`** |
| **`Nahw-Passage.json`** | `F0.5` (all 511) | `0.0371` | `0.2460` | **`0.2276`** |
| **`MAQAM` Uthmani** (`5,866` verses) | Bracketed `﴿...﴾` violations | **`0`** | **`0`** | **`0`** |
| **`MAQAM` Uthmani** | Unbracketed triggers (`per 1k`) | `1,498` (`19.741`) | `57` (`0.751`) | **`53` (`0.698`)** |
| **`MAQAM` Imla'i** (`5,866` verses) | Bracketed `﴿...﴾` violations | **`0`** | **`0`** | **`0`** |
| **`MAQAM` Imla'i** | Unbracketed triggers (`per 1k`) | `8` (`0.105`) | `36` (`0.472`) | **`20` (`0.262`)** |
| **Novel (`51,060` words)** | `OOV.UNKNOWN_WORD` hits | `0` | `64` | **`48`** |
| **Novel (`51,060` words)** | Total findings (`L1 + L2 + L3`) | `56` | `120` | **`104`** |

*Note:* Of the `7` raw `FP` items on `Nahw-Passage.json` in Layer 3, `3` are genuine unannotated `PC.SPACE_BEFORE_PUNCT` spacing errors (` ،`, ` :`) and `1` (`إقتداءا`) is a genuine unannotated orthography error (`اقتداءً`).
### External Layer 3 Morphological Benchmarks (`eval/eval_layer3_external.py`)

Measured directly against the live Rust `ALMOR` `MorphAnalyzer` (`analyze_word`, out-of-context, zero disambiguation):

| Benchmark | License | Size | Metric | Result |
| :--- | :---: | :---: | :--- | :---: |
| **`root-extraction-validation-data`** (Mawardi, Tusi, Sarakhsi) | `CC-BY-4.0` | `2,064` words | Top-1 Root Accuracy | **`0.8130`** (`81.3%`) |
| **`root-extraction-validation-data`** | `CC-BY-4.0` | `2,064` words | Oracle Any-Analysis Root | **`0.8619`** (`86.2%`) |
| **`UD_Arabic-PUD`** (`ar_pud-ud-test.conllu`) | `CC-BY-SA-4.0` | `1,500` tokens | Morphological Coverage | **`0.9753`** (`97.5%`) |
| **`UD_Arabic-PUD`** | `CC-BY-SA-4.0` | `1,500` tokens | POS `Recall@any` | **`0.9307`** (`93.1%`) |
| **`UD_Arabic-PUD`** | `CC-BY-SA-4.0` | `1,500` tokens | Lemma `Recall@any` | **`0.9153`** (`91.5%`) |

*(See `eval/layer3_external_results.json` for full JSON output including sample root misses.)*

### Installed Multi-Pack Local Database Stack

| Database File | License SPDX | Tier | Entries / Passages | Size |
| :--- | :---: | :---: | :---: | :---: |
| `data/lisan_core.db` | `Apache-2.0` / `CC-BY-4.0` / `MPL-1.1` | `core_permissive` | `237,092` lemmas (`391,165` surfaces + `ALMOR` + `121,239` Quran hashes) | `181.2 MB` |
| `data/packs/pack_classical.db` | `GPL-3.0` | `copyleft_pack` | `47,919` Lane's Lexicon entries (`4,579` roots) | `30.6 MB` |
| `data/packs/pack_arwiktionary.db` | `CC-BY-SA-4.0` | `sharealike_pack` | `36,655` Arabic Wiktionary entries (`2,181` roots) | `12.1 MB` |
| `data/packs/pack_openiti_nc.db` | `CC-BY-NC-SA-4.0` | `user_nc` (opt-out: `--no-nc`) | `553,100` structured passages (8 classical lexicons) | `537.0 MB` |
| **Total Searchable Offline** | — | — | **`874,766` entries & passages** | **`760.9 MB`** |

Staged Layer 6 offline ONNX models in `data/models/` (verified `SHA-256`, `Apache-2.0`, CPU `onnxruntime` ready):
- `tashkeel_nano_1p1m` (`4.8 MB` `model.onnx`)
- `catt_ed_int8` (`11.7 MB` `encoder_int8.onnx` + `15.0 MB` `decoder_int8.onnx`)

---

## 5. Layer 4.1 Upgrades (Standalone Toggleable `src/grammar.rs`) + Layer 6 Prototype (`pipeline/diacritize.py`)

Added standalone deterministic grammar module `src/grammar.rs` (toggleable via `include_grammar: bool`, powered by `ALMOR`), implementing `GR.JUSSIVE.AFAL_KHAMSA`, `GR.JUSSIVE.DEFECTIVE`, `GR.JUSSIVE.LA_NAHIYA` (`L3`), `GR.SUBJUNCTIVE.AFAL_KHAMSA`, `GR.NUM.ALF_PLURAL`, `GR.PREP.PLURAL_DUAL_CASE`, and `GR.INNA.PLURAL_CASE`.

### Full Progression Across Layers (Exact Measured Numbers)

| Benchmark | Metric | Layer 0+1 | Layer 2 | Layer 3 (`ALMOR`) | **Layer 4.1 (`GR.*`)** |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **`Nahw-Passage.json`** (`511` errors) | `TP / FP / FN` | `4 / 3 / 507` | `34 / 11 / 477` | `30 / 7 / 481` | **`32 / 7 / 479`** |
| **`Nahw-Passage.json`** | Precision (detection) | `0.5714` | `0.7556` | `0.8108` | **`0.8205`** |
| **`Nahw-Passage.json`** | `F0.5` (all 511) | `0.0371` | `0.2460` | `0.2276` | **`0.2399`** |
| **`Nahw-Passage.json`** | `GR.*` Precision | — | — | — | **`1.0000` (`2/2`, `0` FPs)** |
| **`MAQAM` Uthmani** (`5,866` verses) | Bracketed `﴿...﴾` violations | **`0`** | **`0`** | **`0`** | **`0`** |
| **`MAQAM` Uthmani** | Unbracketed (`per 1k`) | `1,498` (`19.741`) | `57` (`0.751`) | `53` (`0.698`) | **`53` (`0.698`, `0` new `GR.*` FPs)** |
| **`MAQAM` Imla'i** (`5,866` verses) | Unbracketed (`per 1k`) | `8` (`0.105`) | `36` (`0.472`) | `20` (`0.262`) | **`20` (`0.262`, `0` new `GR.*` FPs)** |
| **Novel (`51,060` words)** | Total findings (`L1+L2+L3`) | `56` | `120` | `104` | **`109`** (`55` L1 + `53` L2 + `1` L3) |

### Real Defects Caught & Fixed During Layer 4.1 Gate
1. `أن يتعاون → يتعاوا` (`Nahw-Passage` pid 81): fixed by requiring ALMOR's actual `enclitic` to equal `ون`/`ان` (so radical-final `ن` verbs like `يتعاون` from `ع و ن` are never touched).
2. `لم تكوني` (`ياء المخاطبة`), `لم تريني`/`لم ترني` (`نون الوقاية`), and `تُنْتَهَيْ` (passive `َيْ`): fixed by checking **vocalized** `a.enclitic` (`"\u{0650}ي"` for true 2fs `ياء المخاطبة`, not stripped `"ي"`), allowing `لم` to override rare secondary noun homographs (`أَقَضِّي`), and adding contextual `GR.JUSSIVE.AMBIGUOUS_2FS` (`L3` author choice when genuinely ambiguous). Verified **`5/5` (`100%`)** in the novel: **`لم أقضي → لم أقضِ`** (para 1017), **`لم تنتهي → لم تنتهِ`** (para 2903), **`لم أنتهي → لم أنتهِ`** (para 4287), and **`تسعة ألف → تسعة آلاف`** ×2 (paras 1495, 2916) — **`0` false positives** across the novel, `Nahw-Passage`, and `MAQAM`!
3. `لا تحتاجون إلى الليل؟` and `لماذا لا تفترضان`: fixed by skipping interrogative contexts and placing `GR.JUSSIVE.LA_NAHIYA` at `L3` (`style_advisory`).

### Layer 6 Prototype (`pipeline/diacritize.py` — `tashkeel_nano_1p1m`, `Apache-2.0`)
- Evaluated on **30 real paragraphs** from a private 51K-word Arabic novel manuscript on CPU via `onnxruntime`:
  - **Speed:** `1.03 s` total (**`34.4 ms / paragraph`**)
  - **Letter Preservation:** **`100%`** (`0` distorted characters; Quranic `﴿...﴾` preserved verbatim)
  - **Honest quality note:** Internal word vocalization is generally strong (including assimilation like `لَمْ يَذْهَبِ الطُّلَّابُ`), while case endings still exhibit occasional errors (`فَتَاةٌ غَرِيبَةً`, `يَوْمَكَ نَاقِصٌ`, `لَمْ أَعِدْ`). Kept strictly at **`L4` (human-review advisory)**. Comparing `catt_ed_int8` (`26.7 MB`, already staged in `data/models/`) is the natural next step for higher case-ending accuracy.

---

## 6. `v0.2.0` Upgrades (`Brain A + Brain B v2`, `Wikidata AR`, `OH.HAMZA.PROPER_NOUN`, `GR.*` Expansion)

Added:
- **`Brain A v2`** (`13.11 MB` quantized `LSBA v2` Rust Viterbi, `0` external deps) + **`Brain B v2`** (`mini` `11.19 MB` / `medium` `40.45 MB` INT8 ONNX), trained strictly on `BAREC-TB` (`MIT`) + `MAQAM` (`CC-BY-4.0`).
- **`pack_wikidata_ar.db`** (`1,745,607` Arabic entities, `277,587` aliases, `CC0-1.0`, zero-RAM read-only indexed SQLite sidecar). `aliases` strictly excluded from OOV whitelist.
- **`OH.HAMZA.PROPER_NOUN`** (`Wikidata` `sitelink_count >= 15`, `ALMOR`-guarded against verbs/common nouns, supports `ال`/`و`/`ف`/`ب`/`ك` proclitics).
- Expanded `src/grammar.rs` (`GR.HAMZA.CASE_PRONOUN`, `GR.PREP.MISSING_HAMZA_NOUN`, `GR.CONJ.IMMA_HAMZA`, `GR.NUM.{3_10,HUNDRED_THOUSAND}_GENITIVE`, `GR.NUM.TAMYIZ_11_99`, `GR.FIVE_NOUNS.CASE`, `GR.VALENCY.*`, `GR.TANWEEN.KANA_LAYSA`).

### Latest Verified External Metrics (`v0.2.0`)

| Benchmark | Metric | Result |
| :--- | :--- | :---: |
| **`Nahw-Passage.json`** (`511` gold errors) | `TP / FP / FN` | **`44 / 7 / 467`** |
| **`Nahw-Passage.json`** | Detection Precision | **`0.8627`** (`86.27%`) |
| **`Nahw-Passage.json`** | Recall (all 511 errors) | **`0.0861`** (`8.61%`) |
| **`Nahw-Passage.json`** | `F0.5` (all 511 errors) | **`0.3077`** |
| **`MAQAM` Uthmani** (`5,866` verses) | Bracketed `﴿...﴾` / Unbracketed (`per 1k`) | **`0`** / `54` (`0.712`) |
| **`MAQAM` Imla'i** (`5,866` verses) | Bracketed `﴿...﴾` / Unbracketed (`per 1k`) | **`0`** / `20` (`0.262`) |
| **Proper-Noun Hamza Probe** (`28` canonical / `24` bare-alef) | Canonical FP / Bare-alef Caught | **`0 / 28`** / **`16 / 24` (`66.7%`, up from `8.3%`)** |
| **Dual-Brain `A + Medium` (`BAREC-TB` test)** | `POS` / `Case` / `Mood` / `Aspect` Agreement | **`97.98%`** / **`97.52%`** / **`99.50%`** / **`99.62%`** |

### Verified `OH.HAMZA.PROPER_NOUN` New Hits on `Nahw-Passage.json` (`3/3` Exact, `0` FPs)
- `passage 72`: `باعجاب → بإعجاب`
- `passage 81`: `الارهاب → الإرهاب`
- `passage 91`: `والابداع → والإبداع`

---

## 7. Multi-Corpus Open-Source Stress Test (`115,438` Words, `--no-nc`)

Run locally via `lisan-mcp.exe --no-nc` (commercial-clean mode) across **7 external/simulated corpora** staged inside gitignored `eval/datasets/stress_v03/`.
*(Honest note on requested corpora: `mohres/The_Arabic_E-Book_Corpus` (`CC-BY-4.0`) ships as two `347 MB` Arrow shards and returned HF Datasets Server `422/501`, so local `MIT` `BAREC-TB` literary prose `Test.txt` was used instead; `alielfilali01/Hindawi-Books-dataset` was skipped because it is `CC-BY-NC-4.0`. `KITAB-Bench` Markdown OCR ground-truth labels were fetched directly from `pdfs-eval/labels/` (`MIT`). `soliguide.fr/ar` returned `HTTP 403`, so a clearly labeled `SYNTHETIC_SIMULATION` volunteer guidance file was tested instead.)*

### Before vs. After 4 Surgical Stress-Test Fixes (`cargo test 13/13`, `0` Clippy Warnings)

| Corpus | License | Words | Time (after) | `L1 / L2 / L3` (after) | `OOV` | `GR` (before → after) | `OH.HAMZA.PROPER_NOUN` (before → after) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`arabic_stories_mawdoo3`** | `Apache-2.0` | `25,027` | `7.47 s` (`3,352 w/s`) | `415 / 123 / 14` | `82` | `10 → 10` | `40 → 40` |
| **`arabic_stories_qisasse`** | `Apache-2.0` | `25,012` | `14.05 s` (`1,781 w/s`) | `1,987 / 756 / 17` | `655` | `17 → 17` | `92 → 89` |
| **`cca_classic_stories_10`** | `Apache-2.0` | `8,474` | `4.10 s` (`2,065 w/s`) | `630 / 39 / 11` | `38` | `6 → 6` | **`6 → 1` (`-83.3%`)** |
| **`arabic_big_corpus`** *(Quran)* | `Apache-2.0` | `26,465` | `0.52 s` (`51,091 w/s`) | **`0 / 0 / 0`** | **`0`** | **`0 → 0`** | **`0 → 0`** |
| **`kitab_bench_md_12`** *(OCR MD)* | `MIT` | `5,365` | `2.09 s` (`2,573 w/s`) | `50 / 33 / 4` | `31` | `4 → 4` | `2 → 2` |
| **`barec_tb_lit_test`** *(Literature)* | `MIT` | `24,723` | `9.41 s` (`2,628 w/s`) | `41 / 110 / 18` | `104` | **`9 → 4` (`-55.6%`)** | **`8 → 5`** |
| **`volunteer_service_sim`** *(Sim)* | `SYNTHETIC` | `372` | `0.22 s` (`1,668 w/s`) | `10 / 3 / 2` | `0` | `2 → 2` | `2 → 2` |

### 4 Real Bugs Caught & Fixed (TDD: Positive + Negative Tests Added First)
1. **`OH.HAMZA.PROPER_NOUN` proclitic collision (`src/rules.rs`):** Flagged canonical Wikidata entities (`باريس → بإريس` ×5, `فاطِمَةُ → فأطمة`, `كاستر → كإستر`). Fixed by skipping words where `db.is_attested_wikidata_entity(&plain)` is already `true` (`-5/5` on `باريس`, `-1` `فاطمة`, `-1` `كاستر`, `-3` on `qisasse`; `Nahw-Passage` `3/3` retained!).
2. **`GR.NUM.3_10_GENITIVE` on compound numbers `11–19` (`src/grammar.rs`):** Flagged `خمسة عشر عامًا → عامٍ`, `أحد عشر ولدًا → ولدٍ`, and `إحدى عشرة بجعةً → بجعةٍ` (**`3/3` fixed** by reusing `!prev_is_11_99` + adding `strip_wf_prefix` on `tokens[i - 2]` for `وإحدى عشرة`).
3. **`GR.HAMZA.CASE_PRONOUN` overriding explicit author vocalization (`src/grammar.rs`):** Flagged `عَرَّفَ أَبْناءَها` and `وَعَلَّمَها أَبْناءَهُ` when relying on `Brain A` alone (`-2/2` fixed by respecting explicit harakat on `ء/ؤ/ئ`).
4. **Bogus `الـ` splits in `suggest_oov_fix` (`src/oov.rs`):** Produced `المجرود → الم جرود`, `الفايبر → الف ايبر`, `الأبصال → الأب صال`. Fixed by forbidding `left.starts_with("ال") && left.chars().count() <= 4` while preserving real splits (`ماسبق → ما سبق`, `نتحدثفي → نتحدث في`).

### Remaining Honest Known Limitations Observed
- Rare foreign loanword collision `باودر → بأودر` (`2×` in `barec_tb_lit_test`, because `باودر` is absent from `Wikidata` while `أودر` river has `sl=107`).
- Web-scraped corpora (`qisasse_com`, `mawdoo3_stories`) legitimately carry very high density of ASCII punctuation (`,`, `?`), space-before-punctuation, detached `و `, presentation forms (`ﺍﺣﻤﺪ`, `ﻷنه`), and Persian `ک/ی` homoglyphs (`کیف`, `یا`, `الجامعیة`, `فیلم`) — demonstrating genuine real-world cleanup value.
- `arabic_big_corpus` (`26,465` words) is unbracketed Quran text and triggered **`0` findings** at **`51,091 words/sec`**, confirming the `MAQAM` n-gram shield works cleanly at corpus scale.

### Regression Check After Fixes
- `cargo test`: **`13 passed; 0 failed`** | `cargo clippy --all-targets -- -D warnings`: **`0 warnings`**
- `Nahw-Passage.json`: **`TP=44, FP=7, FN=467, P=0.8627, R=0.0861, F0.5=0.3077`** (zero regression)
- `MAQAM` (`5,866` verses): **`0` bracketed `﴿...﴾` violations** (`54` Uthmani / `20` Imla'i unbracketed)
- Proper-noun hamza probe: **`0 / 28` canonical FPs**, **`16 / 24` (`66.7%`) bare-alef caught**

### 7.1 Dual-Brain Audit of Unvocalized `GR.HAMZA.CASE_PRONOUN` (`22` Real Sentences)

Audited every `GR.HAMZA.CASE_PRONOUN` finding from the stress test (`18` `brain_a_case` hits) plus all `4` `Nahw-Passage` hits against **`Brain B v2 Medium` (`INT8 ONNX`)**:

| Trigger Mode | Sample | Result | Design Action |
| :--- | :---: | :--- | :--- |
| **`explicit_prep` / `explicit_inna`** (`Nahw-Passage` pids `13, 22, 26, 92`) | `4` | **`4 / 4` (`100%`) true positives** (`Brain B` agrees at `0.9994–1.0000`) | Kept at **`L2`** (high-confidence rule) |
| **`brain_a_case` solo** (stress corpora, unvocalized) | `18` | **High FP rate solo** (`Brain A` misread overt subjects/objects like `عاد أصدقاؤه`, `شكرت أصدقاءها`, `يساق أبناؤه`, `فهب أبناؤه`, `أريد شراءه`, `تذكر لقاءها`) | Strictly kept at **`L3` (`style_advisory`) — NEVER auto-edited** |
| **`Brain A + Brain B Medium` consensus** | `18` | **`Brain B` blocked `10/14` `Brain A` FPs** (mostly at `0.889–0.9985` conf.) while keeping **`3/3` real genitive errors** (`حضور وزراءه`, `الملك ووزراءه`, `أهله ونساءه` at `0.909–0.9995`) | Auto Track Change requires **Dual-Brain agreement** (`export_track_changes_docx.py`) |

---

## 8. Full Official External Evaluation Suite (`docs/EVAL_PLAN.md` #1–#5 + Adversarial)

All Non-Commercial datasets (`QALB`, `ZAEBUC`) were downloaded strictly into gitignored `eval/datasets/gec_eval_nc/` for **evaluation only** (zero training leakage, zero test-split tuning). Every run used `lisan-mcp.exe --no-nc`.

### 8.1 Official Arabic GEC M2 Benchmarks (`eval/eval_gec_m2.py` — `173,000+` Words)

Updated after adding clean **DEV-ONLY** unambiguous rules in `rules/orthography.toml` (`38 → 39` rules: `ولاكن → ولكن` in `OM.ALEF.SILENT_EXTRA`, and `OH.HAMZA.QAT.UNAMBIGUOUS_DEV_CORE` with `20` non-ambiguous high-frequency tokens — zero test-split tuning; `OH.HAMZA.QAT.UNAMBIGUOUS_DEV_CORE` scored **`965 TP / 2 FP` (`99.79%`)** across all splits below):

| Benchmark Split | Mode | `TP` (`exact`) | `FP` | `FN` | Precision | Recall | **`F0.5`** | `FP / 1k` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`QALB-2014 dev`** (`1,017` sents / `49,859` w) | `L1_strict` | `1,802` (`1,602`) | `19` | `8,288` | **`0.9896`** | `0.1786` | **`0.5186`** | **`0.381`** |
| **`QALB-2014 dev`** | `L1_L2_full` | `3,794` (`2,556`) | `217` | `6,296` | **`0.9459`** | `0.3760` | **`0.7259`** | `4.352` |
| **`QALB-2014 test`** (`968` sents / `47,455` w) | `L1_strict` | `1,794` (`1,571`) | **`8`** | `7,764` | **`0.9956`** | `0.1877` | **`0.5350`** | **`0.169`** |
| **`QALB-2014 test`** | `L1_L2_full` | `3,635` (`2,442`) | `172` | `5,923` | **`0.9548`** | `0.3803` | **`0.7333`** | `3.624` |
| **`QALB-2015 L1 test`** (`920` sents / `45,241` w) | `L1_strict` | `1,720` (`1,528`) | **`12`** | `7,384` | **`0.9931`** | `0.1889` | **`0.5364`** | **`0.265`** |
| **`QALB-2015 L1 test`** | `L1_L2_full` | `3,580` (`2,586`) | `145` | `5,524` | **`0.9611`** | `0.3932` | **`0.7457`** | `3.205` |
| **`QALB-2015 L2 test`** (`158` sents / `20,497` w) | `L1_strict` | `598` (`439`) | `13` | `3,847` | **`0.9787`** | `0.1345` | **`0.4340`** | **`0.634`** |
| **`QALB-2015 L2 test`** | `L1_L2_full` | `994` (`571`) | `50` | `3,451` | **`0.9521`** | `0.2236` | **`0.5765`** | `2.439` |
| **`ZAEBUC dev` (`.nopnx.m2`)** (`4,951` w) | `L1_strict` | `351` (`281`) | **`0`** | `763` | **`1.0000`** | `0.3151` | **`0.6970`** | **`0.000`** |
| **`ZAEBUC dev` (`.nopnx.m2`)** | `L1_L2_full` | `521` (`372`) | **`4`** | `593` | **`0.9924`** | `0.4677` | **`0.8105`** | **`0.808`** |
| **`ZAEBUC test` (`.nopnx.m2`)** (`4,797` w) | `L1_strict` | `303` (`229`) | **`1`** | `867` | **`0.9967`** | `0.2590` | **`0.6350`** | **`0.208`** |
| **`ZAEBUC test` (`.nopnx.m2`)** | `L1_L2_full` | `462` (`311`) | **`3`** | `708` | **`0.9935`** | `0.3949` | **`0.7624`** | **`0.625`** |
| **`ZAEBUC test` (`.m2` with pre-tok pnx)** | `L1_L2_full` | `530` (`311`) | `222` | `820` | `0.7048` | `0.3926` | `0.6081` | `43.376` |

*Previous baseline (`38` rules, before `DEV-ONLY` additions):* `QALB-14 test` `L1_strict F0.5=0.4842` / `L1+L2 F0.5=0.7090` (`P=0.9513`); `QALB-15 L1 test` `L1_strict F0.5=0.4886` / `L1+L2 F0.5=0.7238` (`P=0.9588`); `QALB-15 L2 test` `L1+L2 F0.5=0.5641`; `ZAEBUC dev` `L1+L2 F0.5=0.7801`; `ZAEBUC test` `L1+L2 F0.5=0.7323`.

*Honest notes:*
- `L1_strict` **exceeds** the `ROADMAP.md` `≥ 98.5%` precision gate on `QALB-2014 dev/test`, `QALB-2015 L1-test`, and `ZAEBUC dev/test` (`98.96%–100.00%`, `0.000–0.381 FP / 1k`).
- `L1_L2_full` and `L1_L2_brain_b` produced identical scores because `GR.HAMZA.CASE_PRONOUN` (`brain_a_case`) is already isolated at `L3` (`style_advisory`).
- `zaebuc_test_pnx` (`43.376 FP/1k`) reflects pre-tokenized M2 punctuation spacing (`كلمة .`, `كلمة ،`), triggering `PC.SPACE_BEFORE_PUNCT` — which is why Arabic GEC papers report `.nopnx.m2`.
- Re-verified `Nahw-Passage.json` (`TP=44, FP=7, P=0.8627, F0.5=0.3077`), `MAQAM` (`0` bracketed violations), and `Nahw-MCQ` (`clean_gold=1,394/1,421 = 98.10%`) — **zero regressions**.

### 8.2 `Nahw-MCQ.csv` (`5,000` Questions, `78` Lessons — `Apache-2.0`, `eval/eval_nahw_mcq.py`)

- **Elapsed:** `23.14 s`
- **Fill-in-the-blank (`1,421` Qs):** `clean_gold = 1,394` (**`98.10%`**), `false_alarm_gold = 27` (`1.90%` — mostly morphological pattern names like `إفعال`, `فاعٍ`, `استفعل`, `مفعللون`, `يتفعلل`, spacing typos like `و نكسر`/`إلىضمير`, plus 1 genuine lexicon gap `مقوال`), `flagged_any_distractor = 64` (**`4.50%`**), `strict_eliminated_all3 = 1` (`0.07%`).
- **Conceptual (`3,579` Qs):** `morph_lexicon_grounded = 2,265` (**`63.29%`**).
- **Weakest 10 Fill-in-the-Blank Lessons (≥ 10 blank Qs, `0%–7.14%` distractor elimination):**
  1. `جزم الفعل المضارع للمرحلة الثانوية` (`0/17 = 0.0%`)
  2. `الاستثناء` (`0/14 = 0.0%`)
  3. `إعراب المثنى والجموع بأنواعها` (`0/12 = 0.0%`)
  4. `علامات إعراب الفاعل والمبتدأ والخبر` (`0/12 = 0.0%`)
  5. `توكيد الأفعال` (`0/12 = 0.0%`)
  6. `إعمال اسم الفاعل` (`0/11 = 0.0%`)
  7. `نصب الفعل المضارع للمرحلة الثانوية` (`0/10 = 0.0%`)
  8. `غير مصنف` (`48/1,028 = 4.67%`, `gold_fp = 20`)
  9. `المصادر` (`1/16 = 6.25%`)
  10. `التمييز` (`1/14 = 7.14%`)
  *(Top gold-FP lesson: `همزة القطع، وألف الوصل`, `2/10 = 20%` gold FP, `4/10 = 40%` distractor flagged.)*

### 8.3 Balanced 100-Sentence Unvocalized `GR.HAMZA.CASE_PRONOUN` Audit (`eval/eval_hamza_100.py`)

`34` nominative (`n`) / `33` accusative (`a`) / `33` genitive (`g`) — `49` corrupted + `51` clean negative controls:

| System | `TP / FP / FN / TN` | Precision | Recall | **`F0.5`** | Accuracy |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`Brain A v2` solo** | `24 / 13 / 17 / 46` | `0.6486` | `0.5854` | `0.6349` | `0.70` |
| **`Brain B v2 Medium` solo** | `32 / 5 / 15 / 48` | `0.8649` | **`0.6809`** | **`0.8205`** | **`0.80`** |
| **`Dual-Brain A + B Medium`** | **`24 / 1 / 24 / 51`** | **`0.9600`** | `0.5000` | `0.8108` | `0.75` |

*Key proof:* Dual-Brain agreement hit **`96.00%` Precision** with **`51 / 51` clean negative controls (0 false alarms!)**.

### 8.4 Layer 6 Diacritizer Showdown & Alignment Fix on `Misraj/SadeedDiac-25` (`eval/eval_tashkeel.py`)

**Initial `100`-sentence diagnostic (before alignment fix):** `catt_ed_int8` raw silently deleted digits (`464`, `(2 / 192)`), hyphens, parentheses, and punctuation on **`96/100` sentences** (`4.0%` preservation; our fail-closed guard caught all `96`).

**After adding `project_marks_onto_original` + length-sorted batching (`343` clean sentences out of `500`-row sample, `26,053` Arabic letters, `eval/tashkeel_sadeed_500_results.json`):**

| Model | Size | Preservation | Letter Match | **`DER`** | `DER (no case)` | **`WER`** | CPU `ms / sent` | Guards |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`tashkeel_nano_1p1m` (guarded)** | `4.8 MB` | **`100.0%`** (`343/343`) | — | `0.0351` (`3.51%`) | `0.0297` | `0.1089` | **`25.65 ms`** | `1` |
| **`catt_ed_int8` (raw)** | `26.7 MB` | `2.92%` (`333/343` dropped!) | — | `0.0203` *(10 sents)* | `0.0195` | `0.0621` | `2,069.37 ms` | — |
| **`catt_ed_int8` (projected + guarded)** | `26.7 MB` | **`100.0%`** (`343/343`) | **`100.0%`** | **`0.0137` (`1.37%`)** | **`0.0143`** | **`0.0478`** | `2,069.37 ms` | **`0`** |

*Engineering takeaway:* `project_marks_onto_original` aligns ONLY Arabic base letters onto the untouched original string, preserving **`100.0%`** of digits, parentheses, punctuation, spaces, and Latin text — dropping `catt_ed_int8`'s `DER` to **`1.37%`** (**`2.56×` lower** than `nano`) and `WER` to **`4.78%`** (**`2.28×` lower**). `tashkeel_nano_1p1m` remains **`81×` faster** on CPU (`25.65 ms` vs. `2,069 ms/sent`), making `nano` ideal for fast previews and `catt_ed_int8` (projected+guarded) ideal for high-accuracy offline review. Note that `SadeedDiac-25`'s first `500` rows are predominantly classical/formal prose (`Fadel_test.txt`-like), so literary novel case-ending accuracy should also be audited separately before removing the `L4` human-review flag.

### 8.5 Adversarial & Edge-Case Suite (`eval/test_adversarial.py` + `cargo test`)

- **`eval/test_adversarial.py`:** **`11 / 11 PASSED (`100%`)`** — kashida (`الــمــدرســه → المدرسة`), stacked/conflicting diacritics, hidden BiDi/zero-width marks (`'المانيا' → 'ألمانيا'`), mixed AR/EN + Markdown code fences + inline code + URLs + emails (`0` leaks), unbracketed Quran (Al-Fatiha + Al-Ikhlas, `0` L1/L2 findings), huge **`72.4 KB`** single paragraph (`0` panics, `0` FPs), empty/whitespace/lone-harakat/emoji-surrogate `UTF-16` offsets, and full synthetic **`Word Track Changes DOCX`** roundtrip (`PASSED` ZIP CRC + `<w:del>/<w:ins>` + Quran untouched).
- **`cargo test`:** **`15 passed; 0 failed`** (includes `fuzz_property_2500_malformed_unicode_strings_never_panic` in `src/normalize.rs` + CI-safe adversarial test in `src/spans.rs`; commit `7aa928c` `has_morph` guard preserved).
- **`cargo clippy --all-targets -- -D warnings`:** **`0` warnings**.

---

## 9. Pre-Release Quality & Reliability Audit (`eval/test_mcp_e2e.py`, `test_docx_complex.py`, `test_cleanroom.py`)

### 9.1 End-to-End MCP Protocol & Resource Audit (`eval/mcp_e2e_audit.json`, `--no-nc`, `rules=39`)

| Configuration | Stray `stdout` Lines | Tools Verified | Peak RSS RAM | Startup Latency |
| :--- | :---: | :---: | :---: | :---: |
| **`with_wikidata_no_nc`** (`pack_wikidata_ar.db`, `509 MB`, `1.74M` entities) | **`0`** | **`6 / 6`** | **`125.52 MB`** *(+`2.35 MB`)* | `472.7 ms` idle (`1,203.8 ms` loaded CPU) |
| **`without_wikidata_no_nc`** | **`0`** | **`6 / 6`** | **`123.17 MB`** | `442.3 ms` idle (`1,040.5 ms` loaded CPU) |

- Idle per-tool latency (`with_wikidata_no_nc`): `check_spelling 5.46 ms`, `check_style 2.65 ms`, `lookup_lexicon 5.92 ms`, `analyze_word 2.52–2.67 ms`, `explain_rule 0.47 ms`, `suggest_fixes 4.91 ms`.

### 9.2 Complex MS Word Track Changes Test (`eval/test_docx_complex.py`) & Clean-Room Audit (`eval/test_cleanroom.py`)

- **`eval/test_docx_complex.py`:** **`PASSED`** (`7` tracked revisions across split `<w:r>` runs `ال`+`مدرسه` and `لم `+`تنت`+`هي`, tables, headers, footnotes, mixed RTL/LTR `و API` preserved unmerged, Quran `﴿...﴾` untouched, ZIP CRC + XML + comment IDs verified). Caught & fixed a real OpenXML bug in `eval/export_track_changes_docx.py` where `_inject_annotations_into_para` previously dropped `<w:footnoteReference>` inside modified paragraphs!
- **`eval/test_cleanroom.py`:** **`PASSED`** — isolated temp directory containing only `pipeline/`, `rules/`, `schema/`, `tests/`: `python -m unittest` passed, `python -m pipeline.build_db` built a `159,744`-byte base DB (`39` rules, relative paths only), and live `lisan-mcp.exe --db data/lisan_core.db --no-nc` passed `3/3` pure JSON-RPC stdio roundtrips with `7` tools.

---

## 10. Local Knowledge Packs & `diacritize_text` Integration

- **New Zero-Pickle Gulf Pack:** `pipeline/build_gulf_pack.py` compiled `calima_glf_01` (`28.6 MB` zip, `CC-BY-4.0`) into **`data/packs/pack_gulf_dialect.db` (`1.87 MB`, `20,196` rows, `19,462` unique surfaces)**.
- **License Firewall Flags Verified (`eval/test_mcp_e2e.py`):**
  - `--commercial-strict`: attaches **`wikidata`, `geonames`, `camel_freq`, `conceptnet`, `gulf`, `wiktionary`**; blocks **`openiti_nc` (`CC-BY-NC-SA-4.0`)** & **`classical` (`GPL-3.0`)**. Peak RSS: **`125.90 MB`**, idle startup **`482.28 ms`**, **`0` stray `stdout` lines**, **`7/7` MCP tools** (added read-only `L4` **`diacritize_text`**).
  - `--commercial-strict --no-sa`: excludes ALL `CC-BY-SA-4.0` sidecars (`wiktionary`, `camel_freq`, `conceptnet`), keeping pure `core_permissive` (`wikidata`, `geonames`, `gulf`).
- **Dialect / Register Reclassification Verified (`L3` advisory, never suppresses missing `ألف فارقة`):**
  - `شلونك` / `مافيش` → **`DIALECT.REGISTER_DETECTED` (`L3`, `camel_freq_sa`)**
  - `وهالابتسامة` → **`DIALECT.GULF_FORM` (`L3`, `calima_glf_01`)**
  - `عاشو` / `اشترو` → preserved as **`OOV.UNKNOWN_WORD` (`L2`)** via trailing-`و` + `وا` guard!
- **Modern Arabic Prose Diacritization Audit (`eval/eval_tashkeel_modern.py`, `20` sentences with digits/URLs/Latin/Quran):**
  - Preservation: **`20/20` (`100%`)** for both `nano` (`fast`, **`14.12 ms/sent`**) and `catt_ed_int8` (`accurate`, `776.05 ms/sent`).
  - Inter-model agreement: **`96.90%`**. Special tokens (`2026`, `(2 / 15)`, `Rust`, URL, `﴿قُلْ هُوَ اللَّهُ أَحَدٌ﴾`): **`5/5` untouched**.
  - Honest qualitative note: `CATT` nailed `أَطْلَقَتِ` (vs. `nano` `أَطْلِقَتِ`), while `nano` nailed `صَبَاحٍ هَادِئٍ` tanween, `بِلُغَةِ Rust` idafa, and explicit hamza kasra `إِبْرَاهِيمُ إِلَى` — confirming `L4` review-only gating.
- **Full Regression Suite After Phase 1:**
  - **`Nahw-Passage.json`:** **`TP=44, FP=6, FN=467, P=0.8800 (+1.73%), R=0.0861, F0.5=0.3094 (+0.17%)`** (`مادمت` cleanly reclassified; `عاشو`/`اشترو` preserved!).
  - **`MAQAM` (`5,866` verses):** **`0` bracketed `﴿...﴾` violations** (`54` Uthmani / `20` Imla'i unbracketed).
  - **`cargo test`:** **`16/16`** | **`clippy -- -D warnings`:** **`0`** | **`pipeline unittest`:** **`9/9`** | **`test_adversarial.py`:** **`11/11`**.

---

## 11. Wave 2 (`arwiki PMI` + `FastText PCA-128d INT8`) + Layer 4 Expansion (`110` Rules)

- **Extracted Wave 2 `sharealike_pack` (isolated under `--no-sa`):**
  - `data/packs/pack_arwiki_pmi_sa.db` (`32.7 MB`, `CC-BY-SA-4.0`: `256,649` titles, `177,863` bigrams, `35,056` `verb_prep` PMI pairs) → `GR.VALENCY.ARWIKI_PMI_ADVISORY` (`L3`, strictly subordinate to Cairo/Damascus Academy overrides).
  - `data/models/fasttext_w2/fasttext_ar_150k_128d_int8.bin` (`21.5 MB`, `CC-BY-SA-3.0`: `150K` words, `LSFT` v1 zero-dep Rust reader `src/fasttext.rs`) → `STYLE.PARONYM_CONTEXT` (`L3`: `نفد/نفذ`, `حضر/حظر`, `ضل/ظل`).
- **Rule & Grammar Expansion (`39 → 110` TOML rules, automated hygiene audit: `0` dup IDs, `0` dup keys, real homographs excluded):**
  - Added `rules/hamza_and_morphology.toml` (`42`), `rules/hamza_extended_verbs_nouns.toml` (`19`), `rules/academy_style.toml` (`10`).
  - Added in `src/grammar.rs`: `GR.DIPTOTE.TANWEEN_ERROR`, `GR.EXCEPTION.ILLA_PLURAL_ACC`, `GR.ALIF_FARIQA.MISSING_PLURAL`, extended subjunctive particles (`حتى`, `لئلا`, `ألا`), and `strict_nom_sound_pl_or_dual` handling secondary `noun_prop` readings (`المشرفون`).

### Official GEC M2 Progression (`38` → `39` → **`110` Rules**, Zero Test-Split Tuning)

| Benchmark Split | Mode | `TP` (`exact`) | `FP` | Precision | Recall | **`F0.5`** | `FP / 1k` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`QALB-2014 dev`** (`49,859` w) | `L1_strict` | `2,692` (`2,393`) | `26` | **`0.9904`** | `0.2668` | **`0.6421`** | `0.521` |
| **`QALB-2014 dev`** | `L1_L2_full` | `4,063` (`2,946`) | **`190`** *(was `216`!)* | **`0.9553`** | `0.4027` | **`0.7496`** | `3.811` |
| **`QALB-2014 test`** (`47,455` w) | `L1_strict` | `2,690` (`2,385`) | `25` | **`0.9908`** | `0.2814` | **`0.6587`** | `0.527` |
| **`QALB-2014 test`** | `L1_L2_full` | `3,927` (`2,865`) | **`159`** *(was `172`!)* | **`0.9611`** | **`0.4109`** | **`0.7580`** | `3.351` |
| **`QALB-2015 L1 test`** (`45,241` w) | `L1_strict` | `2,647` (`2,391`) | `31` | **`0.9884`** | `0.2908` | **`0.6679`** | `0.685` |
| **`QALB-2015 L1 test`** | `L1_L2_full` | `3,961` (`3,013`) | `155` | **`0.9623`** | **`0.4351`** | **`0.7746`** | `3.426` |
| **`QALB-2015 L2 test`** (`20,497` w) | `L1_strict` | `730` (`542`) | `14` | **`0.9812`** | `0.1642` | **`0.4918`** | `0.683` |
| **`QALB-2015 L2 test`** | `L1_L2_full` | `1,076` (`638`) | `50` | **`0.9556`** | `0.2421` | **`0.6012`** | `2.439` |
| **`ZAEBUC dev` (`.nopnx.m2`)** (`4,951` w) | `L1_strict` | `456` (`375`) | **`0`** | **`1.0000`** | `0.4093` | **`0.7760`** | **`0.000`** |
| **`ZAEBUC dev` (`.nopnx.m2`)** | `L1_L2_full` | `564` (`410`) | **`4`** | **`0.9930`** | **`0.5063`** | **`0.8328`** | **`0.808`** |
| **`ZAEBUC test` (`.nopnx.m2`)** (`4,797` w) | `L1_strict` | `442` (`331`) | **`1`** | **`0.9977`** | `0.3778` | **`0.7512`** | **`0.208`** |
| **`ZAEBUC test` (`.nopnx.m2`)** | `L1_L2_full` | `546` (`373`) | **`2`** *(was `3`!)* | **`0.9964`** | **`0.4667`** | **`0.8120`** | **`0.417`** |

### Full Gate Verification (After Wave 2 + `110` Rules)
- **`Nahw-Passage.json`:** **`TP=48, FP=7, FN=463, P=0.8727, R=0.0939, F0.5=0.3283`** *(honest note: still below the long-term `≥ 40%` Recall target because remaining misses require full sentence dependency parsing; `FP: 73 يبتكرو → يبتكروا` is actually a cleaner fix than prior `OOV` `يبت كرو`!)*
- **`Nahw-MCQ.csv` (`5,000` Qs):** **`clean_gold = 1,394/1,421 (98.10%)`**, `false_alarm_gold = 27 (1.90%)` *(after moving `مسئولية`/`مسئوليات` to `CONS.HAMZA_DOUBLET_MIX`)*, **`flagged_any_distractor = 72` (`5.07%`, up from `64`)** (`GR.INNA.PLURAL_CASE` `2 → 8`!).
- **`MAQAM` (`5,866` verses):** **`0` bracketed `﴿...﴾` violations** (`53` Uthmani / `19` Imla'i unbracketed).
- **MCP Footprint:** `--commercial-strict` **`Peak RSS = 160.96 MB`**, `startup = 828.06 ms`, `0` stray `stdout` (`--no-sa` **`129.34 MB`**, `fasttext_vocab = 0`).
- **Tests:** `cargo test` **`17/17`** | `clippy` **`0`** | `pipeline unittest` **`9/9`** | `test_mcp_e2e.py` **`PASSED`** | `test_cleanroom.py` **`PASSED`** | `test_docx_complex.py` **`PASSED`** | `test_adversarial.py` **`11/11`**.

---

## 11. Layers 4–7 Full Completion (`v0.4.0` — `153` Rules, `8` MCP Tools, Quranic Nahw Probe & Hybrid Heritage RAG)

### 11.1 Quranic Imla'i Grammar False-Positive Probe (`eval/eval_quran_nahw_probe.py`)
Audited all **`5,866` Imla'i verses (`76,246` words)** from `MAQAM Q_All_imlaay.csv` (`CC-BY-4.0`) with `protect_quran_and_poetry=False` strictly inside the test probe:
- **Before fixes:** `50` `GR.*` hits (`0.6558 / 1k` words)
- **After fixes (`-72%`!):** **`14` `GR.*` hits (`0.1836 / 1k` words)** — `GR.FIVE_NOUNS.CASE: 5→0`, `GR.EXCEPTION.ILLA_PLURAL_ACC: 2→0`, `GR.HAMZA.CASE_PRONOUN: 1→0`, `GR.SUBJUNCTIVE.AFAL_KHAMSA: 24→6`, `GR.JUSSIVE.AFAL_KHAMSA: 13→4`, `GR.INNA.PLURAL_CASE: 3→2`, `GR.JUSSIVE.DEFECTIVE: 2→1`.
- Remaining `14` hits are rare classical/Quranic phenomena (unvocalized interrogative `لِمَ`, elided 1sg `ياء المتكلم`, light `إِنْ`/`لَكِنْ`, Q20:13 `لِمَا يُوحَى`). Production proofreading shields Quranic text **100%**.

### 11.2 Official GEC M2 Benchmarks (`153` Audited Rules, Zero Test-Split Tuning)

| Benchmark Split | Mode | `TP` (`exact`) | `FP` | Precision | Recall | **`F0.5`** | `FP / 1k` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`QALB-2014 dev`** (`49,859` w) | `L1_strict` | `2,758` (`2,452`) | `27` | **`0.9903`** | `0.2733` | **`0.6496`** | `0.542` |
| **`QALB-2014 dev`** | `L1_L2_full` | `4,122` (`3,001`) | `189` | **`0.9562`** | **`0.4085`** | **`0.7540`** | `3.791` |
| **`QALB-2014 test`** (`47,455` w) | `L1_strict` | `2,762` (`2,447`) | **`25`** | **`0.9910`** | **`0.2890`** | **`0.6670`** | **`0.527`** |
| **`QALB-2014 test`** | `L1_L2_full` | `3,981` (`2,917`) | `160` | **`0.9614`** | **`0.4165`** | **`0.7620`** | `3.372` |
| **`QALB-2015 L1 test`** (`45,241` w) | `L1_strict` | `2,730` (`2,468`) | `33` | **`0.9881`** | **`0.2999`** | **`0.6772`** | `0.729` |
| **`QALB-2015 L1 test`** | `L1_L2_full` | `4,026` (`3,079`) | `157` | **`0.9625`** | **`0.4422`** | **`0.7791`** | `3.470` |
| **`QALB-2015 L2 test`** (`20,497` w) | `L1_strict` | `735` (`545`) | `15` | **`0.9800`** | `0.1654` | **`0.4936`** | `0.732` |
| **`QALB-2015 L2 test`** | `L1_L2_full` | `1,078` (`640`) | `51` | **`0.9548`** | `0.2425` | **`0.6015`** | `2.488` |
| **`ZAEBUC dev` (`.nopnx.m2`)** (`4,951` w) | `L1_strict` | `463` (`382`) | `1` | **`0.9978`** | `0.4156` | **`0.7795`** | `0.202` |
| **`ZAEBUC dev` (`.nopnx.m2`)** | `L1_L2_full` | `570` (`416`) | `5` | **`0.9913`** | **`0.5117`** | **`0.8348`** | `1.010` |
| **`ZAEBUC test` (`.nopnx.m2`)** (`4,797` w) | `L1_strict` | `456` (`345`) | **`1`** | **`0.9978`** | `0.3897` | **`0.7605`** | **`0.208`** |
| **`ZAEBUC test` (`.nopnx.m2`)** | `L1_L2_full` | `560` (`387`) | **`2`** | **`0.9964`** | **`0.4786`** | **`0.8192`** | **`0.417`** |

### 11.3 `Nahw-Passage`, `Nahw-MCQ`, Layer 6 Iʿrāb & Layer 7 RAG
- **`Nahw-Passage.json`:** **`TP=52, FP=8, FN=459, P=0.8667, R=0.1018, F0.5=0.3462`** *(up from `TP=48, F0.5=0.3283`)*.
  *(Honest note: reaching `R ≥ 40%` on `Nahw-Passage` requires full syntactic dependency parsing / edit-tagger beyond local clause rules.)*
- **`Nahw-MCQ.csv` (`5,000` Qs):** **`clean_gold = 1,392/1,421 (97.96%)`**, **`flagged_any_distractor = 82` (`5.77%`, up from `72`)** — new rules caught `GR.TAWKID.KILA_CASE` (`9×`) and `GR.KANA.PLURAL_DUAL_PRED` (`5×`), with `2` honest `GR.TAWKID.KILA_CASE` gold FPs logged.
- **Layer 6 Iʿrāb Ending Accuracy (`eval/eval_tashkeel_iirab.py`, `120` vocalized `tanzil_diac_imlaay` verses, `CC-BY-4.0`):**
  - `fast_nano`: **`100.0%` preservation**, **`DER = 7.40%`**, **`iʿrāb ending acc = 87.31%`** (`40.2 ms/verse`)
  - `accurate_catt_projected`: **`100.0%` preservation**, **`DER = 4.92%`**, **`iʿrāb ending acc = 90.83%`**
  - `ambiguity_only` (selective book mode): **`100.0%` preservation**, vocalizes **`29.78%`** (`402 / 1,350` ambiguous homographs)
- **Layer 7 Hybrid Heritage RAG (`eval/eval_l7_rag.py`, `pack_heritage_core.db` `6.45 MB` = `153` rules + `5,866` vocalized `tanzil_diac_imlaay` verses):**
  - `commercial_strict`: **`Recall@5 = 0.8000`**, **`MRR = 0.7500`**, **`fabricated = 0`**, **`NC = 0`**, **`GPL = 0`**, **`SA = 0`**, **`explain_linked = True`** (`1.07s`)
  - `commercial_strict_no_sa`: **`Recall@5 = 0.8000`**, **`MRR = 0.7500`**, **`fabricated = 0`**, **`NC = 0`**, **`GPL = 0`**, **`SA = 0`**, **`explain_linked = True`** (`0.57s`)
- **Full Gate Status:** `cargo test --locked` **`20/20`** | `cargo clippy --all-targets --locked -- -D warnings` **`0` warnings** | `pipeline unittest` **`11/11 OK`** | `test_mcp_e2e.py` **`PASSED` (`8/8` tools, `Peak RSS = 165.55 MB`, `0` stray `stdout`)** | `test_cleanroom.py` **`PASSED`** | `test_docx_complex.py` **`PASSED`** | `test_adversarial.py` **`11/11 PASSED`**.
- **SHA-256 Lock:** `python -m pipeline.fetch_packs --write-manifest` locked **`15` installed packs** in `data/packs_sha256.json`.
