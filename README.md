# Lisan_MCP

[![CI](https://github.com/Aiman003516/Lisan_MCP/actions/workflows/ci.yml/badge.svg)](https://github.com/Aiman003516/Lisan_MCP/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Rust](https://img.shields.io/badge/Rust-15%20tests%20%7C%200%20clippy%20warnings-orange.svg)](.github/workflows/ci.yml)
[![Adversarial](https://img.shields.io/badge/Adversarial%20Suite-11%2F11%20PASSED-brightgreen.svg)](eval/test_adversarial.py)

An offline, deterministic, license-firewalled **Arabic Verification MCP Server** (Rust `rmcp` + bundled `SQLite/FTS5` + `ALMOR` morphology + Dual-Brain `Brain A/B v2` + `Wikidata AR`) and **AI Agent Skill** (`SKILL.md`). Built to prevent LLM hallucinations in Arabic orthography, grammar, morphology, punctuation, and lexicon lookup — and to proofread full-length Arabic books and novels with native **Word Track Changes** export.

> **Current Release (`v0.2.2` — Feature Freeze & Verified Evaluation Suite):** **Layers 0, 2 & 3 complete**, **Layer 1 at ~92%**, **Layer 4 & 5 at ~70%**, **Layer 6 prototype benchmarked**, **Layer 7 planned**.

### Documentation & Verification Hub

| What to Inspect | Direct Link |
| :--- | :--- |
| **10-Second Before / After Walkthrough** | [docs/DEMO.md](docs/DEMO.md) — synthetic manuscript example + Word Track Changes flow |
| **Full Reproducible Benchmark Report** | [BENCHMARKS.md](BENCHMARKS.md) — `QALB-14/15`, `ZAEBUC`, `Nahw-MCQ`, `MAQAM`, `SadeedDiac-25`, `115K`-word stress test & `11/11` adversarial tests |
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
| **`QALB-2014 test`** (`47,455` w, `eval/eval_gec_m2.py`) | `eval-only` | `L1_strict` Precision / `L1+L2` Precision & `F0.5` | **`99.56%`** (`8 FP`, `0.169/1k`) / **`95.48%`**, **`F0.5 = 0.7333`** |
| **`QALB-2015 L1 test`** (`45,241` w, `eval/eval_gec_m2.py`) | `eval-only` | `L1_strict` Precision / `L1+L2` Precision & `F0.5` | **`99.31%`** (`12 FP`, `0.265/1k`) / **`96.11%`**, **`F0.5 = 0.7457`** |
| **`ZAEBUC dev / test`** (`.nopnx.m2`, `9,748` w total) | `CC-BY-NC-4.0` | `L1_strict` Precision / `L1+L2` `F0.5` | **`100.00%` / `99.67%`** / **`0.8105` / `0.7624`** |
| **`Nahw-Passage.json`** (`511` gold errors, QCRI) | `Apache-2.0` | Detection Precision / `F0.5` | **`86.27%`** (`TP=44, FP=7, R=8.61%, F0.5=0.3077`) |
| **`Nahw-MCQ.csv`** (`5,000` questions, `78` lessons) | `Apache-2.0` | Clean Gold Answers (`1,421` fill-in Qs) | **`98.10%`** (`1,394 / 1,421`, `23.14 s` total) |
| **`GR.HAMZA.CASE_PRONOUN`** (`100` balanced unvocalized) | Internal Gold | `Dual-Brain A+B Medium` Precision / Clean TN | **`96.00%`** (`51 / 51` clean controls, `0` FAs) |
| **`MAQAM` Uthmani** (`5,866` Quranic verses) | `CC-BY-4.0` | Bracketed `﴿...﴾` violations / Unbracketed | **`0`** / `54` (`0.712 / 1k` words) |
| **`MAQAM` Imla'i** (`5,866` Quranic verses) | `CC-BY-4.0` | Bracketed `﴿...﴾` violations / Unbracketed | **`0`** / `20` (`0.262 / 1k` words) |
| **`UD_Arabic-PUD`** (`1,500` tokens) | `CC-BY-SA-4.0` | Morph Coverage / POS / Lemma `Recall@any` | **`97.5%`** / **`93.1%`** / **`91.5%`** |
| **`root-extraction-validation-data`** (`2,064` words) | `CC-BY-4.0` | Top-1 / Oracle Any-Analysis Root Accuracy | **`81.3%`** / **`86.2%`** |
| **Dual-Brain `A + Medium` Agreement** (`BAREC-TB` test) | `MIT` | `POS` / `Case` / `Mood` / `Aspect` | **`97.98%`** / **`97.52%`** / **`99.50%`** / **`99.62%`** |
| **`Misraj/SadeedDiac-25`** (`343` sents: `catt_ed_int8` projected) | `Apache-2.0` | Preservation / `DER` / `WER` (vs. `nano`) | **`100.0%`** / **`1.37%`** / **`4.78%`** *(nano: `3.51%`, `81×` faster)* |
| **Adversarial, Fuzz & E2E Audit** (`eval/test_*.py`) | `Apache-2.0` | Adversarial / DOCX / Clean-Room / Rust / Python | **`11/11`** / **`PASSED`** / **`PASSED`** / **`15/15`** / **`4/4`** (`0` clippy) |
| **MCP Resource Footprint (`--no-nc` + `Wikidata 1.74M`)** | `CC0-1.0` | Stray `stdout` / Peak RSS / Startup (idle) | **`0`** / **`125.52 MB`** (`+2.35 MB`) / `472.7 ms` |

---

## MCP Tools (6 Read-Only Tools over `stdio`)

| Tool | Purpose |
| :--- | :--- |
| `check_spelling` | Deterministic orthography, Unicode hygiene, `OH.HAMZA.PROPER_NOUN`, and `OOV.UNKNOWN_WORD` |
| `check_style` | Arabic punctuation (`،` `؛` `؟`), detached `و`, common errors, standalone `GR.*` grammar (`include_grammar`), and `CONS.*` consistency |
| `lookup_lexicon` | Local SQLite + pre-normalized FTS5 lookup across core + attached sidecars (`auto`, `exact`, `root`) with `Wikidata` `Q`-id citations |
| `analyze_word` | Full `ALMOR` out-of-context analyses + optional `Brain A v2` contextual re-ranking (`context` arg) + explicit Arabic morphological breakdown |
| `explain_rule` | Plain-Arabic explanation, ARETA/ArabiGEE codes, examples, and authoritative citation for any `rule_id` |
| `suggest_fixes` | Weighted Damerau-Levenshtein suggestions tuned for Arabic orthographic confusions + `Wikidata` hamza recovery |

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

Optional CLI flags: `--no-nc` (exclude `CC-BY-NC` packs), `--no-wikidata`, `--wikidata-db <path>`, `--classical-db <path>`, `--wiktionary-db <path>`, `--glossary book_glossary.toml`.

### Publisher / Novel Workflow
```powershell
# Generate author-friendly RTL HTML + Markdown report (read-only)
python eval/export_author_report.py --docx my_book.docx --glossary book_glossary.toml

# Generate native Word Track Changes (.docx with <w:del>/<w:ins> + Dual-Brain gated comments)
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
├── pipeline/                  # Offline Python ETL, QA gate, Brain B runner & diacritizer
├── eval/                      # Benchmark runners, report & Word Track Changes exporters
├── kaggle/                    # Reproducible cloud builders (Wave 1, Wave 2, Brain A/B v2, Wikidata)
├── skill/lisan-mcp/           # Open Agent Skills SKILL.md + references/
└── src/                       # Native Rust MCP server, ALMOR, grammar.rs & Brain A v2 Viterbi
```

---

## License Separation
- **Source code, rules, pipeline, and skill:** [Apache-2.0](LICENSE).
- **Heavy datasets & models are NOT committed to Git** (see `.gitignore` and [DATA_LICENSES.json](DATA_LICENSES.json)).
- **Core permissive tier (`core_permissive`):** `CAMeL Morph MSA v1.0`, `AWN4`, `MAQAM`, `BAREC-TB`, `GeoNames` (`CC-BY-4.0`), `Ayaspell` (`MPL-1.1`), `Wikidata AR` (`CC0-1.0`), `Brain A/B v2`, `tashkeel-nano`, `catt_ed_int8` (`MIT` / `Apache-2.0`).
- **Isolated optional sidecars:** `ShareAlike` (`arwiktionary`, `CAMeL Freq`, `ConceptNet`), `GPL-3.0` (`pack_classical.db` Lane), and `CC-BY-NC-SA-4.0` (`pack_openiti_nc.db`, disabled via `--no-nc`).
- **Strictly excluded:** `calima-msa-r13` / `calima-egy-r13` (`GPL-2.0`), `UD_Arabic-PADT` & `ZAEBUC` (NC eval-only), `MADAR`, `BabelNet`, and copyrighted modern dictionaries.
