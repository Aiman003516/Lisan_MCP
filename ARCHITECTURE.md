# Lisan_MCP — Modular Architecture (`ARCHITECTURE.md`)

`Lisan_MCP` is organized around a strict **Layer Pipeline (`L0 → L7`)**, a **license-firewalled SQLite sidecar layer**, and a clean separation between production `pipeline/` modules and `eval/` verification suites.

---

## 1. High-Level System Diagram

```mermaid
flowchart TD
    Client["MCP Client / CLI / AI Agent"] -->|stdio JSON-RPC 2.0| Server["src/server.rs (8 Read-Only Tools)"]
    Main["src/main.rs (CLI + LicensePolicy)"] --> DB["src/db/ (LisanDb + Firewall)"]
    Main --> Pipe["src/engine/ (LayerPipeline)"]
    Server --> Pipe
    Server --> L5["src/layers/l5_lexicon.rs"]
    Server --> L6["src/layers/l6_diacritize.rs"]
    Server --> L7["src/layers/l7_rag.rs (HybridHeritageRag)"]

    subgraph DBMod["src/db/ (Read-Only SQLite + FTS5)"]
        DBMod1["mod.rs: LicensePolicy (--no-nc / --no-gpl / --no-sa)"]
        DBCore["core.rs: rules, ALMOR morph, MAQAM, surface_forms, FTS5"]
        DBSide["sidecars.rs: Wikidata, GeoNames, CAMeL Freq, ConceptNet, Gulf, arwiki, Wiktionary, Lane, OpenITI"]
    end
    DB --> DBMod

    subgraph Pipeline["src/engine/layer.rs (CheckContext + VerificationLayer)"]
        Shield["Protected Span Shield + Tokenizer + Glossary"]
        L1["l1_ortho/ (Unicode Hygiene, TOML Rules, Wikidata Proper Nouns, OOV)"]
        L3S["l3_advisory::L3StyleRulesLayer (Static Style, Punctuation, Waw)"]
        L4["l4_grammar/ (particles_verbs, nominal_cases, agreement_valency)"]
        L3C["l3_advisory::L3AdvisoryLayer (FastText INT8 Paronyms, arwiki PMI)"]
        L2["l2_consistency.rs (CONS.* Document Consistency)"]
        Shield --> L1 --> L3S --> L4 --> L3C --> L2
    end
    Pipe --> Pipeline

    L5 --> DB
    L6 --> PyDiac["pipeline/diacritize.py (nano / catt_ed_int8 + Mark Projection)"]
    L7["src/layers/l7_rag.rs (HybridHeritageRag — Zero-Fabrication RAG)"] --> DB
```

---

## 2. Rust Core Layout (`src/`)

| Path | Responsibility |
| :--- | :--- |
| `src/lib.rs` | Public library exports (`db`, `engine`, `layers`, `morph`, `brain_a`, `fasttext`, `normalize`, `oov`, `spans`, `suggest`, `server`) |
| `src/main.rs` | `stdio` MCP entrypoint, CLI flag parsing, `LicensePolicy` construction, stderr-only structured startup logs |
| `src/server.rs` | Thin `rmcp` router exposing 8 read-only tools (`check_spelling`, `check_style`, `lookup_lexicon`, `analyze_word`, `explain_rule`, `suggest_fixes`, `diacritize_text`, `search_heritage_rag`) |
| `src/db/mod.rs` | `LisanDb` lifecycle, `LicensePolicy`, shared DTOs, `ATTACH DATABASE READONLY` firewall |
| `src/db/core.rs` | Core `lisan_core.db` queries (`load_rules`, `load_morph_analyzer`, `query_morph_stems`, `load_quran_ngrams`, `load_known_surface_hashes`, `lookup_lexicon`) |
| `src/db/sidecars.rs` | Optional sidecar queries (`wikidata`, `geonames`, `camel_freq`, `conceptnet`, `gulf`, `arwiki`, `wiktionary`, `classical`, `openiti_nc`) |
| `src/engine/layer.rs` | Unified contracts (`VerificationLayer`, `CheckContext`, `CheckScope`, `EnabledLayers`, `LayerPipeline`) and output DTOs (`Finding`, `CheckReport`, `TextStats`, `CheckOptions`) |
| `src/layers/mod.rs` | `build_default_pipeline(...)`, shared `make_finding` helper, and integration unit tests |
| `src/layers/l1_ortho/` | `unicode_hygiene.rs` (homoglyphs/presentation forms), `toml_runner.rs` (exact-map & regex runner), `oov_proper_noun.rs` (Wikidata `OH.HAMZA.PROPER_NOUN` + OOV check) |
| `src/layers/l2_consistency.rs` | `CONS.HAMZA_DOUBLET_MIX`, `CONS.QUOTE_STYLE_MIX`, `CONS.NAME_HAMZA_DRIFT` |
| `src/layers/l3_advisory.rs` | `L3StyleRulesLayer` (style exact-map, duplicates, regex, punctuation, detached `و`), `DIALECT.*` reclassification helpers, and `L3AdvisoryLayer` (`FastText INT8` paronyms + `arwiki PMI`) |
| `src/layers/l4_grammar/` | `mod.rs` (orchestrator + `L4GrammarLayer`), `particles_verbs.rs` (`GR.CONJ.*`, `GR.JUSSIVE.*`, `GR.SUBJUNCTIVE.*`, `GR.ALIF_FARIQA.*`), `nominal_cases.rs` (`GR.NUM.*`, `GR.TANWEEN.*`, `GR.DIPTOTE.*`, `GR.EXCEPTION.*`, `GR.FIVE_NOUNS.*`, `GR.PREP.*`, `GR.INNA.*`), `agreement_valency.rs` (`GR.VALENCY.*`, `GR.HAMZA.CASE_PRONOUN`) |
| `src/layers/l5_lexicon.rs` | Unified `lookup_lexicon` + ConceptNet `semantic_relations` facade |
| `src/layers/l6_diacritize.rs` | Pluggable `DiacritizeBackend` trait + `PythonOnnxDiacritizer` default implementation |
| `src/layers/l7_rag.rs` | Future `HeritageRagProvider` trait + `UnconfiguredRagStub` (guarantees zero fabricated citations) |

