# Contributing to Lisan_MCP

Thank you for helping build an open, offline, zero-hallucination Arabic verification engine!
You **do not need to know Rust** to contribute rules, examples, or evaluation cases.

---

## 1. Add or Improve an Arabic Rule (No Rust Required)

All deterministic rules live in `rules/*.toml`:
- `rules/orthography.toml` — hamza, ta-marbuta, alef-maqsura, alif-fariqa, dad/zaa
- `rules/punctuation_typography.toml` — Arabic marks (`،`, `؛`, `؟`), spacing, detached `و`
- `rules/common_errors.toml` — widely agreed errors vs. style advisories (`L3`)

### Rule Checklist (Release Gate)
Every new rule PR should include:
1. Unique `rule_id` (e.g., `OH.HAMZA.QAT.EXAMPLE`).
2. Accurate `level` (`L1` = undisputed error only, `L2` = grammar/morphology warning, `L3` = editorial/style advisory).
3. Clear, jargon-free Arabic `rule_title_ar` and `rule_explanation_ar`.
4. Explicit source reference (`source_ref_note` — e.g., Cairo/Damascus Academy decision or standard Arabic orthography).
5. **At least 5 positive `examples` and 5 tricky `negative_examples`** (homographs/exceptions that must *not* trigger!).
6. License purity: **Apache-2.0 clean-room rules only** — never copy entries from copyrighted dictionaries (*Al-Wasit*, *Al-Ghani*, *Al-Mu'asir*, *Hans Wehr*, *KSAA/SIWAR*).

---

## 2. Local Verification Before Opening a PR

```powershell
# 1. Run Python pipeline tests & compile base DB from rules/*.toml
python -m unittest discover -s pipeline -v
python -m pipeline.build_db

# 2. Run Rust tests & strict clippy
cargo test
cargo clippy --all-targets -- -D warnings
```

If you have optional local benchmark datasets (`Nahw-Passage.json`, `MAQAM`), also verify zero regression:
```powershell
cargo build --release
python eval/run_benchmarks.py
```

---

## 3. Code & Architecture Contributions
- **Rust core (`src/`):** `normalize.rs`, `spans.rs`, `rules.rs`, `oov.rs`, `morph.rs`, `grammar.rs`, `brain_a.rs`, `db.rs`, `server.rs`.
- **Python ETL & evaluation (`pipeline/`, `eval/`):** must remain offline-safe and respect `DATA_LICENSES.json`.
- **Never commit:** personal `.docx` manuscripts, `book_glossary.toml`, `data/`, `.db`/`.onnx`/`.bin` binaries, `.zip` archives, or API credentials (`kaggle.json`, `.env`).

---

## 4. License & Attribution
By contributing to `Lisan_MCP`, you agree that your contributions are licensed under **Apache-2.0** (see [LICENSE](LICENSE)). Any external dataset referenced must be listed with its verified SPDX identifier in [DATA_LICENSES.json](DATA_LICENSES.json).
