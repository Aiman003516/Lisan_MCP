# Lisan_MCP — Post-Freeze Evaluation & Benchmark Plan (`docs/EVAL_PLAN.md`)

> **Status:** Planned & queued after the `v0.2.1` feature freeze.
> **Core Rule:** Strict **zero circular validation** and **strict license firewall** — Non-Commercial datasets (`QALB`, `ZAEBUC`) are **evaluation-only** (never trained on, never committed, never bundled).

---

## Summary Matrix of the 5 Planned Evaluations

| # | Evaluation / Benchmark | Dataset & License | Already Local? | Purpose & Key Metric | Target Gate |
| :---: | :--- | :--- | :---: | :--- | :--- |
| **1** | **`QALB-2014` & `QALB-2015` GEC** | CAMeL Lab / `arabic-gec` (`eval-only`, unverified/NC) | No (download to `eval/datasets/`) | Industry-comparable Arabic GEC `Precision / Recall / F0.5` (`M2 Scorer`) alongside `GPT-4o` / `SWEET2` | `L1` Precision ≥ `98.5%`, zero regression on `Nahw-Passage` |
| **2** | **`ZAEBUC` (W1 Essays)** | NYUAD (`CC-BY-NC-4.0`, `eval-only`) | No (download to `eval/datasets/`) | Clean essay-level MSA proofreading & punctuation (`Precision / Recall / F0.5`) | `L1` Precision ≥ `98.5%`, `< 1.0 FP / 1k` words |
| **3** | **`Nahw-MCQ.csv` (`5,000` Qs)** | QCRI (`Apache-2.0`) | **Yes** (`eval/datasets/nahw_benchmark/Data/`) | Evaluate rule coverage & grammar-explanation grounding across 80 MSA grammar topics (Grades 6–12) | Track topic-level Recall gaps to prioritize Layer 4 rules |
| **4** | **Unvocalized `GR.HAMZA.CASE_PRONOUN` Gold Audit** | `100` balanced real sentences (`subject` / `object` / `genitive` across stress corpora + `Nahw-Passage`) | **Yes** (`stress_v03` + `Nahw-Passage`) | Compare `Brain A v2` solo vs. `Brain B v2 Medium` vs. **Dual-Brain `A + B` consensus** | Auto-edit (`L2`) only on `A + B` agreement (`Precision ≥ 95%`); `Brain A` solo stays `L3` |
| **5** | **Layer 6 Diacritizer Showdown (`catt_ed_int8` vs `tashkeel_nano_1p1m`)** | `CATT` / `SadeedDiac-25` (`Apache-2.0` / `CC-BY-4.0`) + 30-para novel/literature sample | Models **Yes** (`data/models/`); gold set to fetch | Head-to-head `DER` (Diacritic Error Rate), `WER`, CPU latency (`ms/para`), and letter distortion | `0%` letter distortion; **`DER < 9%`** (`L4` advisory) |

---

## Execution Details & Scripts to Create (When Unfreezing)

### Eval 1 & 2 — `QALB-2014/2015` + `ZAEBUC` (`eval/eval_gec_m2.py`)
1. Place downloaded `.m2` / parallel files strictly inside gitignored `eval/datasets/gec_eval_nc/`.
2. Run `lisan-mcp.exe --no-nc` in **two modes** (reported side-by-side):
   - **Strict (`L1` only)** — auto-edit precision benchmark.
   - **Full (`L1 + L2`, `include_grammar=true`, with & without `Brain B v2` consensus)** — end-to-end GEC benchmark.
3. Compute exact span-based `P`, `R`, `F0.5` and `FP / 1k words` plus per-ARETA-tag breakdown (`OH`, `OT`, `OA`, `OW`, `XC`, `XM`, `XN`, `PC`).
4. **Never** tune rules blindly on test splits — inspect only `dev` splits and hold `test` strictly frozen.

### Eval 3 — `Nahw-MCQ` Topic Gap Audit (`eval/eval_nahw_mcq.py`)
1. Load `eval/datasets/nahw_benchmark/Data/Nahw-MCQ.csv` (`5,000` rows, `Apache-2.0`).
2. Group questions by grammar topic across all 80 categories.
3. Measure how often `check_style` / `analyze_word` / `explain_rule` provide deterministic support for the correct option without hallucination, and rank the **top 10 missing grammar topics** to guide future Layer 4 rule PRs.

### Eval 4 — `GR.HAMZA.CASE_PRONOUN` Precision Audit
- Initial audit executed in `v0.2.1` (see `STATUS.md` / `BENCHMARKS.md` §7.1).
- Next step when unfreezing: expand to **100 manually labeled unvocalized sentences** covering overt verb-subject (`عاد أصدقاؤه`), passive-subject (`تُغتصب نساؤه`), object (`شكرَت أصدقاءها`), and `مضاف إليه` (`حضور وزرائه`), measuring `Brain A` solo vs. `Brain B Medium` vs. `A + B` agreement.

### Eval 5 — Layer 6 Diacritizer Comparison (`eval/eval_tashkeel.py`)
1. Run `tashkeel_nano_1p1m` (`4.8 MB`) and `catt_ed_int8` (`26.7 MB`) both **raw** and **with our 3-stage deterministic guard** (pre-lock function words + preserve author harakat + post-validate via `ALMOR`).
2. Report `DER`, `DER (no case ending)`, `WER`, `0%` letter distortion check, and `ms / paragraph` on CPU.

---

## Companion Knowledge Upgrade (When Needed for Real Clients)
- Wire **Wave 2** (`31.46 MB` already built on Kaggle): `arwiki` (`256K` titles, `177K` bigrams, `35K` `(verb, prep)` pairs, `CC-BY-SA-4.0`), `FastText cc.ar.300 PCA-128d INT8` (`CC-BY-SA-3.0`), and `calima-glf-01` (`CC-BY-4.0`).
- Wire `pack_camel_freq_sa.db` (already staged locally!) `log(P_DA / P_MSA)` register score to protect intentional dialect dialogue in fiction.
- Fix remaining rare loanword collision (`باودر → بأودر`) by verifying whether proclitic-stripped bare stems exist in `camel_freq_sa` before triggering `OH.HAMZA.PROPER_NOUN`.