### Adding or Toggling a Layer
- **Runtime toggle:** Set any flag in `EnabledLayers` (`l1_ortho`, `l2_consistency`, `l3_advisory`, `l4_grammar`, `l5_lexicon`, `l6_diacritize`, `l7_rag`) and pass to `LayerPipeline::with_enabled_layers(...)`.
- **Adding a new layer:** Implement `VerificationLayer` in `src/layers/<new_layer>.rs` and register it once inside `build_default_pipeline(...)` in `src/layers/mod.rs`. No edits are required in `server.rs` or `main.rs`.

---

## 3. Python Package & Test Boundary

```text
pipeline/                  # Reusable production Python modules (Apache-2.0)
├── mcp_client.py          # Context-managed stdio JSON-RPC client (McpStdioClient)
├── docx_engine.py         # OpenXML paragraph extractor + validated Track Changes exporter
├── build_db.py            # Offline rule/lexicon SQLite builder + QA gate
├── diacritize.py          # Layer 6 ONNX diacritizer (fast: nano, accurate: catt_ed_int8)
├── brain_b_runner.py      # Optional CPU INT8 ONNX transformer consensus runner
└── build_*_pack.py        # Reproducible sidecar builders (Wikidata/GeoNames/Gulf/Wave 2)

eval/                      # Benchmarks, adversarial & E2E verification (imports from pipeline/)
├── eval_runner.py         # Thin wrapper re-exporting pipeline.mcp_client
├── proofread_docx.py      # Thin wrapper re-exporting pipeline.docx_engine
├── export_track_changes_docx.py # Thin CLI wrapper around pipeline.docx_engine
├── eval_gec_m2.py         # Official M2 evaluator (QALB-14/15, ZAEBUC)
├── eval_nahw_mcq.py       # Nahw-MCQ 5K evaluator
├── eval_tashkeel*.py      # Layer 6 diacritization auditors
└── test_*.py              # E2E, DOCX complex, clean-room, and adversarial suites
```

> **Module Separation:** Production helpers (`pipeline/mcp_client.py`, `pipeline/docx_engine.py`, `pipeline/diacritize.py`, and sidecar builders) live cleanly under `pipeline/` and consume `lisan-mcp` via its `stdio` MCP contract — never by importing from `eval/`.

---

## 4. License Isolation Matrix

All database attachments go through `LicensePolicy::allows_pack(alias)` inside `src/db/mod.rs`:
- **`--no-nc`**: excludes `openiti_nc` (`CC-BY-NC-SA-4.0`).
- **`--no-gpl`**: excludes `classical` (Lane `GPL-3.0`).
- **`--no-sa`**: excludes `wiktionary`, `camel_freq`, `conceptnet`, `arwiki`, and `fasttext` (`CC-BY-SA-*`).
- **`--commercial-strict`**: sets `no_nc = true` and `no_gpl = true` while permitting isolated `sharealike_pack` sidecars with attribution.
