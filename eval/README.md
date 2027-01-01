# External Evaluation Harness (`eval/`)

## Anti-Circular Validation Policy
`Lisan_MCP` does **NOT** grade itself solely on author-written test examples.
To promote any rule to **L1 (confirmed error)** or publish benchmark numbers in `BENCHMARKS.md`, the engine MUST be evaluated via `eval/eval_runner.py` against **external, human-annotated Arabic datasets** that we did not write.

> **Status:** No external datasets are committed to this repository (see `.gitignore` for `eval/datasets/`). Therefore **no benchmark scores are claimed yet** for this v0.1.0 foundation.

## Recommended External Ground-Truth Benchmarks

| Dataset | Purpose | License | Upstream |
| :--- | :--- | :--- | :--- |
| **Nahw-Passage** | MSA grammar, GED/GEC & expert explanations (4,771 words, 511 errors) | `Apache-2.0` | https://github.com/qcri/nahw-arabic-grammar-benchmark |
| **QALB-2014 / QALB-2015** | Human-corrected L1/L2 Arabic spelling & punctuation | Research download (verify terms locally) | NYUAD CAMeL Lab resources |
| **ZAEBUC** | Human-corrected university Arabic essays | `CC-BY-NC-4.0` (local eval only) | https://github.com/CAMeL-Lab/zaebuc |
| **MAQAM** | Full Quranic text (Uthmani & Imla'i) — zero-edit protected-span test | `CC-BY-4.0` (data) / `MIT` (code) | https://github.com/CAMeL-Lab/MAQAM-Quranic-Corpus |
| **Root Extraction Validation Data** | Classical Arabic gold roots (Layer 3) | `CC-BY-4.0` | https://github.com/arabic-digital-humanities/root-extraction-validation-data |
| **UD_Arabic-PUD** | Arabic lemmas & POS (Layer 3) | `CC-BY-SA-3.0` | https://github.com/UniversalDependencies/UD_Arabic-PUD |

## Running `eval_runner.py`

Prepare a local JSONL file under `eval/datasets/` where each line has:

```json
{"id": "sample_1", "text": "ذهب الى المدرسه", "gold_edits": [{"original": "الى", "suggestion": "إلى"}, {"original": "المدرسه", "suggestion": "المدرسة"}]}
```

Then run the evaluator against the live compiled MCP binary:

```powershell
python eval/eval_runner.py --exe target/release/lisan-mcp.exe --db data/lisan_core.db --dataset eval/datasets/my_eval.jsonl
```

For clean-prose / protected-span false-positive audits, pass JSONL lines with `"gold_edits": []`.
