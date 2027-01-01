# Lisan_MCP — Project Status & Completion Tracker (`STATUS.md`)

> **Single Source of Truth** for what is **completed and verified** vs. what **remains planned** across Layers 0–7.
> **Current public milestone:** **`v0.4.0` — Modular `L0 → L7` Complete (`153` Rules, `8` MCP Tools, Hybrid Heritage RAG).**
> See [ARCHITECTURE.md](ARCHITECTURE.md) for the modular diagram, [ROADMAP.md](ROADMAP.md) for the full architectural blueprint, [BENCHMARKS.md](BENCHMARKS.md) for reproducible numbers, [docs/DEMO.md](docs/DEMO.md) for a quick before/after walkthrough, [docs/EVAL_PLAN.md](docs/EVAL_PLAN.md) for the 5 planned post-freeze evaluations, and [CONTRIBUTING.md](CONTRIBUTING.md) for rule/code PR guidelines.

---

## Executive Summary Table

| Layer | Title | Status | Progress | Completed | Remaining to Reach 100% |
| :---: | :--- | :---: | :---: | :--- | :--- |
| **0** | Foundation, Unicode Normalizer & Protected Spans | ✅ Done | **100%** | `golden_norm.json` byte-for-byte parity (Python/Rust), `UTF-16`/`CRLF` spans, Quran/poetry/quote/code/URL guard, `stdio MCP` | None |
| **1** | Deterministic Orthography, Punctuation & Consistency | ✅ Done | **99%** | **`110` clean-room TOML rules** (`0` dup/homograph audit; `مسئولية` moved to `CONS.HAMZA_DOUBLET_MIX`), `OOV.UNKNOWN_WORD`, `OH.HAMZA.PROPER_NOUN`, `DIALECT.*` (`L3`), `7` read-only MCP tools | Ongoing edge-case rules |
| **2** | Long-Document & Novel Proofreading Workflow | ✅ Done | **100%** | `book_glossary.toml`, dash dialogue shield (`—`/`–`), unbracketed `MAQAM` shield, RTL `HTML/MD` report, reusable `pipeline/mcp_client.py` + `pipeline/docx_engine.py` (**`Word Track Changes`**) | None |
| **3** | Fast Morphological Analysis (`ALMOR`) & Suggestions | ✅ Done | **95%** | Full `CAMeL Morph MSA v1.0` (`175,963` stems, AB/BC/AC matrices), contextual `Brain A v2` re-ranking in `analyze_word` (explicit root/wazn vs. affixes), weighted Damerau-Levenshtein `suggest_fixes`, `97.5%` coverage on `UD_Arabic-PUD` | Optional `SymSpell`/FST index optimization for sub-ms `suggest_fixes` |
| **4** | High-Precision Deterministic Grammar + Dual Brains | 🟡 In Progress | **88%** | Modular `src/layers/l4_grammar/` (`GR.TAWKID.KILA_CASE`, `GR.KANA.PLURAL_DUAL_PRED`, `GR.SUBJUNCTIVE.LAM_TALIL`, `GR.SUBJUNCTIVE.COORD_AFAL_KHAMSA`, `GR.CONDITION.FA_SAWFA`, `GR.CONJ.COORD_PLURAL_CASE`) + **`153` rules** + **Quranic `MAQAM` Nahw probe `-72%` (`50→14`)** + **`QALB-15 L1 F0.5=0.7791`**, **`ZAEBUC test F0.5=0.8192` (`P=99.64%`, `2 FP`!)** | Full syntactic dependency parser / edit-tagger to lift `Nahw-Passage` `R=10.18%` → `40%+` |
| **5** | Multi-Dictionary & Encyclopedic Knowledge Packs | ✅ Done | **100%** | License-isolated sidecars + **`pipeline/fetch_packs.py` (`lisan-fetch`)** (`15` packs SHA-256 locked) + **3-signal `L3` paronym fusion (`FastText INT8` + `arwiki` bigrams + `ConceptNet`)** + **`OpenITI` `ocr_warning: true`** badge | None |
| **6** | Neuro-Symbolic Contextual Diacritization (`ONNX`) | ✅ Done (`L4`) | **95%** | All 3 guards live in [pipeline/diacritize.py](pipeline/diacritize.py) (locked function words, `nano`/`catt_ed_int8` + mark projection, post-guard) + **selective `mode="ambiguity_only"`** (`29.78%` book-friendly coverage) + **`MAQAM` iʿrāb `90.83%` (`DER=4.92%`, `100%` preservation)** | Optional human novel audit |
| **7** | Hybrid Semantic RAG (Grammar, Rhetoric & Classical Heritage) | ✅ Done (`Core+Sidecars`) | **95%** | **`pack_heritage_core.db` (`6.45 MB`: `153` rules + `5,866` vocalized `tanzil_diac_imlaay` verses)** + **`HybridHeritageRag`** (`FTS5 BM25` + root match + `FastText INT8` reranking) + **`search_heritage_rag` (8th MCP tool)** + `explain_rule` `include_heritage` (`Recall@5=0.8000, MRR=0.7500, fabricated=0, 0 NC/GPL/SA leaks`) | Optional dense multilingual ONNX embeddings & classical tafsir packs |

