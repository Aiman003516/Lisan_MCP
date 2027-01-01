# Lisan_MCP

[![CI](https://github.com/Aiman003516/Lisan_MCP/actions/workflows/ci.yml/badge.svg)](https://github.com/Aiman003516/Lisan_MCP/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Rust](https://img.shields.io/badge/Rust-20%20tests%20%7C%200%20clippy%20warnings-orange.svg)](.github/workflows/ci.yml)
[![Adversarial](https://img.shields.io/badge/Adversarial%20Suite-11%2F11%20PASSED-brightgreen.svg)](eval/test_adversarial.py)

An offline, deterministic, license-firewalled **Arabic Verification MCP Server** (Rust `rmcp` + bundled `SQLite/FTS5` + `ALMOR` morphology + Dual-Brain `Brain A/B v2` + `Wikidata AR` + Wave 2 `FastText INT8`/`arwiki PMI` + optional Layer 6 `ONNX` diacritizer) and **AI Agent Skill** (`SKILL.md`). Built to prevent LLM hallucinations in Arabic orthography, grammar, morphology, punctuation, and lexicon lookup — and to proofread full-length Arabic books and novels with native **Word Track Changes** export.

> **Current Release (`v0.4.0` — Modular `L0 → L7` Complete + Hybrid Heritage RAG):** **`153` audited clean-room TOML rules**, **8 read-only MCP tools** (including `diacritize_text` with `ambiguity_only` mode and `search_heritage_rag` with `0` fabricated citations), **`pipeline/fetch_packs.py` (`lisan-fetch`)**, **Quranic `MAQAM` Nahw probe** (`-72%` false alarms), and **strict SPDX license isolation**.

### Documentation & Verification Hub

| What to Inspect | Direct Link |
| :--- | :--- |
| **10-Second Before / After Walkthrough** | [docs/DEMO.md](docs/DEMO.md) — synthetic manuscript example + Word Track Changes flow |
| **Full Reproducible Benchmark Report** | [BENCHMARKS.md](BENCHMARKS.md) — `QALB-14/15`, `ZAEBUC`, `Nahw-MCQ`, `MAQAM`, `SadeedDiac-25`, `115K`-word stress test & `11/11` adversarial tests |
| **Modular Architecture Diagram** | [ARCHITECTURE.md](ARCHITECTURE.md) — `L0 → L7` `LayerPipeline`, `db/` firewall & `pipeline/` package boundary |
| **Implementation Status & Roadmap** | [STATUS.md](STATUS.md) · [ROADMAP.md](ROADMAP.md) · [docs/EVAL_PLAN.md](docs/EVAL_PLAN.md) |
| **Contributor Guide (No Rust Needed)** | [CONTRIBUTING.md](CONTRIBUTING.md) — add deterministic `rules/*.toml` checks in 5 minutes |
| **Commercial License Firewall** | [DATA_LICENSES.json](DATA_LICENSES.json) — strict SPDX separation (`--no-nc` commercial-safe mode) |

---

## Highlights & Key Guarantees
- **100% Offline & Private:** Zero cloud APIs, zero telemetry, zero document logging.
- **Anti-Hallucination & Strict Abstention:** Deterministic rules and morphology return exact citations; ambiguous neural suggestions never auto-edit text silently.
- **Protected Spans Shield:** Quranic verses (`﴿...﴾` + `121,239` `MAQAM` n-gram hashes for *unbracketed* quotes), poetry lines, direct quotes (`«...»` / `"..."`), dash dialogue (`—`), fenced/inline code, URLs, and emails are strictly read-only.
- **Full `ALMOR` Morphology + Dual-Brain Disambiguation:**
  - Zero-dependency Rust Viterbi tagger (**`Brain A v2`**, `13.11 MB` quantized `LSBA v2`) trained exclusively on `BAREC-TB` (`MIT`) + `MAQAM` (`CC-BY-4.0`).
  - Optional CPU INT8 ONNX transformer (**`Brain B v2`**, `mini` `11.19 MB` / `medium` `40.45 MB`, `asafaya/bert-{mini,medium}-arabic`, `MIT`) used for **dual-brain consensus gating** in Word Track Changes export.
- **1.74M-Entity `Wikidata AR` Sidecar (`CC0-1.0`):** Attached read-only with zero RAM bloat (`~0 ms` startup overhead), guarded against hamza-dropped bot typos and `aliases` leakage, powering both `OOV` checking, `OH.HAMZA.PROPER_NOUN` (guarded by `ALMOR`), and `lookup_lexicon` enrichment.
- **Novel & Publishing Workflow:** Per-book glossary (`--glossary book_glossary.toml`), document-wide consistency (`CONS.*`), RTL `HTML`/`MD` author reports, and native OpenXML **`<w:del>/<w:ins>` Track Changes `.docx`** exporter with ZIP/XML/paragraph/comment self-validation.

---

## Verified External Benchmarks

*(Full audit trail, honest limitations & reproduction scripts in [BENCHMARKS.md](BENCHMARKS.md), `eval/benchmark_results.json`, and `eval/*_results.json`.)*

| Benchmark | License | Metric | Verified Result |
| :--- | :---: | :--- | :--- |
| **`QALB-2014 test`** (`47,455` w, `eval/eval_gec_m2.py`) | `eval-only` | `L1_strict` Precision / `L1+L2` Precision & `F0.5` | **`99.10%`** (`25 FP`, `0.527/1k`) / **`96.14%`**, **`F0.5 = 0.7620`** |
| **`QALB-2015 L1 test`** (`45,241` w, `eval/eval_gec_m2.py`) | `eval-only` | `L1_strict` Precision / `L1+L2` Precision & `F0.5` | **`98.81%`** (`33 FP`, `0.729/1k`) / **`96.25%`**, **`F0.5 = 0.7791`** |
| **`ZAEBUC dev / test`** (`.nopnx.m2`, `9,748` w total) | `CC-BY-NC-4.0` | `L1_strict` Precision / `L1+L2` `F0.5` | **`99.78%` / `99.78%`** / **`0.8348` / `0.8192`** (`P=99.64%`, `2 FP`!) |
| **`Nahw-Passage.json`** (`511` gold errors, QCRI) | `Apache-2.0` | Detection Precision / Recall / `F0.5` | **`86.67%`** (`TP=52, FP=8, R=10.18%, F0.5=0.3462`) |
| **`Nahw-MCQ.csv`** (`5,000` questions, `78` lessons) | `Apache-2.0` | Clean Gold / Distractors Flagged (`1,421` fill-in Qs) | **`97.96%`** (`1,392/1,421`) / **`5.77%`** (`82`, up from `72`) |
| **`MAQAM` Imla'i Nahw Probe** (`5,866` verses, `76,246` w) | `CC-BY-4.0` | Unprotected `GR.*` false alarms | **`14`** (`0.1836/1k`, down **`-72%`** from `50`) |
| **`L7 Hybrid Heritage RAG`** (`eval/eval_l7_rag.py`) | `Apache-2.0`/`CC-BY-4.0` | `Recall@5` / `MRR` / Fabricated / Leaks | **`0.8000`** / **`0.7500`** / **`0`** / **`0 NC, 0 GPL, 0 SA`** |
| **`L6 MAQAM Iʿrāb`** (`120` vocalized `tanzil_diac_imlaay`) | `CC-BY-4.0` | `catt_ed_int8` Ending Acc / `DER` / Preservation | **`90.83%`** / **`4.92%`** / **`100.0%`** *(nano: `87.31%`)* |
| **`GR.HAMZA.CASE_PRONOUN`** (`100` balanced unvocalized) | Internal Gold | `Dual-Brain A+B Medium` Precision / Clean TN | **`96.00%`** (`51 / 51` clean controls, `0` FAs) |
| **`MAQAM` Uthmani** (`5,866` Quranic verses) | `CC-BY-4.0` | Bracketed `﴿...﴾` violations / Unbracketed | **`0`** / `53` (`0.698 / 1k` words) |
| **`MAQAM` Imla'i** (`5,866` Quranic verses) | `CC-BY-4.0` | Bracketed `﴿...﴾` violations / Unbracketed | **`0`** / `19` (`0.249 / 1k` words) |
| **`UD_Arabic-PUD`** (`1,500` tokens) | `CC-BY-SA-4.0` | Morph Coverage / POS / Lemma `Recall@any` | **`97.5%`** / **`93.1%`** / **`91.5%`** |
| **`root-extraction-validation-data`** (`2,064` words) | `CC-BY-4.0` | Top-1 / Oracle Any-Analysis Root Accuracy | **`81.3%`** / **`86.2%`** |
| **Dual-Brain `A + Medium` Agreement** (`BAREC-TB` test) | `MIT` | `POS` / `Case` / `Mood` / `Aspect` | **`97.98%`** / **`97.52%`** / **`99.50%`** / **`99.62%`** |
| **`Misraj/SadeedDiac-25`** (`343` sents: `catt_ed_int8` projected) | `Apache-2.0` | Preservation / `DER` / `WER` (vs. `nano`) | **`100.0%`** / **`1.37%`** / **`4.78%`** *(nano: `3.51%`, `81×` faster)* |
| **Adversarial, Fuzz & E2E Audit** (`eval/test_*.py`) | `Apache-2.0` | Adversarial / DOCX / Clean-Room / Rust / Python | **`11/11`** / **`PASSED`** / **`PASSED`** / **`20/20`** / **`11/11`** (`0` clippy) |
| **MCP Resource Footprint (`--commercial-strict` + Wave 2 + L7)** | Mixed (`CC0`/`SA`) | Stray `stdout` / Peak RSS / Startup | **`0`** / **`165.55 MB`** / `627 ms` |

---

## MCP Tools (8 Read-Only Tools over `stdio`)

| Tool | Purpose |
| :--- | :--- |
| `check_spelling` | Deterministic orthography (`153` rules), Unicode hygiene, `OH.HAMZA.PROPER_NOUN`, `DIALECT.*` (`L3`), and `OOV.UNKNOWN_WORD` |
| `check_style` | Arabic punctuation (`،` `؛` `؟`), detached `و`, `GR.*` grammar, multi-signal `STYLE.PARONYM_CONTEXT` (`FastText INT8` + `arwiki` + `ConceptNet`), `STYLE.ARWIKI_BIGRAM_ADVISORY`, `arwiki` verb-prep PMI (`L3`), and `CONS.*` consistency |
| `lookup_lexicon` | Local SQLite + FTS5 lookup across core + attached sidecars (`Wikidata`, `GeoNames`, `ConceptNet` `semantic_relations`, `OpenITI` with `ocr_warning`) |
| `analyze_word` | Full `ALMOR` analyses + `Brain A v2` contextual re-ranking + `register_stats` (`CAMeL Freq`) + `gulf_match` (`CALIMA-GLF-01`) |
| `explain_rule` | Plain-Arabic explanation, ARETA/ArabiGEE codes, examples, citation, and optional `include_heritage=true` Layer 7 evidence |
| `suggest_fixes` | Weighted Damerau-Levenshtein suggestions tuned for Arabic confusions + `Wikidata` hamza recovery |
| `diacritize_text` | Layer 6 offline diacritizer (`L4` review-only) with 3-stage guards: `mode="fast"` (`nano`), `mode="accurate"` (`catt_ed_int8` + mark projection), or `mode="ambiguity_only"` (selective homographs) |
| `search_heritage_rag` | Layer 7 Hybrid Heritage RAG (`FTS5 BM25` + root match + `FastText INT8` reranking) with strict license firewall and **`0` fabricated citations** |

---

## Quick Start (Windows 10/11 x64)

```powershell
# 1. Run Python pipeline tests & build base data/lisan_core.db from rules/*.toml
python -m unittest discover -s pipeline -v
python -m pipeline.build_db

# 2. Run Rust tests, strict clippy, and build release binary
cargo test
cargo clippy --all-targets -- -D warnings
cargo build --release

# 3. Configure in your MCP client (stdio transport, stderr-only logs):
#    Command: C:\path\to\Lisan_MCP\target\release\lisan-mcp.exe
#    Args:    ["--db", "C:\\path\\to\\Lisan_MCP\\data\\lisan_core.db", "--no-nc"]
```

Optional license-firewall & sidecar flags: `--commercial-strict` (equals `--no-nc --no-gpl`), `--no-nc` (exclude `CC-BY-NC`), `--no-gpl` (exclude Lane `GPL-3.0`), `--no-sa` (exclude all `CC-BY-SA` packs: `arwiktionary`, `camel_freq`, `conceptnet`, `arwiki`, `fasttext`), `--no-wikidata`, `--glossary book_glossary.toml`.

### Publisher / Novel Workflow
```powershell
# Generate author-friendly RTL HTML + Markdown report (read-only)
python eval/export_author_report.py --docx my_book.docx --glossary book_glossary.toml

# Run the standalone Track Changes exporter on a single file (delegates to pipeline/docx_engine.py)
python eval/export_track_changes_docx.py --src my_book.docx --dst my_book_tracked.docx --brain-b medium
```

---

## Project Layout

```text
Lisan_MCP/
├── Cargo.toml                 # Rust MCP server (rmcp + bundled rusqlite)
├── LICENSE                    # Apache-2.0
├── STATUS.md                  # Single-source-of-truth tracker (Layers 0–7 done vs. remaining)
├── ROADMAP.md                 # Full Layer 0 -> Layer 7 master architecture
├── BENCHMARKS.md              # Verified external benchmark log
├── DATA_LICENSES.json         # Machine-readable SPDX license firewall manifest
├── book_glossary.toml.example # Sample per-book character/term whitelist
├── schema/lisan_schema.sql    # SQLite + FTS5 + sources + quarantine + conflicts
├── rules/                     # Clean-room Apache-2.0 TOML rule packs (Arabic explanations)
├── tests/golden_norm.json     # Shared Python/Rust Unicode normalization conformance suite
├── pipeline/                  # Reusable Python core (mcp_client, docx_engine, ETL, diacritizer)
├── eval/                      # Benchmark runners, report & Word Track Changes CLI wrappers
├── kaggle/                    # Reproducible cloud builders (Wave 1, Wave 2, Brain A/B v2, Wikidata)
├── skill/lisan-mcp/           # Open Agent Skills SKILL.md + references/
└── src/
    ├── db/                    # License-firewalled SQLite layer (mod, core, sidecars)
    ├── engine/                # VerificationLayer trait, CheckContext & LayerPipeline
    ├── layers/                # Modular L1->L7 layers (l1_ortho/, l2, l3, l4_grammar/, l5, l6, l7)
    └── *.rs                   # server, main, morph, brain_a, fasttext, normalize, spans, oov, suggest
```

---

## License Separation
- **Source code, rules, pipeline, and skill:** [Apache-2.0](LICENSE).
- **Heavy datasets & models are NOT committed to Git** (see `.gitignore` and [DATA_LICENSES.json](DATA_LICENSES.json)).
- **Core permissive tier (`core_permissive`):** `CAMeL Morph MSA v1.0`, `AWN4`, `MAQAM`, `BAREC-TB`, `GeoNames` (`CC-BY-4.0`), `Ayaspell` (`MPL-1.1`), `Wikidata AR` (`CC0-1.0`), `Brain A/B v2`, `tashkeel-nano`, `catt_ed_int8` (`MIT` / `Apache-2.0`).
- **Isolated optional sidecars:** `ShareAlike` (`arwiktionary`, `CAMeL Freq`, `ConceptNet`), `GPL-3.0` (`pack_classical.db` Lane), and `CC-BY-NC-SA-4.0` (`pack_openiti_nc.db`, disabled via `--no-nc`).
- **Strictly excluded:** `calima-msa-r13` / `calima-egy-r13` (`GPL-2.0`), `UD_Arabic-PADT` & `ZAEBUC` (NC eval-only), `MADAR`, `BabelNet`, and copyrighted modern dictionaries.