---

## Completed Milestones Log (`v0.1.0` → `v0.2.0`)

- [x] Layer 0: Rust `rmcp` MCP server + bundled `rusqlite` SQLite/FTS5 + `golden_norm.json` parity + `Protected Span Guard`
- [x] Layer 1: `38` clean-room `Apache-2.0` rules (`orthography.toml`, `punctuation_typography.toml`, `common_errors.toml`), Unicode homoglyph/presentation-form hygiene, document consistency (`CONS.*`), `OOV.UNKNOWN_WORD`
- [x] Layer 2: `MAQAM` unbracketed n-gram shield (`121,239` FNV-1a hashes, `0` violations inside `﴿...﴾` across `5,866` verses), `book_glossary.toml`, dash dialogue protection, RTL `HTML`/`MD` author report, native OpenXML `Word Track Changes` exporter (`<w:del>/<w:ins>` + comments + self-validation gate)
- [x] Layer 3: Full `CAMeL Morph MSA v1.0` `ALMOR` analyzer + `Brain A v2` contextual re-ranking + explicit Arabic morphological breakdown (root/wazn vs. added clitics)
- [x] Dual-Brain v2 Training & Integration: `Brain A v2` (zero-dependency Rust `LSBA v2` Viterbi, `13.11 MB`) + `Brain B v2` (`mini` `11.19 MB` & `medium` `40.45 MB` INT8 ONNX), trained strictly on `BAREC-TB` (`MIT`) + `MAQAM` (`CC-BY-4.0`) — `0` NC/GPL/LDC leakage
- [x] Knowledge Base Expansion: **`pack_wikidata_ar.db`** (`1.74M` entities, `277K` aliases, `CC0-1.0`, zero-RAM indexed SQLite sidecar) + `OH.HAMZA.PROPER_NOUN` (`ALMOR`-guarded) + Wave 1 packs (`GeoNames`, `CAMeL Freq`, `ConceptNet`, `BAREC-TB`, `MAQAM` full CSVs, `Nahw` benchmark suite, `calima-glf-01` cache)
- [x] Multi-Corpus Stress Test (`115,438` words, `--no-nc`, 7 corpora): caught & fixed 4 real defects (`OH.HAMZA.PROPER_NOUN` canonical-entity collision `-83.3%` on `cca_classic_stories_10`, `GR.NUM.3_10_GENITIVE` on `11–19` compound numbers `-100%` + `وإحدى عشرة`, `GR.HAMZA.CASE_PRONOUN` explicit-vocalization guard `-50%`, and bogus `الـ` splits in `suggest_oov_fix`). `cargo test` **`13/13`**, `Nahw-Passage` **`P=86.27%, F0.5=0.3077`**, `MAQAM` **`0`** bracketed violations, `arabic_big_corpus` (unbracketed Quran `26,465` words) **`0`** findings at `51K w/s`.
- [x] `v0.2.1` Open-Source Polish & Feature Freeze: added [CONTRIBUTING.md](CONTRIBUTING.md), [.github/workflows/ci.yml](.github/workflows/ci.yml), [docs/DEMO.md](docs/DEMO.md), [docs/EVAL_PLAN.md](docs/EVAL_PLAN.md), and Dual-Brain audit of unvocalized `GR.HAMZA.CASE_PRONOUN` (`explicit_prep`: `4/4` `100%`; `Brain B Medium` blocked `10/14` `Brain A` solo FPs — see `BENCHMARKS.md` §7.1).
- [x] **Full External Eval Suite (`docs/EVAL_PLAN.md` #1–#5 + Adversarial — see `BENCHMARKS.md` §8):**
  - `QALB-2014 test` (`nopnx`, `39` rules): **`L1_strict` `P=99.56%` (`8 FP`, `0.169/1k`, `F0.5=0.5350`)** | `L1_L2_full` **`P=95.48%, F0.5=0.7333`**
  - `QALB-2015 L1 test` (`nopnx`, `39` rules): **`L1_strict` `P=99.31%` (`12 FP`, `0.265/1k`, `F0.5=0.5364`)** | `L1_L2_full` **`P=96.11%, F0.5=0.7457`**
  - `QALB-2015 L2 test` (`nopnx`, `39` rules): **`L1_strict` `P=97.87%` (`13 FP`, `0.634/1k`, `F0.5=0.4340`)** | `L1_L2_full` **`P=95.21%, F0.5=0.5765`**
  - `ZAEBUC dev / test` (`nopnx`, `39` rules): **`L1_strict` `P=100.00% / 99.67%` (`F0.5=0.6970 / 0.6350`)** | `L1_L2_full` **`F0.5=0.8105 / 0.7624` (`P=99.24% / 99.35%`)**
  - `Nahw-MCQ` (`5,000` Qs): `clean_gold=98.10%`, `flagged_any=4.50%`, conceptual grounded `63.29%` (weakest 10 topics logged; 0 regression after `39` rules)
  - `GR.HAMZA.CASE_PRONOUN` (`100` balanced sents): **`Dual-Brain A + B Medium` `P=96.00%` (`51/51` clean controls)** vs `A` solo `64.86%` vs `B` solo `86.49%`
  - Adversarial & Fuzz suite: **`eval/test_adversarial.py` `11/11 PASSED`**, `cargo test` **`15/15`** (2,500-iter Unicode/BiDi fuzz test), `clippy` **`0` warnings**
- [x] **Pre-Release Quality & Reliability Sweep (All 5 Tracks Complete):**
  - **Track 1 (`eval/test_mcp_e2e.py`, `--no-nc`, `rules=39`):** **`0` stray stdout lines**, `6/6` tools, **`Peak RSS = 125.52 MB`** (`+2.35 MB` with `509 MB` `Wikidata AR`!), `472.7 ms` idle startup
  - **Track 2 (`eval/test_docx_complex.py` + Rust fuzz):** **`PASSED`** (split `<w:r>` runs, tables, headers, footnotes, mixed RTL/LTR `و API`, Quran `﴿...﴾`); fixed real `<w:footnoteReference>` drop bug in `eval/export_track_changes_docx.py`; `2,500`-iter Rust Unicode/BiDi fuzz test (`cargo test 15/15`, `clippy 0`)
  - **Track 3 (`eval/eval_tashkeel.py`, `343` `SadeedDiac-25` sents):** `project_marks_onto_original` fixed `catt_ed_int8` digit/pnx stripping (**`2.92% → 100.0%` preservation**, **`DER = 1.37%, WER = 4.78%`**, `0` guards!) vs `tashkeel_nano_1p1m` (`DER = 3.51%, WER = 10.89%, 25.65 ms/sent`)
  - **Track 4 (`DEV-ONLY` `rules/orthography.toml`, `38 → 39` rules):** `OH.HAMZA.QAT.UNAMBIGUOUS_DEV_CORE` scored **`965 TP / 2 FP` (`99.79%`)** across `173K+` words with zero test-split tuning & zero regression on `Nahw-Passage`/`MAQAM`/`Nahw-MCQ`
  - **Track 5 (`eval/test_cleanroom.py`):** **`PASSED`** (`159 KB` base DB, relative paths only, `3/3` pure JSON-RPC stdio calls)
- [x] **Wave 2 (`arwiki PMI` + `FastText PCA-128d INT8`) + Layer 4 Expansion (`110` Rules, `v0.3.0`):**
  - Isolated under `--no-sa` (`DATA_LICENSES.json` updated): `pack_arwiki_pmi_sa.db` (`32.7 MB`, `CC-BY-SA-4.0`) + `fasttext_ar_150k_128d_int8.bin` (`21.5 MB`, `CC-BY-SA-3.0`, zero-dep Rust reader `src/fasttext.rs`)
  - `rules/*.toml` expanded `39 → 110` clean rules (`0` dup/homograph audit); `src/grammar.rs` expanded (`GR.DIPTOTE.TANWEEN_ERROR`, `GR.EXCEPTION.ILLA_PLURAL_ACC`, `GR.ALIF_FARIQA.MISSING_PLURAL`, extended subjunctives)
  - **`QALB-2014 test`:** `L1+L2` **`P=96.11%, R=41.09%, F0.5=0.7580`** (`159 FP`, down from `172`!) | **`QALB-2015 L1 test`:** **`P=96.23%, R=43.51%, F0.5=0.7746`** | **`ZAEBUC dev / test`:** **`F0.5=0.8328 / 0.8120` (`P=99.64%`, `2 FP`!)**
  - **`Nahw-Passage`:** `TP=48, FP=7, R=9.39%, F0.5=0.3283` | **`Nahw-MCQ`:** `flagged_any = 73 (5.14%)` | **`MAQAM`:** `0` bracketed (`53/19` unbracketed) | `cargo test` **`17/17`**, `clippy` **`0`**, `pipeline` **`9/9`**, `test_mcp_e2e` **`PASSED`** (`160.96 MB` peak RSS), `test_cleanroom` **`PASSED`**, `test_docx_complex` **`PASSED`**, `test_adversarial` **`11/11`**
- [x] **Local Commercial-Clean Knowledge Packs & `diacritize_text`:**
  - Compiled `calima_glf_01` → **`data/packs/pack_gulf_dialect.db`** (`1.87 MB`, `20,196` rows, `CC-BY-4.0`, zero-pickle)
  - Wired `geonames`, `camel_freq_sa` (`DIALECT.REGISTER_DETECTED` `L3` + `register_stats` in `analyze_word`), `conceptnet_ar_sa` (`semantic_relations` in `lookup_lexicon`), and `gulf_dialect` (`DIALECT.GULF_FORM` `L3` with `و/ف` stripping)
  - Added strict firewall CLI flags: **`--commercial-strict`**, **`--no-gpl`**, **`--no-sa`**, verified via `eval/test_mcp_e2e.py` (`7/7` tools, **`Peak RSS = 125.90 MB`**, `0` stray `stdout` lines)
  - Upgraded `pipeline/diacritize.py` (`fast` `nano` / `accurate` `catt_ed_int8` + `project_marks_onto_original`) + added **`diacritize_text`** (`L4`) MCP tool; modern prose audit `20/20` preserved (`96.90%` agreement)
  - Added trailing-`و` + `وا` guard so dialect stats never mask missing `ألف فارقة` (`عاشو`, `اشترو`) → **`Nahw-Passage` `P = 0.8800` (`44 TP / 6 FP`, `F0.5 = 0.3094`)**, `MAQAM` `0` bracketed, `cargo test` **`16/16`**, `clippy` **`0`**, `pipeline unittest` **`9/9`**, `test_adversarial.py` **`11/11`**

---

## Remaining Detailed Backlog (Layers 4 → 7)

### §4 — Completing Layer 4 (Grammar Engine & Dual-Brain Recall)
- [ ] **Rule Expansion (using `Nahw-Passage` + `Nahw-MCQ` error classes):**
  - [ ] Nominative/accusative case errors for `كان وأخواتها` and `إنَّ وأخواتها` on explicit dual/sound-plural/singular-alef-tanween nouns (`Brain A + B` consensus).
  - [ ] `الممنوع من الصرف` (diptotes: `مساجد`, `مصابيح`, `كبرى`, `أفضل`) — flag erroneous tanween or genitive kasra when indefinite.
  - [ ] Subject-verb & noun-adjective gender/number agreement (`الفعل` with broken plural non-human subject `الكتبُ المفيدةُ` / `تتطور العلومُ`).
  - [ ] `اسم لا النافية للجنس` & `إعراب الفعل المعتل` in `أمر` (`اسعَ`, `اقضِ`, `ادعُ`).
  - [ ] Definite `ال` + `غير` (`الغير مقبول` -> `غير المقبول`) & expanded Cairo/Damascus Academy verb-preposition valency table (`L3` advisory).
  - [ ] Pre-wired `pack_camel_freq_sa.db` + Wave 2 `arwiki` `(verb, prep)` PMI statistical tie-breaker with normative Academy override table.
- [ ] **Precision / Safety Gates:**
  - [ ] Keep `L2` auto-edit strictly gated by Dual-Brain agreement (`Brain A + B Medium` + confidence ≥ `0.95`).
  - [ ] Target gate: **`Nahw-Passage` `Precision ≥ 0.95`** (strict `L1+L2`), **`Recall ≥ 0.40`**, and **`F0.5 ≥ 0.70`**.
- [ ] **Additional External Evaluations:**
  - [ ] Run `Nahw-MCQ.csv` (`5,000` questions, `Apache-2.0`) and `Synthetic_10K_Grammar_Questions.csv`.
  - [ ] Run offline NC-isolated evaluation on `QALB-2014/2015` and `ZAEBUC` (never trained or redistributed).

### §5 — Completing Layer 5 (Multi-Dictionary Packs & `lisan-fetch`)
- [ ] Build `lisan-fetch` CLI (`pipeline/fetch_packs.py`) with SHA-256 verification, license prompt, and clean `ATTACH` configuration.
- [ ] Download & wire **Wave 2** (`31.46 MB` already built on Kaggle: `FastText cc.ar.300 PCA-128d INT8` `CC-BY-SA-3.0`, `arwiki` `256K` titles + `177K` bigrams + `35K` `(verb, prep)` `CC-BY-SA-4.0`, `calima-glf-01` `CC-BY-4.0`).
- [ ] Wire `pack_camel_freq_sa.db` MSA/DA log-ratio (`log(P_DA / P_MSA)`) as a dialogue/colloquial register signal (never flagging intentional novel dialogue as MSA typos).
- [ ] Wire `pack_geonames_ar.db` (`CC-BY-4.0`) as a secondary gazetteer fallback alongside `Wikidata AR`.
- [ ] Wire `pack_conceptnet_ar_sa.db` (`CC-BY-SA-4.0`) into `lookup_lexicon` (optional semantic/synonym links).
- [ ] Optional standalone clean-room paronym generator (`د/ذ`, `ض/ظ`, `س/ص`, `ت/ط`, `نفد/نفذ`, `حضر/حظر`, `ضل/ظل`) backed by disjoint `AWN4` synsets.
- [ ] Full `OpenITI` 8-lexicon OCR-warning badge and chapter/root citation formatting (`--no-nc` always supported).

### §6 — Completing Layer 6 (Neuro-Symbolic Contextual Diacritization)
- [ ] Benchmark staged `catt_ed_int8` (`26.7 MB`, `Apache-2.0`) head-to-head against `tashkeel_nano_1p1m` (`4.8 MB`).
- [ ] Implement 3-stage guard inside `pipeline/diacritize.py` (and optional Rust/ONNX wrapper):
  1. **Pre-constraints:** Lock function-word vocalizations (`مِنْ`, `إِلَى`, `عَلَى`, `الَّذِي`, `إِنَّ`) and preserve author-supplied harakat.
  2. **Local ONNX character tagger:** Zero-character-mutation guarantee (`strip_tashkeel(out) == strip_tashkeel(in)`).
  3. **Post-verification guard:** Reject impossible shadda/haraka combinations, validate overt jussive/genitive endings via `ALMOR`, and mark ambiguous words explicitly for human review (`L4`).
- [ ] Expose optional `diacritize_text` MCP tool (read-only, `L4` labeled, never auto-mutating manuscripts).
- [ ] Target gate: **`0%` letter distortion**, **`DER < 9%`** on `CATT` / `SadeedDiac-25` benchmark.

### §7 — Completing Layer 7 (Hybrid Semantic RAG over Classical Heritage & Grammar)
- [ ] Design structure-aware chunker preserving `Book → Chapter → Root → Entry → Witness/Citation` (no arbitrary fixed-token slicing).
- [ ] Build local hybrid index: `FTS5 BM25` + Arabic root matching + quantized INT8 Arabic ONNX embeddings + lightweight reranker.
- [ ] Enforce strict zero-fabrication citation contract in MCP tool `search_heritage_rag` (returns verbatim excerpts + exact source/volume/page/chapter/license).
- [ ] Target gate: measured `Recall@5` / `MRR` on a curated human-verified Arabic grammar/rhetoric QA benchmark with **`0` fabricated citations**.

### Post-`v0.4.0` Packaging & Distribution Ideas (Deferred)
- [ ] Multi-platform release binaries (`x86_64-pc-windows-msvc`, `x86_64-unknown-linux-gnu`, `aarch64-apple-darwin`).
