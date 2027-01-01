# Lisan_MCP: Evidence-First Technical Blueprint for an Offline, Deterministic Arabic Verification MCP Server and AI Agent Skill

Designing **Lisan_MCP** as a 100% local, offline, deterministic, source-attributed Arabic verification system on Windows 10/11 (x64) is best served by a **Hybrid Build-vs-Runtime Architecture (Option C)**: an offline Python data-compilation pipeline paired with a standalone **Rust MCP server** built on the official **`rmcp`** SDK (`https://github.com/modelcontextprotocol/rust-sdk`, Apache-2.0) and bundled **`rusqlite`** SQLite + FTS5 (`https://crates.io/crates/rusqlite/range/%5E0.38`), governed by a portable **`SKILL.md`** procedure following the open Agent Skills specification (`https://agentskills.io/specification`). Separating offline compilation from runtime execution lets you leverage Python's mature Arabic NLP ecosystem (`CAMeL Morph`, `Qabas`, `PyArabic`, and Wikimedia parsers) once during database builds while shipping a single native Windows `.exe` with sub-5 ms cold starts, low resident memory, compile-time JSON Schema guarantees, and zero Python virtual-environment or Docker friction. Every correction and lexical lookup remains strictly deterministic and accompanied by plain-Arabic explanations modeled on the **ARETA** (2021) and **ArabiGEE** (2026) structured error taxonomies.

Two empirically verified hazards shape every architectural and legal choice in this report. First, **Arabic digital lexicography is heavily encumbered by copyright and copyleft traps**: widely shared modern dictionaries (*Al-Mu'jam al-Ghani*, *Al-Mu'jam al-Wasit*, *Al-Mu'jam al-Mu'asir*, *Hans Wehr*, and KSAA's *Riyadh/SIWAR* portal) are copyrighted with no open redistribution license, while the scholarly **OpenITI** corpus (v2025.1.9, Feb 2026) carries a **CC BY-NC-SA 4.0** non-commercial license despite housing public-domain medieval texts. Code and data licensing must therefore be strictly decoupled. Second, **SQLite FTS5's built-in `unicode61 remove_diacritics 2` flag does not normalize Arabic script**: an independent developer benchmark on SQLite 3.45.1 (`https://worldspeaksai.com/blog/arabic-search-spelling-normalization-experiment/`) measured search recall stuck at 0.341—identical to unnormalized literal matching—because SQLite's `remove_diacritics` targets Latin accents only. Application-layer canonicalization across separate vocalized, strict-bare, and search-folded columns is therefore mandatory prior to indexing.

---

## 1. Open-Source Arabic Dictionaries and Classical Lexicons (License-Audited)

A deterministic Arabic verifier requires four distinct lexical layers: a broad surface/stem inventory for out-of-vocabulary (OOV) spelling validation, a morphologically structured lemma–root–pattern table, modern definitions and synsets, and classical root lexicons for authoritative philological citations. Auditing primary repositories, Zenodo releases, and publisher notices reveals sharp legal differences between datasets safe to redistribute on GitHub and assets that carry copyleft, non-commercial, unclear, or outright proprietary restrictions.

### License-Audited Comparison of Machine-Readable Arabic Lexical Resources

| Resource Name & Primary URL | Content (Words, Roots, Patterns, Definitions, Examples) | Format | Approx. Size | Exact License & Reference | Safe to Redistribute on GitHub? | Maintenance Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Ayaspell / Hunspell-AR** (`https://github.com/linuxscout/ayaspell`, `https://ayaspell.sourceforge.net/`) | Inflected Arabic spellcheck stems + affix compression rules (verb tables generated via Arramooz), plus `thesaurus-ar` (MyThes) | Hunspell `.dic` / `.aff`, plain text | 1.0–1.3 MB compressed; ~3.9 MB installed | **GPL-2.0-or-later / LGPL-2.1-or-later / MPL-1.1** tri-license (`https://aur.archlinux.org/packages/hunspell-ar`) | **Yes** (elect **MPL-1.1** or **LGPL-2.1** with attribution notice) | **Stale** (v3.5 mirrored in Linux distros through 2025; last GitHub commit ~6 yrs ago; SourceForge 2016) |
| **Arramooz Alwaseet** (`https://github.com/linuxscout/arramooz`, `https://github.com/linuxscout/arramooz-pysqlite`) | ~40K MSA verb & noun lemmas, roots, vocalized/unvocalized forms, patterns (`wazn`), POS, transitivity/tense flags, terse Arabic glosses | TSV, SQL, SQLite, XML, StarDict, `.whl` | 6.3 MB (`arramooz-pysqlite` 0.4.2 wheel) | **GPL** (`arramooz-pysqlite`: **GPL-3.0**; upstream `arramooz` often cited as GPL-2.0) | **Copyleft only** — bundling compiled DB triggers GPL across the data artifact | **Low-activity / Stable** (v0.4.2 Jul 2023) |
| **Qabas** (`https://sina.birzeit.edu/qabas`, `https://aclanthology.org/2024.lrec-main.1170/`) | ~58K–60K lemmas (45K nominal, 12.5K verbal, 473 functional), ~16K roots (per third-party importer), POS, gender/number/person/voice; links 110 lexicons (~256K mappings) & 12 corpora. *No bundled full definitions* | CSV / lexicographic graph | Unverified exact MB in primary source (compact CSV for ~58K lemmas) | **CC BY 4.0** (`https://sina.birzeit.edu/resources/`) | **Yes** (with Birzeit/SinaLab attribution; do not scrape linked proprietary portals) | **Active** (LREC-COLING 2024; backs ALMA & QuranMorph 2025) |
| **CAMeL Morph MSA v1.0** (`https://github.com/CAMeL-Lab/camel_morph`, `https://aclanthology.org/2024.lrec-main.240/`) | 105,102 core lemmas (154,573 w/ Proper Nouns Annex), 62,272 stems, 14,726 prefixes, 12,724 suffixes; ~1.45B analyses / ~535M diacritizations (MSA + CA) | ALMOR 6-table DB (`camel_morph_msa_v1.0.db`), CSV specs | Unverified exact MB in paper (`calima-msa-r13` reference is 40.5 MB) | **DB/Specs: CC BY 4.0**; Code: **MIT** (`https://github.com/CAMeL-Lab/camel_morph/blob/main/LICENSE`) *(paper PDF is ELRA CC BY-NC 4.0)* | **Yes** (CC BY 4.0 with NYUAD attribution notice) | **Active** (continuously updated; GitHub active Nov 2026) |
| **Arabic_GNRA_Lexicon** (`https://github.com/CAMeL-Lab/Arabic_GNRA_Lexicon`, `https://aclanthology.org/2026.arabicnlp-main.7.pdf`) | Arabic Gender, Number, Rationality, and Aggregation morphosyntactic agreement features | Lexicon tables / Python scripts | Compact (exact MB unverified) | **MIT License** | **Yes** | **Active** (ArabicNLP 2026, updated Nov 2026) |
| **Kaikki.org Arabic (from enWiktionary)** (`https://kaikki.org/dictionary/Arabic/index.html`, `https://kaikki.org/dictionary/rawdata.html`) | 177,029 distinct Arabic forms (31.7K noun senses, 211.5K verb senses, 9.1K adj, 3.0K proper names), roots, vocalizations, inflections, **English glosses** | JSONL (`enwiktionary` raw `.gz`; compact mirror `https://github.com/tdulcet/compact-dictionaries`) | 827.9 MB (deprecated postprocessed); 2.9 GB raw `enwikt.gz`; 47.85 MiB compact JSON | **CC BY-SA 4.0 & GFDL** (Wiktionary dual license) | **Yes, ShareAlike** (derivative DB carries CC BY-SA 4.0; keep isolated from MIT/Apache code) | **Active** (regular dumps; postprocessed Arabic file marked **DEPRECATED** in favor of raw extract) |
| **Arabic Wiktionary (`arwiktionary`)** (`https://dumps.wikimedia.org/arwiktionary/20260701/`, `https://dumps.wikimedia.org/other/mediawiki_content_history/arwiktionary/`) | Native Arabic-language definitions, roots, patterns, examples *(not pre-extracted by Kaikki.org; exact current entry count unverified)* | MediaWiki XML `.bz2` / content-history dumps | **14.3 MB** (`20260701` pages-articles `.xml.bz2`) | **CC BY-SA 4.0 & GFDL** | **Yes, ShareAlike** (requires CC BY-SA 4.0 attribution & ShareAlike on compiled data) | **Active** (monthly dumps; legacy first-pass XML marked deprecated for content-history streams) |
| **Arabic WordNet v2 (OMW 1.4)** (`https://github.com/omwn/omw-data`, `https://omwn.org/omw1.html`) | 9,916–11,269 synsets, ~17.8K–23.5K words, 161,705 relations; **lacks Arabic glosses/examples** and has documented lemma errors | WN-LMF XML / TSV | **645 KB** (OMW release archive) | **CC BY-SA 3.0** (`https://github.com/omwn/omw-data/blob/main/wns/arb/LICENSE`, `https://creativecommons.org/licenses/by-sa/3.0/`) | **Yes, ShareAlike** | **Frozen / Legacy** (packaging refreshed Jan 2026; lexical content static) |
| **Arabic WordNet 4.1 (`arabic-wordnet-v4`)** (`https://github.com/Salah-Sal/arabic-wordnet-v4`) | 120,630 synsets, 136,041 lexical entries, 184,238 senses, 297,150 relations, Arabic definitions; full OEWN 2024 parity | WN-LMF 1.4 XML (`.xml.gz`) | **~11 MB** compressed | **CC BY 4.0** (derived from Open English WordNet) | **Yes** (audit translation quality before treating as normative Arabic authority) | **Active** (v4.1.0 released Mar 2026; single maintainer) |
| **OpenITI Corpus (Classical Lexicons)** (`https://github.com/OpenITI/RELEASE`, `https://zenodo.org/records/18613982`, `https://zenodo.org/records/17767721`) | Pre-modern texts including *Lisan al-Arab* (Ibn Manzur), *Al-Qamus al-Muhit* (al-Firuzabadi), *Mukhtar al-Sihah* (al-Razi, 3,218 roots per `https://github.com/tahaalrowaily/dhad`), *Maqayis al-Lugha*, *Mufradat al-Raghib* | OpenITI mARkdown UTF-8 text | **5.9 GB** full 2025.1.9 zip (`OpenITI_data_2025-1-9.zip`); individual lexicon sizes unverified in Zenodo metadata | **Corpus: CC BY-NC-SA 4.0**; Python `openiti` tooling: **MIT** (`https://github.com/OpenITI/openiti/blob/master/LICENSE`); underlying medieval texts: Public Domain | **NO for commercial/permissive bundling** (NC-SA restriction applies to OpenITI release files) | **Active** (v2025.1.9 published Feb 2026) |
| **Lane's *Arabic-English Lexicon* (Perseus XML)** (`https://github.com/laneslexicon/lexicon_xml`, `http://laneslexicon.github.io/`) | Exhaustive classical Arabic–English root lexicon synthesized from *Taj al-Arus*, *Lisan al-Arab*, and *Qamus* | TEI XML / SQLite | ~58 MB searchable PDFs (exact XML MB unverified) | Original 1863–93 text: Public Domain; Perseus XML: **CC BY-SA 3.0 / 4.0** | **Yes, ShareAlike** (verify XML headers; avoid NC forks such as `https://github.com/codectified/mindroots` CC BY-NC-SA 4.0) | **Stable / Archive** |
| **Aralex** (`https://aralex.mrc-cbu.cam.ac.uk/`, `https://doi.org/10.3758/BRM.42.2.481`) | MSA psycholinguistic frequencies (words, roots, patterns, family size) from 40M-word corpus | Web DB / gated download | Unverified (registration-gated) | **Unclear** ("GNU-like license", login-gated) | **NO** — non-standard, unclear license | **Stale** (2010; newer `SUBTLEX-AR` 2025 at `https://pubmed.ncbi.nlm.nih.gov/40011321/` also lacks verified open redistribution license) |
| **Al-Maktaba Al-Shamela Dumps** (`https://shamela.ws/`, `https://www.kaggle.com/datasets/mahmoudqaddoumi/arabic-library`) | Thousands of classical Islamic and linguistic works (e.g., 6,519 books in Kaggle CSV mirror) | Proprietary DB / SQLite / CSV mirrors | Multi-GB | **Mixed / Unclear** (medieval base texts public domain, but modern editions, *tahqiq* footnotes, and modern dictionaries are copyrighted) | **NO — DO NOT BUNDLE** (high copyright contamination risk) | Unofficial community dumps |
| **Al-Mu'jam al-Ghani (معجم الغني)** (`https://ar.wikipedia.org/wiki/%D9%85%D8%B9%D8%AC%D9%85_%D8%A7%D9%84%D8%BA%D9%86%D9%8A`, `https://aclanthology.org/2023.arabicnlp-1.29.pdf`) | ~30,000 modern/classical headwords, ~195,000 derivatives, full vocalization, examples (Dr. Abd al-Ghani Abu al-Azm, 2013/2019) | Commercial print / licensed digital | ~19 MB PDF; unofficial DB mirrors | **Copyrighted** (academic projects like Birzeit SALMA had to obtain explicit digitization licenses) | **NO — DO NOT BUNDLE** (ignore unofficial GPL wrapper repos lacking publisher rights) | Commercial print |
| **Al-Mu'jam al-Wasit (المعجم الوسيط)** (`https://shamela.ws/book/7028`) | Academy of the Arabic Language in Cairo modern dictionary (2nd ed. 1972 – 5th ed. 2011) | Print / commercial e-book | ~30.7–153 MB PDF | **Copyrighted** (Cairo Academy; no open license) | **NO — DO NOT BUNDLE** | Institutional print |
| **Al-Mu'jam al-Mu'asir (Omar 2008) & Hans Wehr (1979)** (`https://aclanthology.org/2023.arabicnlp-1.29.pdf`, `https://www.harrassowitz-verlag.de/title_2675.ahtml`) | Modern MSA monolingual (Omar) & Arabic–English (Harrassowitz, ~25K entries) dictionaries | Commercial print / licensed digital | ~25K entries (Hans Wehr) | **Copyrighted** (Harrassowitz actively sells Hans Wehr; SALMA needed explicit license for Omar) | **NO — DO NOT BUNDLE** | Commercial print |
| **KSAA Riyadh Dictionary / SIWAR** (`https://dictionary.ksaa.gov.sa/`, `https://siwar.ksaa.gov.sa/`) | 39 dictionaries, >330K entries, >340K meanings, >300K examples (MSA & specialized domains) | Web portal / Developer API | Online API only | **All Rights Reserved** (`© 2024 KSAA`; no open bulk redistribution license) | **NO — DO NOT SCRAPE OR BUNDLE** | **Active** (updated Apr 2026) |

### Restrictive Licensing Traps and Code-vs-Data Separation

Several public GitHub projects bundle copyrighted modern lexicons—including *Al-Mu'jam al-Ghani*, *Al-Mu'jam al-Wasit*, *Al-Mu'jam al-Mu'asir*, and *Hans Wehr*—inside repositories carrying a `GPL-3.0` file (notably `https://github.com/wizsk/mujamalat` and `https://github.com/wizsk/arabic_lexicons`, which pack 11 dictionaries into a ~50 MB compressed SQLite archive). Placing a GPL license on application code does not confer redistribution rights over third-party copyrighted dictionary text. Separately, `https://github.com/arnizamani/arabic-dict-mcp/blob/main/README.md` (`https://glama.ai/mcp/servers/arnizamani/arabic-dict-mcp`) documents the **copyleft data asymmetry**: its MCP server code is MIT-licensed, yet distributing a pre-built `arabic.db` compiled from `linuxscout/arramooz` triggers GPL obligations on the distributed database.

To keep **Lisan_MCP** legally clean and commercially safe on GitHub, enforce a strict three-tier license boundary:

1. **Repository Source Code & Clean-Room Rules (`Apache-2.0`, `https://www.apache.org/licenses/LICENSE-2.0`)**: License the Rust MCP server, the Python ETL/compiler scripts, the `SKILL.md` workflow, and all newly authored plain-Arabic orthography, punctuation, and grammar rule packs under `Apache-2.0` (matching `rmcp` and `Nahw`). Never commit raw third-party lexicon dumps to Git.
2. **Permissive Core Lexical Release Pack (`CC BY 4.0` + `MPL-1.1` + `MIT`)**: Publish an optional pre-compiled starter SQLite artifact via GitHub Releases built strictly from **CAMeL Morph MSA v1.0** (`CC BY 4.0`), **Qabas** (`CC BY 4.0`), **Arabic_GNRA_Lexicon** (`MIT`), **Ayaspell** (elected under `MPL-1.1`), and audited subsets of **Arabic WordNet 4.1** (`CC BY 4.0`), accompanied by a machine-readable `DATA_LICENSES.json` manifest and `NOTICE` file. This completely avoids GPL copyleft propagation and non-commercial restrictions.
3. **User-Run Local Ingestion Scripts (Fetched Directly by End Users)**: For **ShareAlike** (`arwiktionary` / Kaikki `CC BY-SA 4.0`, Lane's Perseus XML `CC BY-SA`), **Copyleft** (`Arramooz` GPL, `LanguageTool` LGPL-2.1 rules), or **Non-Commercial** (`OpenITI` v2025.1.9 `CC BY-NC-SA 4.0` classical lexicons) datasets, ship deterministic local CLI commands (such as `python scripts/fetch_packs.py --pack openiti-classical --accept-nc-license`) that download SHA-256-verified upstream archives onto the user's Windows machine and merge them into the local SQLite database with per-row `source_id` and `license_spdx` provenance. Where commercial-compatible classical lexicons are needed, prefer clean public-domain editions digitized under CC BY-SA on Arabic Wikisource (such as the 1911 *Mukhtar al-Sihah* digitization at `https://ar.wikisource.org/wiki/%D9%85%D9%84%D9%81:Mukht%C4%81r_al-%E1%B9%A3i%E1%B8%A5%C4%81%E1%B8%A5_(al-Ma%E1%B9%ADba%CA%BBah_al-Kull%C4%AByah,_1911).pdf`) rather than NC-encumbered corpora.

---

## 2. Arabic Spellcheckers, Morphological Analyzers, and Diacritizers

A verification engine that never fabricates corrections must draw a hard boundary between **pure rule/lexicon engines** (100% deterministic, zero hallucination, context-free) and **statistical or lightweight neural ONNX models** (probabilistic, required only when context is indispensable—such as diacritizing unvocalized homographs or inferring unwritten syntactic case endings). Note also that primary papers for several legacy Arabic toolkits do not report standardized runtime RAM or throughput benchmarks; where empirical measurements are missing from primary sources, that gap is marked explicitly below rather than papered over.

### Comparison of Deterministic Engines, Statistical Tools, and Lightweight Local Neural/ONNX Models

| Tool / Model & Primary URL | Paradigm | Capabilities & Verified Accuracy | Offline Disk Size, Speed & Memory Footprint | Ecosystem & Exact License | Clean Offline Windows 10/11 (x64)? |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **CAMeL Morph MSA v1.0** (`https://github.com/CAMeL-Lab/camel_morph`, `https://aclanthology.org/2024.lrec-main.240.pdf`) | **Pure Rule / Lexicon (Deterministic)** | Out-of-context analyzer & generator (105K–154K lemmas, 62K stems); **95.9% PATB-Train recall** (94.5% unique types); **2.3% MSA / 1.5% CA token OOV** (36% / 38% lower OOV than SAMA/CALIMA) | Exact DB MB & runtime RAM not reported in paper (`calima-msa-r13` reference is 40.5 MB) | Python DB Maker (**MIT**); DB (**CC BY 4.0**) *(note: native Python usage currently requires a `camel_tools` fork; direct 6-table ETL in Option C bypasses this)* | **Yes** (especially when compiled into Rust/SQLite lookup tables) |
| **CAMeL Tools v1.6.0** (`https://github.com/CAMeL-Lab/camel_tools`, `https://aclanthology.org/2020.lrec-1.868/`) | **Hybrid** (Deterministic Analyzer + MLE / BERT Disambiguator) | PATB MSA (Diab et al. splits): **MLE** (DIAC 78.4%, LEX 95.7%, POS 95.5%, FULL 70.0%, ATB 99.0%); **Multitask/BERT** (DIAC 90.9%, LEX 95.4%, POS 97.2%, FULL 89.0%, ATB 99.4%) | Data packs: `morphology-db-msa-r13` **40.5 MB**, `disambig-mle-msa-r13` **88.7 MB**, `ner-arabert` **541.6 MB**; speed/RAM benchmarks absent from LREC 2020 paper | Python 3.11–3.14 (**MIT** code, `https://github.com/CAMeL-Lab/camel_tools/blob/master/LICENSE`; `calima-msa-r13` DB is **GPL v2**) | **Partial friction**: requires **Rust compiler** to install; **`camel-kenlm` excluded on Windows** (`platform_system!="Windows"`) |
| **Hunspell-AR / Ayaspell** (`https://github.com/linuxscout/ayaspell`, `https://sourceforge.net/projects/hunspell/`) | **Pure Rule / Lexicon (Deterministic)** | Affix-compressed spellchecking; misses high-frequency real-word errors (`الغده`, `المدرسه`, `على/علي`) | 1.0–1.3 MB compressed (~3.9 MB installed); **suggestion generation documented as slow** on complex affixes | C++ (`hunspell`) or Rust crates `spellbook` v0.1.0 (`https://crates.io/crates/spellbook/0.1.0`, alpha, no suggest API yet) / `zspell` (`https://crates.io/crates/zspell`, unstable suggest perf); **GPL/LGPL/MPL** | **Yes** (native C++ or pure Rust) |
| **PyArabic v0.6.15** (`https://pypi.org/project/PyArabic/`, `https://github.com/linuxscout/pyarabic`) | **Pure Rule (Deterministic)** | Script/letter classification (sun/moon, hamzas, harakat stripping/comparison, unshaping, tokenization) | **126.4 KB** wheel; pure Python (runtime RAM not benchmarked; minimal) | Pure Python (**GPL**) | **Yes** (zero native deps; suitable for offline build scripts only) |
| **Qalsadi v0.5.1** (`https://pypi.org/project/qalsadi/`, `https://github.com/linuxscout/qalsadi`) | **Pure Rule / Lexicon (Deterministic)** | Out-of-context morphology & lemmatization using `Arramooz` SQLite + `Qutrub` verb conjugator | **268.5 KB** wheel + 6.3 MB `arramooz-pysqlite`; relies on memory/Pickle/CodernityDB cache for speed (no formal RAM benchmark) | Pure Python + SQLite (**GPL**) | **Yes** (pure Python; active release Jul 2025) |
| **Ghalatawi v0.1** (`https://github.com/linuxscout/ghalatawi`, `https://pypi.org/project/ghalatawi/`) | **Pure Rule / Regex (Deterministic)** | Autocorrect wordlist + regex for hamza errors, missing dots (`ي`/`ة`), punctuation & `و` spacing | Tiny pure-Python package (exact size/RAM unbenchmarked) | Pure Python (**GPL**) | **Yes** (use as conceptual rule reference, not a runtime GPL dep) |
| **Naftawayh v0.3** (`https://github.com/linuxscout/naftawayh`, `https://pypi.org/project/Naftawayh/`) | **Pure Rule (Heuristic)** | Coarse noun/verb/stopword tagging via affix patterns | Tiny pure-Python package | Pure Python (**GPL**) | **Yes**, but **stale (8+ years without updates)**; superseded by Qalsadi/ALMA |
| **AlKhalil Morpho Sys 2** (`http://alkhalil.oujda-nlp-team.net/AlKhalil-MorphoSys.php`, `https://doi.org/10.1016/j.jksuci.2016.05.002`) | **Pure Rule / Lexicon (Deterministic)** | >99% lexical coverage (7,502 verb roots, 7,692 noun roots, 20,603 proper nouns); out-of-context stems, roots, patterns; CATT diacritization: **14.23% CE DER** | v1 download **6.5 MB**; JVM runtime RAM not published | Java JAR (**License unclear on upstream page**; derivatives like `https://github.com/bounmed/jawhar` cite **GPLv3**) | **Requires JRE/JVM** on Windows (adds runtime friction) |
| **BAMA 1.0 / AraMorph** (`https://catalog.ldc.upenn.edu/LDC2002L49`) | **Pure Rule / Lexicon (Deterministic)** | 82,158 stems (~38.6K lemmas), 299 prefixes, 618 suffixes | Compact tables (no formal speed/RAM benchmark) | Perl/Java; BAMA 1.0 derivative **GPL v2** (BAMA 2.0 `LDC2004L02` & SAMA 3.1 `LDC2010L01` are **commercial LDC**) | **Legacy / Obsolete** — superseded by `CAMeL Morph MSA v1.0` |
| **LanguageTool Arabic 6.6** (`https://github.com/languagetool-org/languagetool`, `https://dev.languagetool.org/languages`) | **Pure Rule (XML + Java)** | **450 XML grammar/style rules + 16 Java rules** + spellcheck (upstreamed from `https://github.com/linuxscout/fareh`) | Standalone fork zip **~191.3 MB** (`LibreGrammar` 5.0 reference); JVM memory overhead unbenchmarked | Java (**LGPL-2.1-or-later**; `Fareh` is **GPL**) | **Requires JVM**; unsuitable as lean MCP runtime, valuable for rule auditing |
| **SinaTools / ALMA (2024)** (`https://github.com/SinaLab/sinatools`, `https://sina.birzeit.edu/alma/`, `https://arxiv.org/html/2411.01523v1`) | **Hybrid** (Precomputed Frequency Hashmap + Optional BERT OOV) | Lemmatization **90.48–90.5%**, POS **93.8%** (hashmap) to **97.5%** (with BERT OOV fallback) on ATB/SALMA; backed by `Qabas` | **32,000 tokens/sec** on 24-CPU server (hashmap lookup); RAM footprint not published | Python (**MIT** code; **CC BY 4.0** Qabas) | **Yes** (hashmap design translates directly into Rust/SQLite) |
| **Mishkal v0.4.1** (`https://pypi.org/project/mishkal/`) | **Rule + Statistical Collocations** | Diacritization via `Qalsadi` + `Tashkeela`; CATT benchmark: **16.48% CE DER / 60.84% CE WER** | **789.5 KB** wheel (+ dependencies); speed/RAM unbenchmarked | Python (**GPL**) | **Yes**, but **stale (Jul 2021)** and low accuracy |
| **Farasa (QCRI)** (`https://alt.qcri.org/farasa/`, `https://github.com/MagedSaeed/farasapy`, `https://aclanthology.org/N16-3003.pdf`) | **Statistical (SVM-Rank)** | Fast segmentation, lemmatization, POS (20 tags), diacritization (**17.83% CE DER** on CATT) | **~200 MB** zipped Java binaries; "orders of magnitude faster" than MADAMIRA/Stanford (no RAM spec) | Java (**Strictly Research-Only / Non-Commercial**; Python wrapper MIT) | **Do NOT use** (non-commercial license disqualifies open-source distribution + JVM) |
| **CATT + `tashkeel-rs` (2024–2026)** (`https://github.com/abjadai/catt`, `https://github.com/ieasybooks/tashkeel-rs`, `https://arxiv.org/html/2407.03236v3`) | **Neural ONNX Character Tagger** | Zero letter hallucination; CATT benchmark: **8.76% CE DER (EO)** / **8.62% (ED)** — outperforms cloud GPT-4 (9.52%) | Native Rust CPU inference via ONNX Runtime (`ort`), `--offline` flag, chunked processing (exact ONNX MB/RAM unverified in README) | CATT weights: **Apache-2.0** (relicensed from CC BY-NC); `tashkeel-rs`: **MIT** | **Yes** — prebuilt Windows x64 archives (needs Microsoft VC++ v14 x64 Redistributable) |
| **tashkeel-nano (`1p1m`)** (`https://github.com/ahmadmhmdsy/tashkeel-nano`, `https://huggingface.co/ahmadsy/tashkeel-nano-1p1m-commercial`) | **Ultra-Tiny Neural ONNX** | **1.08M params**, canonical NFC output; 3-gate mean DER **11.51%** (Fadel 5.20%, Sadeed25 11.71%, WikiNews14 17.64%) | **4.81 MB ONNX graph** (4.15 MiB FP32); browser/CPU-capable | Code: **MIT**; commercial weights: **Apache-2.0** | **Yes** (pure ONNX Runtime CPU) |
| **Tashkeel-v4** (`https://huggingface.co/ahmedsamirtarjama/Tashkeel-v4`) | **Neural (MARBERTv2 + BiLSTM + CRF)** | SOTA diacritization: **1.40% DER** (SadeedDiac-25), **6.56% CE DER** (CATT paper set), 0% letter alteration | ~171M params (v3 reference, FP32); GPU throughput 34–111 sent/s (CPU unbenchmarked) | **Non-Commercial Research-Only** (`tashkeel-research-only`) | **Do NOT bundle** (license disqualifies general open-source use) |
| **CAMeL-Lab Text-Editing (`SWEET`/`SWEET2`, ACL 2025)** (`https://github.com/CAMeL-Lab/text-editing`, `https://aclanthology.org/2025.acl-long.875.pdf`) | **Neural Sequence-Tagging GEC** | Subword edit tagger (`BertForTokenClassification`); **80.5 F0.5** QALB-14, **80.3** QALB-15 L1, **83.1** ZAEBUC (beats GPT-4o) | **>6x faster** (up to 19x single-pass) than Seq2Seq AraBART; ONNX INT8 export size not published by authors | Python/PyTorch (**MIT** code & HF weights, `https://github.com/CAMeL-Lab/text-editing/blob/master/LICENSE`) | **Yes** (as opt-in Phase 3 quantized ONNX CPU sidecar) |
| **tinyfix-ar** (`https://huggingface.co/ali77a/tinyfix-ar`) | **Tiny Neural ONNX Context Corrector** | 8.9M-param BiGRU (64-dim word vectors, 2x512 GRUs); evaluated on QALB-14/15 & ZAEBUC *(exact metric column headers require card verification)* | **9.0 MB INT8 `model.onnx`** (14 MB folder); CPU speed/RAM unverified in card snippet | **MIT** *(Caveat: trained on QALB-2014 text with unstated upstream license per `https://clavierarabe.ai/contextual/NOTICE.txt`)* | **Yes** (audit training-data compliance before shipping) |
| **Rust Arabic Crates (`dhad`, `arabic`, `libtashkeel`, `foma`)** (`https://crates.io/crates/dhad`, `https://lib.rs/crates/arabic`, `https://github.com/mush42/libtashkeel`) | **Pure Rust Utilities & ONNX** | `dhad` v1.2.2 (canonical identity, NFC, diacritic-order invariance, digit/presentation folding); `arabic` v0.2.0 (shaping/norm); `foma` v0.5.2 (FSTs). **No verified Rust crates or Arabic NLP engines named `Mazen` or `Arrab` exist on crates.io or GitHub.** | `arabic` 75 KB; `libtashkeel_base` 4.13 MiB; native zero-GC Rust overhead | `dhad` (**MIT**), `arabic` (**Apache-2.0**), `libtashkeel` (**MIT**), `foma` (**Apache-2.0**) | **Yes** — compiles natively into single Windows x64 `.exe` |

### Separating Deterministic Core Engines from Neural Context Models

Empirical diacritization benchmarks on the CATT dataset illustrate precisely where deterministic rule engines plateau and where lightweight, permissively licensed local neural taggers become necessary.



Two architectural design principles follow from these benchmarks. First, **Phases 1 and 2 should stay 100% deterministic**: for orthography, punctuation, common errors, lexical lookups, and out-of-context morphological decomposition (roots, patterns, affixes, lemmas), deterministic tables compiled from **CAMeL Morph MSA v1.0**, **Qabas**, and **Ayaspell** guarantee zero hallucination and exact source traceability. Even CAMeL Tools' own statistical unigram MLE disambiguator drops to 78.4% diacritization and 70.0% full-feature accuracy on PATB because context-free statistics cannot recover syntactic case endings, even while out-of-context lemma lookup (`LEX`) remains at 95.7%. Second, **when opt-in contextual diacritization is added in Phase 3, favor character-tagging ONNX models over generative rewriters**: both `CATT Encoder-Only` (Apache-2.0 via `tashkeel-rs`) and `tashkeel-nano-1p1m` (4.81 MB Apache-2.0) classify one diacritic label per input character, structurally guaranteeing **0% letter alteration**—whereas generative LLMs like GPT-4 and Command R+ silently altered underlying Arabic letters in 11 and 77 CATT evaluation sentences respectively.

---

## 3. Structured Arabic Orthography, Punctuation, Common Errors, and Grammar Rules

To deliver verifiable, plain-Arabic explanations rather than bare red underlines, **Lisan_MCP** should anchor its rule schema on two open academic error taxonomies. For compact machine-readable error tags compatible with standard Arabic GEC benchmarks, adopt the **ARETA** taxonomy (Belkebir & Habash, CoNLL 2021, `https://aclanthology.org/2021.conll-1.47.pdf`, MIT repo `https://github.com/CAMeL-Lab/arabic_error_type_annotation`), which extends the Arabic Learner Corpus (ALC) tagset into 7 classes and 26 tags (`OA`, `OH`, `OW`, `OT`, `OC`, `OD`, `OM`, `ON`, `OR`, `OS`, `MI`, `MT`, `XC`, `XF`, `XG`, `XM`, `XN`, `XT`, `SF`, `SW`, `PC`, `PM`, `PT`, `MG`, `SP`). For learner-facing plain-Arabic pedagogical explanations, align rule IDs with the hierarchical **ArabiGEE** taxonomy (Elhady, Kallas, Habash & Alhafni, `https://arxiv.org/abs/2606.10765` v2 Nov 2026, EACL 2027 Findings, `https://github.com/mbzuai-nlp/arabigee`), which structures errors across four dimensions (**Orthographic, Morphological, Syntactic, Lexical**) into **28 error types, 177 correction types, and 374 explanation types**. Crucially, ArabiGEE captures cross-dimensional dependencies—for example, separating the orthographic rule placing a medial hamza on `و` when voweled with *damma* from the syntactic rule requiring nominative case on a verb's subject. *(License caveat: the ArabiGEE arXiv paper does not specify a license; audit `mbzuai-nlp/arabigee`'s `LICENSE` file before copying any wording verbatim, or author original Apache-2.0 Arabic templates aligned to its taxonomy structure.)*

### Precision-Tiered Orthography Rules (الإملاء)

Every rule in Lisan_MCP should carry a strict confidence tier—**`A_UNCONDITIONAL`** (context-free, ≥98.5% precision) or **`B_CONTEXT_GATED`** (morphology- or pattern-gated, ≥95% precision)—with explicit false-positive blocklists so native writers are never nagged on valid homographs or classical spellings.

| Rule Family & ARETA Tag | Deterministic Verification Mechanism | High-Precision Examples (Wrong → Right) | Plain-Arabic Explanation Template (`rule_explanation_ar`) | Guardrails Against False Positives |
| :--- | :--- | :--- | :--- | :--- |
| **همزة الوصل والقطع** (`OH`) | Morphological pattern matching on Form VIII (`افتعال`), Form X (`استفعال`), Form VII (`انفعال`), triliteral imperatives (`افعل`), 10 classical wasl nouns (`ابن، ابنة، اثنان، اثنتان، امرؤ، امرأة، اسم، است، ايم، ايمن`) vs Form IV (`أفعل/إفعال`), particles (`إلى، إنَّ، أنَّ، أو، إذا`), and non-wasl nouns | `إقتصاد→اقتصاد`، `إستخدام→استخدام`، `إختبار→اختبار`، `إبن→ابن`، `إقرأ→اقرأ`؛ `الى→إلى`، `اذا→إذا`، `اجراءات→إجراءات`، `ادارة→إدارة` | «تُكتب همزة وصل بلا همزة (ا) لأنها مصدر فعل خماسي أو سداسي (أو من الأسماء العشرة السماعية)؛ وللتثبت أضف (و) قبلها فتسقط في النطق: واستخدام.» / «تُكتب همزة قطع (أ/إ) لأنها حرف أو مصدر فعل رباعي (أفعل ← إفعال).» | **Blocklist ambiguous stems**: `اصفر` (verb *became yellow* vs adj `أصفر`), `اخطر` (imperative vs comparative `أخطر`), `اقدم` (imperative vs `أقدم`), `اخر` (`آخر` vs `أخّر`). Never auto-flag without context. |
| **الهمزة المتوسطة** (`OH`) | Vowel-strength hierarchy (`الكسرة > الضمة > الفتحة > السكون`) verified on vocalized inputs and high-frequency MSA stems (open hamza after long `ا` sits on line: `قراءة، إجراءات، عباءة`; after silent `ي` sits on nabira: `بيئة، هيئة، خطيئة`) | `مسئلة→مسألة`، `إجرائات→إجراءات`، `قرأة→قراءة`، `هيأة→هيئة`، `خطيأة→خطيئة` | «تُكتب الهمزة المتوسطة وفق قاعدة أقوى الحركتين (الكسرة ثم الضمة ثم الفتحة ثم السكون)، وتُكتب مفتوحةً على السطر إذا سبقتها ألف مدّ (قراءة)، وعلى نبرة إذا سبقتها ياء ساكنة (بيئة).» | **Respect accepted doublets**: permit both `مسؤول`/`مسئول`, `شؤون`/`شئون`, `مئة`/`مائة`; flag only via document-wide consistency checks (`style` tier) if both variants mix in one text. |
| **الهمزة المتطرفة والتنوين** (`OH`) | Inspect character preceding final hamza (`ي/و/ا` or sukoon → on line `ء`: `شيء، دفء، ضوء، جزء، سيء`); tanween-fath joining rule (`شيئًا، عبئًا، دفئًا` on nabira when preceding letter joins vs `جزءًا، بدءًا، ضوءًا` on line; omit extra alif after alif: `مساءً` not `مساءاً`) | `شيئ→شيء`، `دفئ→دفء`، `مساءاً→مساءً`، `سماءاً→سماءً`، `شئ→شيء`، `سيئ→سيء` | «تُكتب الهمزة المتطرفة على السطر إذا سبقها حرف ساكن (شيء، دفء)، ولا تُزاد ألف بعد همزة متطرفة مسبوقة بألف عند تنوين النصب (مساءً).» | Require lexicon verification so valid kasra-preceded forms (`مبتدئ`, `ممتلئ`, `يكافئ`) are never caught by naive suffix regexes. |
| **التاء المربوطة مقابل الهاء** (`OT`) | Lexicon-backed check **strictly** for unambiguous feminine singular nouns/adjectives (`ة`) that have no valid `noun + ـه` (3sg.m pronoun) or `verb + ـه` parse | `المدرسه→المدرسة`، `الغده→الغدة`، `الكفايه→الكفاية`، `الجامعه→الجامعة`، `اللة→الله` | «يجب أن تنتهي الكلمة بتاء مربوطة (ة) لأنها اسم مفرد مؤنث تُنطق هاءً عند الوقف وتاءً عند الوصل (مدرسةُ الحي).» | **Strict morphological blocklist**: never auto-flag forms with valid `ـه` parses (`عينه`, `مساعده`, `سنه`, `مكتبه`, `ابنه`, `وجهه`, `مياه`, `اتجاه`, `علية/عليه`). |
| **الألف المقصورة مقابل الياء والألف الطويلة** (`OA`) | Closed-set function words (`في، التي، الذي، اللاتي، إلى، على، حتى، متى، لدى`) plus lexicon-checked root/length rules (triliterals follow `و→ا` vs `ي→ى`, e.g. `عصا/رمى`; >3-letter forms take `ى` unless preceded by `ي`, e.g. `مستشفى` vs `قضايا`) | `فى→في`، `التى→التي`، `الذى→الذي`، `أحدى→إحدى`، `مستشفي→مستشفى`، `فتا→فتى` | «تُكتب الياء المنقوطة (ي) في الحروف والأسماء الموصولة المنتهية بياء ممدودة (في، الذي، التي)، وتُكتب الألف اللينة مقصورةً (ى) في غير الثلاثي ما لم تُسبق بياء (مستشفى ← ى، قضايا ← ا).» | **Never auto-flag minimal pairs**: `علي` (proper name vs `على`), `عصى` (verb vs noun `عصا`), `يحيا` (verb) vs `يحيى` (proper name). |
| **الألف الفارقة** (`OW`) | Morphological check separating plural verb `واو الجماعة` (requires `ا`: `كتبوا، لم يذهبوا`) from root-final `و` (`أرجو، ندعو، يدعو`) and construct masculine plural nouns (`معلمو، مهندسو`) | `كتبو→كتبوا`، `أرجوا→أرجو`، `ندعوا→ندعو`، `معلموا المدرسة→معلمو المدرسة` | «تُزاد الألف الفارقة بعد واو الجماعة في الأفعال فقط للتفريق بينها وبين الواو الأصلية (أرجو، ندعو) وواو جمع المذكر السالم المضاف (معلمو).» | `أرجوا`/`نرجوا` are unconditionally wrong (1st-person verbs never take `واو الجماعة`); `يدعوا` is valid in plural subjunctive/jussive (`لن يدعوا`), so gate it on preceding subjunctive/jussive particles. |
| **الضاد مقابل الظاء** (`OR`) | Lexicon-verified OOV check anchored on the small closed set of Arabic `ظ` roots (such as `ظفر، ظهر، ظل، ظلم، ظن، نظم، نظر، حفظ، حظر، لحظ، لفظ، عظُم، ظرف`) | `الضهيرة→الظهيرة`، `ظابط→ضابط`، `قرظ→قرض`، `أضافر→أظافر` | «الضاد والظاء حرفان متمايزان مخرجًا ومعنى؛ الصواب المعجمي هنا (الظهيرة/ضابط) وفق الجذر المعتمد.» | **Never auto-flag valid minimal pairs** (`ضل` *strayed* vs `ظل` *remained/shadow*; `حضر` vs `حظر`; `بيض` vs `بيظ`). |
| **ال الشمسية والقمرية والحروف المضعفة/المحذوفة** (`OM`/`OD`) | Verify `لـ + الـ` elision on `ل`-initial nouns (`للغة` not `لللغة`/`لاللغة`), relative pronouns (`الذي/التي/الذين` single lam vs `اللذان/اللتان/اللاتي` double lam), and sun-letter shadda only on heavily vocalized text | `لللغة→للغة`، `اللذي→الذي`، `الذان→اللذان`، `الشَمس→الشَّمس` (vocalized only) | «عند دخول لام الجر على اسم معرف بـ(ال) يبدأ بلام تُحذف ألف (ال) فتُكتب بلامين فقط (للغة)، كما تُكتب (الذي، التي، الذين) بلام واحدة، و(اللذان، اللتان) بلامين.» | Check sun-letter shadda only when input diacritic density exceeds 40%, and exempt Quranic/classical protected spans. |

### Punctuation, Typography, and Unicode Hygiene

Modern Arabic punctuation standards trace directly to **Ahmed Zaki Pasha's 1912 treatise** (*al-Tarqim wa-Alamatuhu fi al-Lugha al-Arabiyya*, 1330 AH), while deterministic spacing rules are codified in **Ghalatawi**, **ArabiGEE**, and **Arabic Wikipedia's orthography bot rules**. Lisan_MCP can deterministically verify four high-precision typographic checks: replacing Latin `,`, `;`, and `?` adjacent to Arabic letters with Arabic `،` (`U+060C`), `؛` (`U+061B`), and `؟` (`U+061F`) while exempting numbers (`3,500`), URLs, and code spans (`PC`); removing spaces *before* punctuation (`قال :` → `قال:`), enforcing a single space *after* punctuation, and flagging duplicated marks (`،،`) (`PT`/`PM`); enforcing attachment of coordinating `و` to the immediately following Arabic word (`الخبز و الحليب` → `الخبز والحليب`, `SP`, explaining «يجب ألّا تُكتب مسافة بعد واو العطف لأنها تتصل بالكلمة التي تليها مباشرةً»—while preserving spaces before embedded Latin acronyms like `و API`); and flagging Unicode contamination such as stray Presentation Forms (`U+FB50–FEFF`), invisible BOM/ZWJ artifacts, non-canonical shadda+haraka ordering, and Persian/Urdu keyboard homoglyphs (`ک` `U+06A9` instead of Arabic `ك` `U+0643`, and `ی` `U+06CC` instead of Arabic `ي` `U+064A`).

### Common Arabic Writing Mistakes (الأخطاء اللغوية الشائعة) and Copyright Boundaries

Curating `قل ولا تقل`-style common-error rules requires separating **non-copyrightable linguistic rules** from **copyrighted modern prose and examples**. The table below classifies open-license rule corpora versus copyrighted reference authorities.

| Source & URL | Content Type | Copyright / License Status | Permitted Integration into Lisan_MCP |
| :--- | :--- | :--- | :--- |
| **LanguageTool Arabic `grammar.xml`** (`https://github.com/languagetool-org/languagetool`, `https://dev.languagetool.org/languages`) | 450 XML rules + 16 Java rules covering common mistakes, style, and repetitions | **LGPL-2.1-or-later** | Inspect for rule coverage or load via separate LGPL data pack; do not paste XML verbatim into Apache-2.0 source files. |
| **Fareh** (`https://github.com/linuxscout/fareh`) | Machine-readable database of Arabic common errors (`ArabicCommunErrors0.2.ods`, `replaces.txt`, `masdars.csv`) | **GPL** | User-fetched optional GPL pack only, or clean-room rule authoring. |
| **Arabic Wikipedia Common Misspellings** (`https://ar.wikipedia.org/wiki/%D9%88%D9%8A%D9%83%D9%8A%D8%A8%D9%8A%D8%AF%D9%8A%D8%A7:%D9%82%D8%A7%D8%A6%D9%85%D8%A9_%D8%A7%D9%84%D8%A3%D8%AE%D8%B7%D8%A7%D8%A1_%D8%A7%D9%84%D8%A5%D9%85%D9%84%D8%A7%D8%A6%D9%8A%D8%A9_%D8%A7%D9%84%D8%B4%D8%A7%D8%A6%D8%B9%D8%A9`) | Community-vetted replacement pairs with explicit notes on ambiguous exceptions | **CC BY-SA 4.0** (Wikipedia default) | User-fetched CC BY-SA pack with Wikipedia attribution. |
| **Classical *Lahn al-Amma* Treatises** (Al-Kisa'i, *Ma Talhan fihi al-Amma*; al-Hariri, *Durrat al-Ghawwas*; Ibn Hisham, *al-Madkhal ila Taqwim al-Lisan*) | Foundational classical treatises on common linguistic errors | **Public Domain** (underlying medieval texts) | Safe to quote and cite directly in rule explanations (verify public-domain transcription free of modern editorial notes). |
| **Modern Authorities & Media Guides** (Mustafa Jawad *Qul wa-la Taqul* 1970/2001; al-Adnani *Mu'jam al-Akhta' al-Sha'i'a* 1973; Cairo Academy *Kitab fi Usul al-Lugha*; Al Jazeera *Asrar al-Lugha* `https://institute.aljazeera.net/ar/media-tips/%D8%A3%D8%B3%D8%B1%D8%A7%D8%B1-%D8%A7%D9%84%D9%84%D8%BA%D8%A9-%D8%A7%D9%84%D8%AE%D8%B7%D8%A3-%D9%88%D8%A7%D9%84%D8%AE%D8%A7%D8%B7%D8%A6` & *Uktub Sah*) | Prescriptive journalism and academic usage guidance | **Copyrighted** | **Cite as bibliographic authority only**; author original clean-room Apache-2.0 rules/examples, separating undisputed errors (`الخطأ` vs `الخاطئ`) from Academy-legalized style debates (`المديرون/المدراء`, `تقييم/تقويم`). |

### High-Precision Deterministic Grammar Rules (النحو)

Although full Arabic syntax requires dependency parsing, several morphosyntactic constructions manifest as **overt orthographic letter changes** rather than omitted short vowels, making them deterministically verifiable at high precision once Phase 2 morphological features (`POS`, `gender`, `number`, `definiteness`, `case_letter`) are available from `CAMeL Morph MSA v1.0` and `Arabic_GNRA_Lexicon`:

| Grammar Rule Family | Deterministic Structural Pattern | High-Precision Examples (Wrong → Right) | Precision Guardrail |
| :--- | :--- | :--- | :--- |
| **العدد والمعدود (Number–Gender Agreement)** | 3–10 reverse gender polarity against singular lemma's lexical gender (`Arabic_GNRA_Lexicon`); 11–12 direct gender match; overt case on decades (`20–90`) and duals after prepositions | `ثلاثة مقالات→ثلاث مقالات`، `خمس طلاب→خمسة طلاب`، `أحد عشر طالبة→إحدى عشرة طالبة`، `في عشرون يومًا→في عشرين يومًا` | Require unambiguous singular-lemma gender; skip dual-gender nouns (`طريق`, `سبيل`, `سوق`) and complex compound numerals where context spans multiple clauses. |
| **حذف نون المثنى وجمع المذكر السالم عند الإضافة** | Indefinite sound masculine plural (`ـون/ـين`) or dual (`ـان/ـين`) followed immediately by a definite noun (`الـ`), **gated on nominal/prepositional context** | `من مهندسين المشروع→من مهندسي المشروع`، `معلمون المدرسة→معلمو المدرسة`، `طالبا/طالبان الجامعة→طالبا الجامعة` | **Crucial VSO guardrail**: suppress immediately after transitive verbs! In `زار مهندسون المشروع`, `مهندسون` is the indefinite subject and `المشروع` is the direct object—valid syntax, NOT `إضافة`. |
| **الإعراب بالحروف بعد حروف الجر وإنَّ وكان** | Preposition (`من/إلى/عن/على/في/بـ/لـ`) + nominative plural (`ـون`), dual (`ـان`), or Five Nouns (`أخوك/أبوك/ذو`); `إنَّ/أنَّ/لعلَّ/ليتَ/لكنَّ` + immediate nominative overt noun; `كان/أصبح/ليس` + immediate definite accusative plural (`ـين`) + accusative predicate | `من المسلمون→من المسلمين`، `إلى أخوك→إلى أخيك`، `إنَّ المسلمون→إنَّ المسلمين`، `أنَّ الطالبان→أنَّ الطالبين`، `كان المهندسين حاضرين→كان المهندسون حاضرين` | Exempt `إنَّما/أنَّما/لكنَّما` where `ما الكافة` cancels accusative government; exempt dual/plural tokens that also analyze as singular stems ending in `ون/ان` (e.g., `فنون`, `ديوان`, `إنسان`). |
| **التراكيب النحوية واللغوية الثابتة** | Deterministic multi-word patterns: `سوف لن` (conflicting affirmative/negative future particles) and `الغير` + adjective (marked `style_prescriptive`) | `سوف لن يحضر→لن يحضر`، `الغير مقبول→غير المقبول` | Exempt standalone `الغير` functioning as a classical noun meaning "the other" (e.g., `احترام الغير`, `حقوق الغير`). |

### What Cannot Be Checked Reliably by Deterministic Rules Alone

Preserving user trust requires an explicit architectural boundary defining what Lisan_MCP's rule engine must **refuse to guess**. Unvocalized Arabic omits case-ending short vowels (*i'rab*) on singular nouns and broken plurals (`كتب الطالبُ الدرسَ` vs `كتب الطالبَ الدرسُ`), making non-letter case errors invisible to surface rules. Similarly, context-dependent real-word homographs (`على` preposition vs `علي` proper name; `عينه` *his eye/itself* vs `عينة` *sample*; `سنه` *his tooth/he enacted* vs `سنة` *year*; `ضل` vs `ظل`) cannot be resolved without contextual disambiguation.

At the clause level, long-distance agreement across intervening relative clauses or prepositional phrases (`الطلاب الذين حضروا المؤتمر العلمي... كان/كانوا`) demands full dependency parsing (such as `CamelParser2.0`, `https://github.com/CAMeL-Lab`, `https://www.researchgate.net/publication/361058475_Morphosyntactic_Tagging_with_Pre-trained_Language_Models_for_Arabic_and_its_Dialects`). Likewise, semantic preposition mismatches (`رغب عن` vs `رغب في`, ARETA tag `SW`) and intentional dialectal quotation versus accidental colloquial drift require semantic context. In Phases 1 and 2, Lisan_MCP stays deliberately silent on all five phenomena rather than emitting speculative flags.

---

## 4. Recommended Technical Architecture (Rust vs. Python vs. Hybrid)

Choosing the technical stack for **Lisan_MCP** on Windows 10/11 (x64) balances desktop runtime ergonomics (cold-start responsiveness, resident memory, single-file distribution, and compile-time protocol validation) against offline access to Python's dominant Arabic computational linguistics libraries.

### Three-Way Architecture Trade-Off Matrix (Windows 10/11 x64)

| Dimension | Option A: Pure Rust Runtime + Pure Rust Build Pipeline | Option B: Pure Python MCP (`FastMCP` / Official Python SDK + `CAMeL Tools` + `PyArabic`) | **Option C (Recommended): Hybrid (Python Offline Build Pipeline + Rust `rmcp` Runtime + SQLite FTS5)** |
| :--- | :--- | :--- | :--- |
| **MCP Cold Start (`tools/list`)** | **2.5 ms median** (1.8–2.9 ms measured in a developer `dev.to` benchmark for `rmcp` 3.1.2; `<5 ms` in `rustify.rs` guide) | **462.0 ms median** (437–530 ms bare `FastMCP` in same `dev.to` benchmark; 300–800 ms guide range); additional seconds if importing `CAMeL Tools` / PyTorch | **~2.5–5 ms** (`rmcp` binary + read-only SQLite open) |
| **Resident Memory (RSS)** | **12 MB peak RSS** in `dev.to` `rmcp` benchmark (2–8 MB idle guide estimate) + SQLite page cache | **83 MB peak RSS** bare `FastMCP`; heavy Python MCP fleets observed reaching **2.93 GiB** private working set on Windows 10 (`openai/codex#56430`), before adding NLP weights | **~15–35 MB target** (single Rust process + mmap SQLite; Phase 3 ONNX sidecar remains unloaded unless opted in) |
| **Windows 10/11 End-User Friction** | **Minimal**: single `lisan-mcp.exe` + `.db` file; zero Python, venv, or Docker | **High**: requires Python 3.11–3.14, venv/`uv`, **Rust compiler** for `camel_tools` v1.6.0, and `camel-kenlm` is disabled on Windows (`platform_system!="Windows"`) | **Minimal for end users**: single `lisan-mcp.exe` + prebuilt `.db`; Python needed *only* for optional custom data pack builds |
| **Arabic NLP Ecosystem Access** | **Weak for ETL**: must rewrite XML/OpenITI/ALMOR/WN-LMF ingestion tooling from scratch | **Strongest**: direct access to `CAMeL Tools`, `camel_morph`, `Qalsadi`, `PyArabic`, `wn`, `openiti` | **Best of both worlds**: Python compiles all upstream data offline once; Rust executes fast deterministic SQLite + ALMOR-table queries at runtime |
| **AI-Agent Protocol Reliability** | **Excellent**: official Tier 1 `rmcp` v3.17.0 (`Apache-2.0`, MCP 2026-07-28 spec) enforces **compile-time JSON Schema** via `serde` + `schemars` | **Good**: official Python SDK v2 (`https://github.com/modelcontextprotocol/python-sdk`, MIT) / `FastMCP` (`https://pypi.org/project/fastmcp/2.12.0/`, Apache-2.0); runtime validation only | **Excellent**: compile-time schema enforcement in Rust; zero GC pauses; deterministic UTF-8/UTF-16 span indexing |
| **Maintainability** | High initial engineering cost for data ingestion parsers | Fast initial prototype (~60 lines for basic server), higher cross-machine Windows support burden | **Balanced**: versioned SQLite schema forms a clean, testable contract between Python compiler and Rust server |

### Quantitative Operational Comparison and Hybrid System Blueprint

No independent benchmark yet compares Rust and Python specifically on Arabic NLP MCP servers; however, a controlled single-machine developer benchmark (`https://dev.to/gde/build-an-mcp-server-in-rust-with-rmcp-a-walk-through-4cif`) pitting an identical stdio MCP server in Python `FastMCP` against Rust `rmcp` 3.1.2—corroborated by Windows 10 desktop telemetry showing Python MCP process trees climbing to 2.93 GiB (`https://github.com/openai/codex/issues/56430`)—quantifies the baseline runtime tax before any Arabic NLP libraries even load.



In Option C, Python runs solely as an offline compiler that parses, normalizes, and verifies third-party lexicons into a single immutable SQLite artifact, isolating both Windows runtime packaging and open-source data licensing from the Rust binary.



### Rust Runtime Implementation Details (`rmcp` + `rusqlite` on Windows)

For the runtime binary, pin **`rmcp` v3.17.0+** (`https://crates.io/crates/rmcp`, `https://docs.rs/rmcp/latest/rmcp/`, Apache-2.0, Tier 1 official SDK, MSRV Rust 1.88, supporting the 2026-07-28 MCP spec) with minimal feature flags: `rmcp = { version = "3.17", default-features = false, features = ["base64", "macros", "server", "transport-io"] }`. Explicitly disabling the default `chrono` feature avoids `RUSTSEC-2026-0543` and shrinks the compiled binary. Pair this with **`rusqlite`** (`features = ["bundled"]`), which statically compiles SQLite and FTS5 directly into `lisan-mcp.exe` with zero external DLL dependencies on Windows, opening the lexical store read-only (`SQLITE_OPEN_READ_ONLY`) with memory mapping (`PRAGMA mmap_size`) for sub-millisecond reads.

Two operational disciplines prevent silent desktop failures. First, under MCP `stdio` transport, any stray `println!` or third-party log written to `stdout` breaks JSON-RPC 2.0 framing and causes clients such as Claude Code or Codex to disconnect silently; route all logging exclusively to `stderr` via `tracing_subscriber::fmt().with_writer(std::io::stderr)`. Second, enforce **normalization parity** between the Python build script and the Rust server by validating both against a shared JSON conformance vector suite, leveraging the MIT **`dhad`** crate (v1.2.2, `https://crates.io/crates/dhad`) in Rust for NFC verification, Presentation Form folding, digit unification, and diacritic-order invariance.

### Concrete SQLite + FTS5 Schema Recommendation

Because SQLite's `unicode61 remove_diacritics 2` option handles only Latin diacritics and leaves Arabic recall at 0.341, Lisan_MCP never overwrites original vocalized forms and instead pre-computes **three deterministic orthographic representations** in application code at build time (and applies the identical normalizer to incoming queries at runtime): `form_vocalized` preserves original NFC vocalization for display and diacritic checks; `form_bare` (strict Level M1) strips short vowels, shadda, dagger alif, tatweel, and invisible marks while mapping Presentation Forms and Persian `ک/ی` to canonical `ك/ي`—preserving hamzas (`أ/إ/آ`), `ة`, and `ى` for strict orthography matching; and `form_loose` (search Level M4) additionally folds `أ/إ/آ → ا`, `ة → ه`, `ى → ي`, and `ؤ/ئ → ء` strictly for forgiving dictionary lookup, typo candidate recall, and external-content FTS5 indexing (`tokenize='unicode61 remove_diacritics 0'`).

```sql
PRAGMA foreign_keys = ON;

-- 1. Provenance & License Registry (every rule and dictionary hit links here)
CREATE TABLE sources (
    source_id       TEXT PRIMARY KEY,          -- e.g., 'camel_morph_msa_v1', 'qabas_2024', 'arwikt_202607'
    title_ar        TEXT NOT NULL,
    title_en        TEXT NOT NULL,
    author_or_org   TEXT NOT NULL,
    version_or_ed   TEXT NOT NULL,
    url             TEXT NOT NULL,
    license_spdx    TEXT NOT NULL,             -- e.g., 'CC-BY-4.0', 'MPL-1.1', 'CC-BY-SA-4.0', 'CC-BY-NC-SA-4.0'
    is_commercial   INTEGER NOT NULL CHECK (is_commercial IN (0, 1)),
    imported_at     TEXT NOT NULL              -- ISO-8601 UTC
);

-- 2. Arabic Roots Table (3-, 4-, and 5-radical roots)
CREATE TABLE roots (
    root_id         INTEGER PRIMARY KEY,
    root_spaced     TEXT NOT NULL UNIQUE,      -- e.g., 'ك ت ب'
    root_compact    TEXT NOT NULL,             -- e.g., 'كتب'
    radical_count   INTEGER NOT NULL CHECK (radical_count IN (3, 4, 5)),
    core_gloss_ar   TEXT,
    source_id       TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE INDEX idx_roots_compact ON roots(root_compact);

-- 3. Canonical Lemmas (Qabas + CAMeL Morph MSA v1.0 + Arabic_GNRA_Lexicon)
CREATE TABLE lemmas (
    lemma_id        INTEGER PRIMARY KEY,
    lemma_vocalized TEXT NOT NULL,             -- e.g., 'كِتَاب'
    lemma_bare      TEXT NOT NULL,             -- e.g., 'كتاب' (strict orthography)
    lemma_loose     TEXT NOT NULL,             -- e.g., 'كتاب' (search-folded)
    root_id         INTEGER REFERENCES roots(root_id),
    pattern_wazn    TEXT,                      -- e.g., 'فِعَال'
    pos             TEXT NOT NULL,             -- 'noun', 'verb', 'adj', 'func', 'prop_noun'
    gender          TEXT,                      -- 'm', 'f', 'mf'
    number_cat      TEXT,                      -- 'sg', 'du', 'pl', 'broken_pl'
    rationality     TEXT,                      -- 'r', 'ir' (from Arabic_GNRA_Lexicon)
    freq_rank       INTEGER,                   -- Corpus frequency rank for candidate ordering
    source_id       TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE INDEX idx_lemmas_bare  ON lemmas(lemma_bare);
CREATE INDEX idx_lemmas_loose ON lemmas(lemma_loose);
CREATE INDEX idx_lemmas_root  ON lemmas(root_id);
CREATE INDEX idx_lemmas_wazn  ON lemmas(pattern_wazn);

-- 4. Surface Forms & Pre-Computed Morphological Hashmap (ALMA/Ayaspell/CAMeL pattern)
CREATE TABLE surface_forms (
    surface_id      INTEGER PRIMARY KEY,
    form_vocalized  TEXT,
    form_bare       TEXT NOT NULL,             -- Exact unvocalized spelling verification key
    form_loose      TEXT NOT NULL,             -- Forgiving fallback / edit-distance lookup key
    lemma_id        INTEGER REFERENCES lemmas(lemma_id),
    proclitic       TEXT,                      -- e.g., 'و+ال'
    stem_bare       TEXT,
    enclitic        TEXT,                      -- e.g., '+هم'
    morph_tags      TEXT,                      -- Compact JSON tag set (POS, gen, num, cas, vox)
    freq_score      REAL DEFAULT 0.0,          -- Frequency-ordered disambiguation tie-breaker
    source_id       TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE INDEX idx_surface_bare  ON surface_forms(form_bare);
CREATE INDEX idx_surface_loose ON surface_forms(form_loose);

-- 5. Multi-Dictionary Definitions & Classical Citations
CREATE TABLE definitions (
    def_id           INTEGER PRIMARY KEY,
    lemma_id         INTEGER REFERENCES lemmas(lemma_id),
    root_id          INTEGER REFERENCES roots(root_id),
    headword_orig    TEXT NOT NULL,            -- Untouched vocalized headword
    headword_loose   TEXT NOT NULL,            -- Pre-normalized search key
    definition_ar    TEXT NOT NULL,            -- Original definition text
    definition_loose TEXT NOT NULL,            -- Pre-normalized for FTS5
    examples_ar      TEXT,
    citation_loc     TEXT,                     -- e.g., 'باب الباء، فصل الكاف' or vol/page
    source_id        TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE INDEX idx_defs_lemma ON definitions(lemma_id);
CREATE INDEX idx_defs_root  ON definitions(root_id);

-- External-content FTS5 indexing ONLY pre-normalized Arabic text
CREATE VIRTUAL TABLE definitions_fts USING fts5(
    headword_loose,
    definition_loose,
    content='definitions',
    content_rowid='def_id',
    tokenize='unicode61 remove_diacritics 0'
);

-- 6. Deterministic Orthography, Punctuation, Common-Error & Grammar Rules
CREATE TABLE rules (
    rule_id             TEXT PRIMARY KEY,      -- e.g., 'ORTH.HAMZA.WASL.FORM10', 'GRAM.IDAFA.NUN_DROP'
    areta_tag           TEXT NOT NULL,         -- e.g., 'OH', 'OT', 'OW', 'PC', 'XC'
    arabigee_path       TEXT,                  -- e.g., 'Orth>Hamza>Wasl>Masdar_FormX'
    tier                TEXT NOT NULL CHECK (tier IN ('A_UNCONDITIONAL', 'B_CONTEXT_GATED', 'C_STYLE_ADVISORY')),
    severity            TEXT NOT NULL CHECK (severity IN ('error', 'warning', 'style')),
    rule_title_ar       TEXT NOT NULL,
    rule_explanation_ar TEXT NOT NULL,         -- Plain-Arabic pedagogical explanation
    pattern_type        TEXT NOT NULL CHECK (pattern_type IN ('exact_map', 'regex', 'morph_rule', 'rust_builtin')),
    pattern_payload     TEXT NOT NULL,         -- JSON spec or replacement target
    examples_json       TEXT NOT NULL,         -- [{"wrong": "...", "right": "..."}]
    source_id           TEXT NOT NULL REFERENCES sources(source_id),
    source_ref_note     TEXT NOT NULL          -- Exact Academy or classical citation
);
```

---

## 5. MCP Tool Surface and Companion AI Skill Design

To prevent tool bloat and keep the `tools/list` schema payload compact (~5–7 KB), Lisan_MCP exposes **six orthogonal, read-only, idempotent tools** paired with a progressive-disclosure **`SKILL.md`**. Every diagnostic returns both Unicode scalar character offsets (`start_char`/`end_char`) and UTF-16 offsets (`start_utf16`/`end_utf16`) for Windows/VS Code interoperability, explicit confidence values (`1.0` for Tier A deterministic matches), plain-Arabic rule explanations, and structured source citations.

### Six-Tool MCP Contract

| Tool Name | Core Responsibility | Phase | Deterministic? |
| :--- | :--- | :--- | :--- |
| `check_spelling` | Token-level orthography (`همزة`, `ة/ه`, `ي/ى`, `ألف فارقة`, `ض/ظ`), Unicode/homoglyph hygiene, and OOV flagging with protected-span skipping | Phase 1 | 100% |
| `check_style` | Punctuation (`،` `؛` `؟`), `و` attachment, common writing errors (`الأخطاء الشائعة`), document doublet consistency (`مسؤول/مسئول`), and Phase 2 high-precision grammar (`العدد والمعدود`, `إضافة`, overt `إنَّ/كان`/preposition case) | Phase 1–2 | 100% *(opt-in Phase 3 ML hints strictly isolated in `advisory_hints`)* |
| `suggest_fixes` | Ranked spelling candidates for flagged/OOV tokens via Damerau–Levenshtein / SymSpell constrained by valid morphological stems and frequency rank | Phase 1–2 | 100% |
| `analyze_word` | Full out-of-context morphological analyses (vocalized forms, root, `wazn` pattern, lemma, proclitic/stem/enclitic segmentation, POS, gender/number/rationality) | Phase 2 *(basic Qabas lookup in Phase 1)* | 100% |
| `lookup_lexicon` | Queries local SQLite + FTS5 across installed modern and classical dictionaries by surface word, lemma, or root, returning attributed definitions and citations | Phase 1 *(multi-dictionary in Phase 3)* | 100% |
| `explain_rule` | Returns the complete plain-Arabic rule text, positive/negative examples, exceptions, ARETA/ArabiGEE codes, and authoritative reference for any `rule_id` | Phase 1 | 100% |

### Canonical JSON Input/Output Contracts

#### `check_spelling` / `check_style` Input

```json
{
  "text": "أشار الباحث الى أهمية إستخدام الأدوات الحديثة و التثبت من «الصلوة» في المصحف.",
  "options": {
    "strictness": "standard",
    "include_style_advisories": true,
    "protect_quotes": true,
    "protect_quran_and_poetry": true,
    "dialect_tolerance": false,
    "use_ml_advisory": false
  }
}
```

#### `check_spelling` / `check_style` Output

```json
{
  "schema_version": "1.0",
  "engine_mode": "deterministic",
  "text_stats": {
    "char_count": 76,
    "arabic_tokens": 13,
    "diacritic_density": 0.0,
    "protected_spans": [
      {
        "span": { "start_char": 57, "end_char": 65, "start_utf16": 57, "end_utf16": 65 },
        "kind": "quoted_quranic_uthmani",
        "text": "«الصلوة»",
        "reason": "Quoted/Uthmani span shielded from automated orthography alteration."
      }
    ]
  },
  "findings": [
    {
      "span": { "start_char": 12, "end_char": 15, "start_utf16": 12, "end_utf16": 15 },
      "original": "الى",
      "suggestion": "إلى",
      "rule_id": "ORTH.HAMZA.QAT.PARTICLE",
      "areta_tag": "OH",
      "arabigee_path": "Orth>Hamza>Qat>Particle",
      "rule_title_ar": "همزة القطع في الحروف",
      "rule_explanation_ar": "تُكتب الهمزة أسفل الألف (إلى) لأن جميع الحروف في العربية همزتها همزة قطع، باستثناء (ال) التعريف.",
      "severity": "error",
      "tier": "A_UNCONDITIONAL",
      "confidence": 1.0,
      "source_citation": {
        "source_id": "lisan_rules_v1",
        "title": "قواعد الإملاء القياسية (تصنيف ArabiGEE / مجمع اللغة العربية)",
        "reference": "باب همزتي الوصل والقطع في الحروف",
        "license": "Apache-2.0"
      }
    },
    {
      "span": { "start_char": 22, "end_char": 29, "start_utf16": 22, "end_utf16": 29 },
      "original": "إستخدام",
      "suggestion": "استخدام",
      "rule_id": "ORTH.HAMZA.WASL.FORM10",
      "areta_tag": "OH",
      "arabigee_path": "Orth>Hamza>Wasl>Masdar_FormX",
      "rule_title_ar": "همزة الوصل في مصدر الفعل السداسي",
      "rule_explanation_ar": "تُكتب همزة وصل بلا همزة (استخدام) لأنها مصدر الفعل السداسي (استخدم) على وزن (استفعال)؛ وللتثبت أضف (و) قبلها فتسقط في النطق: واستخدام.",
      "severity": "error",
      "tier": "A_UNCONDITIONAL",
      "confidence": 1.0,
      "source_citation": {
        "source_id": "camel_morph_msa_v1",
        "title": "CAMeL Morph MSA v1.0 & قواعد الإملاء القياسية",
        "reference": "https://github.com/CAMeL-Lab/camel_morph",
        "license": "CC-BY-4.0"
      }
    },
    {
      "span": { "start_char": 45, "end_char": 54, "start_utf16": 45, "end_utf16": 54 },
      "original": "و التثبت",
      "suggestion": "والتثبت",
      "rule_id": "TYPO.WAW.DETACHED",
      "areta_tag": "SP",
      "arabigee_path": "Orth>Spacing>Clitic_Waw",
      "rule_title_ar": "اتصال واو العطف بما بعدها",
      "rule_explanation_ar": "يجب ألّا تُكتب مسافة بعد واو العطف لأنها حرف يتصل رسمًا بالكلمة التي تليه مباشرةً (والتثبت).",
      "severity": "error",
      "tier": "A_UNCONDITIONAL",
      "confidence": 1.0,
      "source_citation": {
        "source_id": "lisan_rules_v1",
        "title": "أصول الترقيم والطباعة العربية (أحمد زكي باشا 1912 وتوصيف ArabiGEE)",
        "reference": "قاعدة اتصال الحروف الأحادية",
        "license": "Apache-2.0"
      }
    }
  ]
}
```

#### `lookup_lexicon` / `analyze_word` Output Shape

```json
{
  "query": "استخدام",
  "normalized_bare": "استخدام",
  "found": true,
  "morphology": [
    {
      "lemma_vocalized": "اِسْتِخْدَام",
      "root": "خ د م",
      "pattern_wazn": "اِسْتِفْعَال",
      "pos": "noun",
      "gender": "m",
      "number": "sg",
      "source_citation": {
        "source_id": "qabas_2024",
        "title": "Qabas Arabic Lexicographic Database",
        "reference": "https://sina.birzeit.edu/qabas",
        "license": "CC-BY-4.0"
      }
    }
  ],
  "definitions": [
    {
      "headword": "اِسْتِخْدَام",
      "definition_ar": "مصدر الفعل السداسي (استخدم) بمعنى الاستعانة بالشيء أو توظيفه لأداء غرض.",
      "citation_loc": "arwiktionary entry: استخدام",
      "source_citation": {
        "source_id": "arwikt_202607",
        "title": "Arabic Wiktionary",
        "reference": "https://dumps.wikimedia.org/arwiktionary/20260701/",
        "license": "CC-BY-SA-4.0"
      }
    }
  ]
}
```

Following `rmcp` protocol conventions, missing lexicon entries or absent optional packs return structured tool-level payloads (`found: false` or `Ok(CallToolResult::error(...))`), reserving JSON-RPC protocol errors (`Err(McpError::invalid_params)`) strictly for malformed request schemas.

### Companion AI Agent Skill (`SKILL.md`)

The open **Agent Skills specification** (`https://agentskills.io/specification`, `https://github.com/agentskills/agentskills`, Apache-2.0 code / CC BY 4.0 docs) defines a cross-vendor folder standard adopted by 40+ AI tools including Claude Code and Codex. While MCP provides the deterministic tools, `SKILL.md` codifies the verification workflow using three-stage progressive disclosure (~100 tokens of frontmatter at startup, full instructions loaded only when triggered, reference files read on demand). As an architectural precedent in the Arabic ecosystem, `https://github.com/mohamedgharsalli/mizan-mcp` (Dec 2026) already pairs a single-binary Rust Arabic MCP server with `skill/SKILL.md` *(note: `mizan-mcp` is proprietary all-rights-reserved; do not reuse its code)*. Keep one canonical skill directory (`.agents/skills/lisan-arabic-verifier/`) symlinked to `.claude/skills/lisan-arabic-verifier/` for cross-client compatibility, bundling `references/PROTECTED_SPANS.md`, `references/ERROR_TAXONOMY.md`, and `scripts/fetch_packs.py`.

---
name: lisan-arabic-verifier
description: Deterministic, offline Arabic spelling, orthography, punctuation, common-errors, morphology, grammar, and lexicon verification via Lisan_MCP. Use whenever proofreading, editing, checking Arabic grammar or roots, or looking up Arabic dictionary definitions—always invoke deterministic tools before modifying text or stating linguistic rules.
license: Apache-2.0
compatibility: Requires local lisan-mcp MCP server over stdio (Windows 10/11, macOS, Linux; 100% offline).
allowed-tools: mcp__lisan__check_spelling mcp__lisan__check_style mcp__lisan__suggest_fixes mcp__lisan__analyze_word mcp__lisan__lookup_lexicon mcp__lisan__explain_rule
---

# Lisan Arabic Verification Protocol

## Non-Negotiable Rules
1. **Verify first; never edit from intuition alone.** Call `check_spelling` and `check_style` on the exact input text before suggesting or applying changes.
2. **Never fabricate roots, patterns (أوزان), or dictionary definitions.** Call `analyze_word` and `lookup_lexicon` and report only returned records with their `source_citation`. If a term is absent from installed packs, say so explicitly.
3. **Never alter protected spans.** Spans tagged `quoted_quranic_uthmani`, `poetry`, `direct_quote`, `code_block`, `inline_code`, or `url` are strictly read-only.

## Execution Procedure
1. Call `check_spelling` and `check_style` with `protect_quran_and_poetry: true` and `protect_quotes: true`.
2. For any unflagged-suggestion OOV token, invoke `analyze_word` first to confirm it is not a valid inflected form or proper noun, then call `suggest_fixes` only if unanalyzed.
3. Report each finding in clear Arabic showing: **الأصل ← المقترح** (`original` → `suggestion`), **القاعدة** (`rule_title_ar` + verbatim `rule_explanation_ar`), **المصدر** (`source_citation.title` + `reference`), and **المستوى** (`tier` & `severity` separating hard errors from style advisories).
4. When explaining exceptions or nuanced grammar questions, call `explain_rule` on the `rule_id` rather than improvising from memory.
5. Apply edits automatically only for `tier: A_UNCONDITIONAL` items (and user-approved `B_CONTEXT_GATED` items). Clearly label any Phase 3 `ml_advisory` hint as «ملاحظة سياقية احتمالية للمراجعة البشرية».

### Handling Critical Arabic Edge Cases

To handle **text with or without tashkeel**, Lisan_MCP first computes `diacritic_density = diacritic_chars / arabic_base_letters` and canonicalizes mark order (`shadda + haraka` → NFC order via `dhad`). Unvocalized tokens are verified against `form_bare`; partially or fully vocalized text preserves existing user harakat on valid tokens while flagging internally invalid diacritics (such as `إ` carrying a fatha/damma instead of kasra, or conflicting stacked short vowels on one consonant).

For **mixed Arabic/English technical text**, a zero-dependency deterministic pre-tokenizer partitions input into explicit segment kinds (`arabic_text`, `latin_text`, `code_inline`, `code_fence`, `url`, `email`, `number`, `markdown_link`, following the segment taxonomy demonstrated in `mizan-mcp`). Code blocks, inline code, URLs, and emails are bypassed untouched, while Latin technical spans act as neutral boundaries so Arabic punctuation checks never corrupt code syntax and `و` attachment checks preserve a clean space before Latin tokens (`و API`).

For **Quranic verses, classical poetry, and direct quotations**, Lisan_MCP enforces a zero-auto-alteration guarantee. Explicit delimiters—ornate Quranic parentheses `﴿...﴾` (`U+FD3F`/`U+FD3E`), guillemets `«...»`, quotation marks, and split-hemistich poetic layouts (`... *** ...`)—are shielded automatically. To catch undelimited Quranic quotes as well, Phase 1 can compile a compact normalized n-gram hash table covering the full Quran in both Uthmani and Imla'i orthographies from open CC BY 4.0 / open-source annotated corpora (**MAQAM**, `https://github.com/CAMeL-Lab/MAQAM-Quranic-Corpus`, and **QuranMorph**, 77,429 words, `https://arxiv.org/html/2506.18148v1`), ensuring Uthmani spellings such as `الصلوة`, `الزكوة`, or `رحمت` are never flagged as modern spelling errors.

---

## 6. Evaluation Benchmarks and Precision-First Testing Strategy

Native Arabic speakers abandon verification tools that generate false alarms on valid classical vocabulary, proper names, or acceptable stylistic variants. Evaluation must therefore optimize **precision over recall** via the standard GEC **F0.5** metric (weighting precision twice as heavily as recall) paired with a hard ceiling on false positives per 1,000 words on clean edited prose.

### Audited Arabic Spelling, GEC, Grammar, and Morphology Benchmarks

| Benchmark & Primary URL | Task & Domain | Verified Size & Splits | Standard Metric | Exact License & Availability | Role in Lisan_MCP Harness |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **QALB-2014** (`https://aclanthology.org/W14-3605/`, NYUAD resources `https://nyuad.nyu.edu/en/research/faculty-labs-and-projects/computational-approaches-to-modeling-language-lab/resources.html`) | L1 GEC/Spelling (Aljazeera reader comments) | Train: 19K lines (1M words, 30% err); Dev: 1K (54K, 31%); Test: 968 (51K, 32%) | MaxMatch (`M2`) P, R, F1, **F0.5** | Public download via NYUAD CAMeL Lab (v0.9.1); **redistribution license unstated/unclear** (flagged on third-party NOTICE files) | **Primary noisy MSA orthography & punctuation benchmark** (local eval only; never commit to Git) |
| **QALB-2015 (L1 & L2)** (`https://aclanthology.org/W15-3204/`, NYUAD v0.9.1) | L1 comments + L2 learner essays (ALC/ALWC) | Test-L1: 920 lines (49K words, 27% err); L2 Train/Dev/Test: 310/154/158 lines (43K/25K/23K words, ~29–30% err) | `M2` P, R, F1, **F0.5** | Same NYUAD QALB v0.9.1 terms (local eval only) | **L1/L2 generalization check** (L2 essays heavily test morphology & agreement) |
| **ZAEBUC** (`https://www.zaebuc.org/`, `https://github.com/CAMeL-Lab/zaebuc`, `https://aclanthology.org/2022.lrec-1.9/`) | L1 university student essays (raw + corrected + CEFR + UD POS/lemmas) | 214 Arabic essays (~33K words); Alhafni splits: 150 Train (25K) / 33 Dev (5K) / 31 Test (5K), 24–26% err | `M2` **F0.5** (via Alhafni alignment) | **License ambiguity**: GitHub code **MIT**; written corpus cited as **CC BY-NC 4.0** by institutional records; ZAEBUC-Spoken **CC BY 4.0** | **Primary formal essay benchmark** (cleaner prose than web comments) |
| **Nahw (QCRI, EACL 2026)** (`https://github.com/qcri/nahw-arabic-grammar-benchmark`, `https://aclanthology.org/2026.eacl-long.296/`) | Grammar Understanding, GED, GEC & **Explanations** across 80 MSA grammar topics | `Nahw-MCQ`: 5,000 questions; `Nahw-Passage`: **4,771 words / 511 errors** + expert explanations | Acc, GED F1, GEC Acc, Explanation eval | **Apache-2.0** (verified on GitHub repo) | **Gold-standard open benchmark for Phase 2 grammar rules & plain-Arabic explanations** |
| **ArabiGEE (Nov 2026)** (`https://arxiv.org/abs/2606.10765`, `https://github.com/mbzuai-nlp/arabigee`) | Hierarchical Grammatical Error Explanation (4 dims, 28 types, 374 explanations) | **1,000** erroneous–corrected pairs (1,439 explanation paths) | Structured explanation P/R/F1 | **License unverified in paper** (inspect GitHub `LICENSE`) | **Primary explanation-precision benchmark** |
| **Tibyan (2024/2025)** (`https://arxiv.org/abs/2411.04588`, PeerJ CS 2025 `https://pmc.ncbi.nlm.nih.gov/articles/PMC12190623/`) | Synthetic GPT-3.5-generated parallel GEC corpus covering 7 ARETA categories | 6,191 lines (~618.6K correct / 604.6K erroneous tokens) | ARETA error coverage / `M2` | **License discrepancy**: PeerJ article **CC BY 4.0**, ResearchGate metadata lists **CC BY-NC 4.0** | **Secondary recall stress test only** (synthetic LLM distribution) |
| **CAMeL Morph / CamelTB 1.0 / MAQAM / UD-PADT** (`https://aclanthology.org/2022.lrec-1.286/`, `https://github.com/CAMeL-Lab/MAQAM-Quranic-Corpus`, `https://github.com/UniversalDependencies/UD_Arabic-PADT`) | Multi-genre MSA, Classical, poetry, and Quranic morphology & syntax | `CamelTB`: 188K words (13 genres incl. pre-Islamic poetry); `MAQAM`: entire Quran; `PADT`: UD Arabic | Lemma/POS/Root Acc, OOV % | `CamelTB`: public/open texts; `MAQAM`: **CC BY 4.0 data / MIT code**; `UD-PADT`: **CC BY-NC-SA 3.0** | **Phase 2 morphology accuracy & zero-false-positive classical/Quranic negative controls** |

### Framing Deterministic Precision Against Local Neural GEC Ceilings

Published evaluation results from ACL 2025 (`CAMeL-Lab/text-editing`, `https://aclanthology.org/2025.acl-long.875.pdf`) and EMNLP 2023 (`CAMeL-Lab/arabic-gec`, `https://aclanthology.org/2023.emnlp-main.396.pdf`) provide an empirical yardstick for Phase 3 planning—confirming that compact, MIT-licensed local sequence-tagging models (`SWEET2`) outperform cloud GPT-4o across all three major MSA test splits while running more than 6x faster than Seq2Seq AraBART.



### Four-Gate Precision-First Test Harness

Because deterministic rules intentionally ignore ambiguous semantic and dialectal rewrites, judging Lisan_MCP purely on global QALB recall would conflate disciplined silence with failure. Instead, enforce four automated CI gates running against the live `lisan-mcp.exe` binary over `stdio`:

1. **Gate 1 — Unit & Explanation Integrity (100% Pass)**: Every `rule_id` in the SQLite `rules` table ships with at least five positive test strings (exact span and suggestion match) and five adversarial near-miss negative controls (such as `مساعده`, `سنه`, `علي`, `اصفر`, `يدعوا` after `لن`), plus schema verification confirming non-empty `rule_explanation_ar` and a registered `source_id`.
2. **Gate 2 — Stratified Precision by ARETA Error Tag**: Filter reference edits in QALB-2014 Dev, ZAEBUC Dev, and `Nahw-Passage` by ARETA class (`OH`, `OT`, `OA`, `OW`, `PC`, `SP`, `XC`, `XG`) and score Lisan_MCP with the MaxMatch (`M2`) scorer. Enforce promotion thresholds of **≥98.5% precision** for `A_UNCONDITIONAL` rules and **≥95.0% precision** for `B_CONTEXT_GATED` rules; demote any offending rule to `C_STYLE_ADVISORY` or disable it before release.
3. **Gate 3 — Zero-False-Positive Adversarial Suite on Clean Corpora**: Run Lisan_MCP over gold-corrected ZAEBUC essays, edited MSA journalism, **CamelTB** classical poetry and prose, **MAQAM** Quranic passages (Uthmani and Imla'i), Arab proper-name lists, and bilingual technical Markdown. Target a hard false-positive ceiling of **<1.0 false flag per 1,000 words** (aligning with the production target used in modern Arabic-script spellchecker evaluations such as Ghalatyab's 0.1 false marks per 1,000 Wikipedia words, `https://github.com/mallahyari/ghalatyab/blob/main/RESULTS.md`) and **0.0 edits** inside protected spans.
4. **Gate 4 — Protocol, UTF-16 Offset & Windows End-to-End Integration**: Verify MCP 2026-07-28 JSON-RPC 2.0 handshakes (`initialize`, `tools/list`, `tools/call`), zero `stdout` log contamination, and exact UTF-16 span parity on heavily diacritized and mixed RTL/LTR strings on Windows 10/11 x64.

---

## 7. Phased Roadmap (Phase 1 → Phase 2 → Phase 3)

Note that disk budgets and query latencies below are **engineering targets** grounded in verified upstream package sizes and `rmcp`/SQLite baselines; final numbers must be measured in Gate 4 CI on Windows 10/11 x64 hardware.

| Dimension | Phase 1: MVP (Weeks 1–4) | Phase 2: Morphology & High-Precision Grammar (Weeks 5–10) | Phase 3: Multi-Dictionary Citations & Opt-In Local ONNX (Weeks 11–18) |
| :--- | :--- | :--- | :--- |
| **Core Deliverables** | Deterministic orthography (`همزة`, `ة/ه`, `ي/ى`, `ألف فارقة`, `ض/ظ`), punctuation (`،؛؟`), `و` spacing, common errors, Unicode hygiene, SQLite + FTS5 lexicon lookup, Rust `rmcp` server + `SKILL.md` | Pure-Rust ALMOR/6-table morphological analyzer (`analyze_word`), roots/patterns/lemmas, high-precision grammar (`العدد والمعدود`, `إضافة` nun-drop, overt `إنَّ/كان`/preposition case), morphologically constrained edit-distance `suggest_fixes` | Multi-dictionary classical & modern lookup with page/chapter citations + strictly opt-in local CPU ONNX sidecar for diacritization and contextual advisory hints |
| **Exact Recommended Data Sources** | **Permissive core**: Ayaspell (`MPL-1.1`), Qabas lemmas/roots (`CC BY 4.0`), clean-room orthography/style rule pack (`Apache-2.0`, ARETA/ArabiGEE structured), MAQAM Quranic protection hashes (`CC BY 4.0`). **User-fetched**: `arwiktionary` XML (`CC BY-SA 4.0`, 14.3 MB), Arabic Wikipedia misspellings (`CC BY-SA 4.0`) | **CAMeL Morph MSA v1.0** (`CC BY 4.0` DB, 105K–154K lemmas, 62K stems), **Arabic_GNRA_Lexicon** (`MIT`), **ALMA** frequency-ranked lemma mappings (`CC BY 4.0`), audited clean-room rules inspired by **LanguageTool Arabic** (`LGPL-2.1`), **Nahw** (`Apache-2.0`) for eval | **User-fetched lexicons**: Public-domain *Mukhtar al-Sihah* / *Lisan al-Arab* / *Al-Qamus al-Muhit* (Wikisource CC BY-SA or opt-in **OpenITI v2025.1.9** `CC BY-NC-SA 4.0`), **Lane's Perseus XML** (`CC BY-SA`), audited **Arabic WordNet 4.1** (`CC BY 4.0`, ~11 MB). **Opt-in ONNX**: **CATT EO** (`Apache-2.0` via `tashkeel-rs`) or **tashkeel-nano-1p1m** (`Apache-2.0`, 4.81 MB); **CAMeL-Lab SWEET2** (`MIT`, quantized INT8 ONNX) |
| **Expected Offline Disk Budget** | `lisan-mcp.exe`: **10–18 MB** target; Core SQLite + FTS5 DB: **25–45 MB** target (+~20 MB with `arwiktionary`) | Compiled SQLite DB (with CAMeL Morph 6-table indices, GNRA & SymSpell index): **90–140 MB** target | Classical multi-dictionary packs: **+120–250 MB** target; Opt-in ONNX models: **4.81 MB** (`tashkeel-nano` verified) up to **~130 MB** estimated (`CATT EO` / INT8 `SWEET2`) + `onnxruntime.dll` |
| **Query Latency Targets (Windows x64 CPU)** | Cold start: **<5 ms**; 500-word `check_spelling` + `check_style`: **<15 ms p95**; `lookup_lexicon`: **<3 ms p95** | `analyze_word`: **<1 ms/word**; 500-word morph + grammar pass: **<25 ms p95**; `suggest_fixes`: **<10 ms p95** | Multi-dictionary FTS5 lookup: **<10 ms p95**; Opt-in CPU ONNX pass: **50–250 ms/sentence** target on bounded blocking workers |
| **Windows 10/11 Risks & Mitigations** | **Risks**: Windows console UTF-8 codepage corruption on `stdio`; relative paths in `.mcp.json`; SmartScreen/Defender alerts on unsigned binaries. **Mitigations**: Force raw UTF-8 stdin/stdout framing in Rust, document absolute `.exe` paths in client configs, publish reproducible GitHub Actions builds. | **Risks**: Importing `camel_tools` in Python ETL on Windows hits `camel-kenlm` incompatibility or `camel_morph` fork dependency. **Mitigations**: Parse raw `camel_morph_msa_v1.0.db` ALMOR tables directly in lightweight pure-Python ETL without importing `camel_tools` or PyTorch. | **Risks**: Dynamic loading of `onnxruntime.dll` requires **Microsoft Visual C++ v14 x64 Redistributable**; concurrent ML calls can spike RAM. **Mitigations**: Follow `tashkeel-rs` and `waraqa-rs` (`https://github.com/ieasybooks/waraqa-rs`)—place verified `onnxruntime.dll` beside `.exe`, share one `ort` environment, bound inference threads, and degrade cleanly to deterministic mode if absent. |
| **Definition of Done (DoD)** | 1. Single Windows `lisan-mcp.exe` passes MCP 2026-07-28 stdio handshake in Claude Code / Codex.<br>2. ≥80 Tier-A orthography, punctuation & common-error rules active with verified Arabic explanations & citations.<br>3. Precision ≥98.5% on targeted QALB-14/ZAEBUC dev edits; <1.0 FP / 1,000 words on clean MSA/classical suite; 0 edits in protected spans.<br>4. `SKILL.md` validated against `agentskills.io` spec. | 1. Pure-Rust ALMOR analyzer achieves ≥95% lemma/root parity with `CAMeL Morph MSA v1.0` reference outputs.<br>2. All 4 high-precision grammar families hit ≥95% precision on `Nahw-Passage` + ZAEBUC dev with <1.0 FP / 1,000 words.<br>3. `suggest_fixes` ranks gold correction in Top-3 for ≥85% of single-edit OOV errors under 10 ms. | 1. `fetch_packs.py` downloads, SHA-256 verifies, and indexes ≥3 classical lexicons + AWN 4.1 with explicit license banners.<br>2. Opt-in `use_ml_advisory` runs 100% offline on Windows CPU with 0% letter alteration on diacritization.<br>3. All ML outputs strictly segregated under `advisory_hints`, leaving deterministic core unaffected when ONNX is absent. |

---

## Executive Recommendation for Lisan_MCP Phase 1

Build **Lisan_MCP Phase 1** on **Option C (Hybrid Build-vs-Runtime Architecture)** with three concrete commitments:

1. **Zero-Runtime Rust MCP Server (`Apache-2.0`)**: Ship a single Windows x64 executable (`lisan-mcp.exe`) powered by **`rmcp` v3.17+** (`transport-io`, `macros`, `server`, with `chrono` disabled), **`rusqlite` (`bundled` SQLite + FTS5)**, and **`dhad` v1.2.2** (`MIT`) for canonical NFC and diacritic-order normalization. This delivers sub-5 ms cold starts, low memory overhead, compile-time schema enforcement, and zero Python/Docker friction for Windows desktop users.
2. **License-Clean Offline Python Compiler (`Python 3.11+`, Build-Time Only)**: Compile the starter SQLite + FTS5 database (~25–45 MB target) exclusively from permissively redistributable sources—**Qabas** (`CC BY 4.0`), **Ayaspell** (elected under `MPL-1.1`), **MAQAM** Quranic protection hashes (`CC BY 4.0`), and a clean-room **Apache-2.0 orthography/punctuation/common-error rule pack** structured on the **ARETA** (`MIT`) and **ArabiGEE** (2026) taxonomies—plus a user-executed download script for **`arwiktionary`** and **Arabic Wikipedia misspellings** (`CC BY-SA 4.0`). Pre-normalize dedicated `form_bare` and `form_loose` columns in application code rather than relying on SQLite FTS5's Latin-only `remove_diacritics`, and explicitly exclude *Al-Ghani*, *Al-Wasit*, *Al-Mu'asir*, *Hans Wehr*, *KSAA/SIWAR*, *Farasa*, *Tashkeel-v4*, and raw *Shamela* dumps.
3. **Minimal 6-Tool Surface + Portable `SKILL.md`**: Expose `check_spelling`, `check_style`, `suggest_fixes`, `analyze_word`, `lookup_lexicon`, and `explain_rule` with hard read-only protection for Quranic, poetic, quoted, and code spans, paired with an `agentskills.io`-compliant **`lisan-arabic-verifier/SKILL.md`** enforcing "verify deterministically first, quote plain-Arabic rules and citations verbatim, never guess". Gate v0.1 release on **≥98.5% precision** on targeted QALB-2014/ZAEBUC/Nahw edits and **<1.0 false positive per 1,000 words** on clean Arabic prose.













# Lisan_MCP Technical Architecture and Deep Research Report

**Lisan_MCP** should be built using a **Hybrid Architecture**: an offline **Python build pipeline** that ingests, license-filters, normalizes, and compiles open Arabic lexicons and morphological tables into read-only **SQLite + FTS5** databases, paired with a single-binary, zero-runtime **Rust MCP server** (`rmcp` + statically bundled `rusqlite`) distributed natively for Windows 10/11 (x64) alongside a lightweight **Agent Skill (`SKILL.md`)**. Every diagnostic and lexical record returned by the server must separate deterministic, Academy-grounded rules from stylistic advisories, attach explicit `source_citation` metadata, and render a clear, plain-Arabic explanation (`rule_explanation_ar`) mapped to the **ARETA** and **ArabiGEE** taxonomies so neither the native-speaking writer nor the AI agent relies on guesswork.

Three empirical and legal findings govern this blueprint. First, **Arabic lexicographic licensing requires strict isolation**: widely circulated SQLite dumps of *Al-Mu'jam al-Wasit*, *Al-Mu'jam al-Ghani*, *Lisan al-Arab*, and *Al-Qamus al-Muhit* are either actively copyrighted, non-commercial (`CC BY-NC-SA 4.0` via OpenITI), or lack verifiable compilation licenses, meaning Phase 1 redistribution on GitHub must rely strictly on permissively licensed core datasets (**CAMeL Morph MSA** under `CC BY 4.0`, **Arabic WordNet 4.0** under `CC BY 4.0`, and **AyaSpell / Hunspell-AR** under `MPL-1.1-or-later`) while isolating ShareAlike, GPL, and classical non-commercial lexicons behind separate attachable packs or a user-run fetch script. Second, **SQLite FTS5's built-in `unicode61 remove_diacritics 2` tokenizer fails silently on Arabic**: empirical testing against SQLite 3.46.1 confirms 0% match recall across harakat, tatweel, and Alef/Hamza variants, making dual-tier application-side Arabic normalization mandatory at both index and query time. Third, **pure deterministic rules cannot solve contextual diacritization or unvocalized case syntax**, where rule engines like Mishkal and AlKhalil exhibit 40.2%–60.8% word error rates on standard benchmarks; by contrast, an opt-in Phase 3 CPU ONNX encoder-only model such as **CATT EO** (`Apache-2.0`, ~18.9M parameters) runs locally on Windows without a GPU and outperforms GPT-4 on the CATT benchmark, while its distilled **`tashkeel-nano-1p1m-commercial`** student (`Apache-2.0`) compresses CPU diacritization into a 4.6 MiB ONNX artifact.

---

## 1. Open-Source Arabic Dictionaries and Classical Lexicons (License-Audited)

Building a verifiable, open-source Arabic lexicon layer requires separating **underlying historical text status** (pre-modern works are in the public domain) from **digital compilation, transcription, and modern editorial rights**. Many popular GitHub and Hugging Face Arabic dictionary bundles aggregate copyrighted 20th- and 21st-century dictionaries or scrape commercial portals without legal clearance. An audit of entry scale across redistribution safety tiers shows that permissive `CC BY 4.0` datasets already supply over 230,000 combined lexical entries and lemmas for Phase 1, whereas the largest classical and modern compilations sit behind copyleft, non-commercial, or unverified legal barriers.



### License-Audited Arabic Dictionary and Lexicon Matrix

The table below audits live machine-readable Arabic wordlists, modern dictionaries, and classical lexicons across repositories, academic papers, and distribution mirrors as of December 2026. Entries marked **Unverified** or **Unclear** reflect explicit omissions or conflicts in upstream legal documentation rather than estimates. Standard verified license URLs referenced throughout include `CC BY 4.0` (`https://creativecommons.org/licenses/by/4.0`), `CC BY-SA 3.0` (`https://creativecommons.org/licenses/by-sa/3.0/`), `MIT` (`https://opensource.org/licenses/MIT`), `Apache-2.0` (`http://www.apache.org/licenses/LICENSE-2.0`), and `GPL-3.0` (`http://www.gnu.org/licenses/gpl-3.0.html`).

| Name & Primary URL | Content (Words, Roots, Patterns, Definitions, Examples) | Format | Approx. Size | Exact License & Reference URL | Safe to Redistribute on GitHub? | Maintenance Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **AyaSpell / Hunspell-AR**<br>`https://github.com/linuxscout/ayaspell`<br>`https://github.com/LibreOffice/dictionaries/tree/67032ee957631908098a72edf48dc81cac27e369/ar`<br>`https://huggingface.co/cstr/ayaspell-ar-hunspell` | MSA spellchecking stems + prefix/suffix/circumfix affix rules (`ar.dic`, `ar.aff`) + Arabic MyThes thesaurus (`th_ar.dat`). Exact stem count unverified in upstream files; no Arabic definitions. | Hunspell `.dic`/`.aff` (UTF-8), MyThes `.dat` | **1.08–1.5 MB** (`hunspell-ar_3.5.2014-11-08.zip`: 1.3 MB; Fedora RPM: 1.08 MB) | **GPL-2.0-or-later / LGPL-2.1-or-later / MPL-1.1-or-later** tri-license (`COPYING.txt` via `https://underwordle.com/assets/word-list-ar-license.txt`) | **Yes** — elect **MPL-1.1-or-later**; retain `COPYING.txt` and upstream notices | **Stale / Stable** (upstream v3.5 Nov 2014; SourceForge last updated Apr 2016; actively mirrored by LibreOffice & Fedora in 2026) |
| **CAMeL Morph MSA (v1.0 / v1.2.2)**<br>`https://github.com/CAMeL-Lab/camel_morph`<br>`https://aclanthology.org/2024.lrec-main.240.pdf` | **100,000+ MSA/CA lemmas**, producing ~1.45B morphological analyses and ~535M diacritizations; roots, stems, POS, clitics, inflection paradigms, and English glosses. | ALMOR 6-table DB (`camel_morph_msa_v1.0.db`) + CSV / Google Sheets specs | Exact `.db` byte size **unverified** in retrieved docs (legacy `morphology-db-msa-r13` is 40.5 MB) | **Data: CC BY 4.0** (`https://creativecommons.org/licenses/by/4.0`);<br>**Code: MIT** (`https://github.com/CAMeL-Lab/camel_morph/blob/main/LICENSE`). *(Note: LREC paper PDF carries ELRA CC BY-NC 4.0; database itself is CC BY 4.0.)* | **Yes** (include required NYUAD `CC BY 4.0` attribution notice) | **Actively maintained** (LREC-COLING 2024 v1.0; v1.2.2 cited in 2026 papers; continuous spec updates) |
| **Arabic WordNet 4.0 (AWN 4.0)**<br>`https://github.com/Salah-Sal/arabic-wordnet-v4`<br>*(Legacy OMW v2: `https://lod-cloud.net/dataset/omwn-arb/`)* | **120,630 synsets, 136,041 lexical entries, 184,238 senses, 297,150 semantic relations** (84,956 nouns, 13,830 verbs, 18,222 adjectives/satellites, 3,622 adverbs); full OEWN 2024 coverage. | WN-LMF 1.4 XML (`.xml.gz`) | **~11 MB** compressed (`output/awn4.xml.gz`) | **CC BY 4.0** (`https://creativecommons.org/licenses/by/4.0`);<br>Legacy OMW AWN v2 is **CC BY-SA 3.0** (`https://creativecommons.org/licenses/by-sa/3.0/`) | **Yes** (AWN 4.0 `CC BY 4.0` is commercially & permissively safe) | **Active (2024–2026)** (v4.0 & v4.1 referenced in 2026 collections) |
| **Arramooz Al-Waseet**<br>`https://github.com/linuxscout/arramooz`<br>`https://github.com/linuxscout/arramooz-pysqlite`<br>`https://pypi.org/project/arramooz-pysqlite/` | **~40,850 MSA verb & noun entries** (plus separate 3,769 diptote `ممنوع من الصرف` and 7,762 plural lists in community extracts); vocalized/unvocalized forms, roots, POS, patterns (`wazn`), transitivity flags, concise Arabic glosses. | SQLite, TSV, XML, StarDict, ODS | **6.3 MB** (`arramooz_pysqlite-0.4.2-py3-none-any.whl`) | **GPL-3.0** (`arramooz-pysqlite`, `http://www.gnu.org/licenses/gpl-3.0.html`) / **GPL** (`arramooz` README; listed as `GPL-2.0` in `mundiah`) | **Conditionally Yes (GPL pack only)** — do NOT merge into a permissive DB; isolate as optional GPL pack | **Low / Mature** (PyPI `0.4.2` Jul 2023; last GitHub commit ~3 years ago) |
| **Wiktionary Arabic (`arwiktionary`) & Kaikki (`enwiktionary`)**<br>`https://ar.wiktionary.org`<br>`https://dumps.wikimedia.org/other/incr/`<br>`https://kaikki.org/dictionary/Arabic/index.html`<br>`https://github.com/tdulcet/compact-dictionaries` | `arwiktionary`: **~460,788 articles** (Arabic glosses/roots).<br>`Kaikki` (`enwiktionary` extract — note `arwiktionary` is NOT in Kaikki's non-English extractor list): **177,029 word forms, 256,920 senses** (211.5K verbs, 31.7K nouns), English glosses.<br>`compact-dictionaries`: 174,800 words. | MediaWiki XML `.bz2`; Wiktextract JSONL (per-language postprocessed JSONL is **deprecated** — use `https://kaikki.org/dictionary/rawdata.html`); compact JSON | `arwiktionary` snapshot **~75 MB**; Kaikki postprocessed JSONL **827.9 MB**; `dictionary-ar.json` **47.85 MiB** | **CC BY-SA 4.0 / GFDL** dual-license (Wikimedia; `https://kaikki.org/dictionary/alphabetical.html`) | **Yes, with ShareAlike** — derived tables must remain `CC BY-SA 4.0` with attribution; keep decoupled from permissive code | **Continuously active** (`arwiktionary` Dec 2026; Kaikki extracted Oct 30, 2026) |
| **Lane's Arabic–English Lexicon (Perseus XML)**<br>`https://freelaneslexicon.com/root/Edn/EaAdinN/`<br>*(Perseus mirror `laneslexicon/lexicon_xml` cited in; Quranic subset `https://github.com/aliozdenisik/quran-arabic-roots-lane-lexicon`)* | **44,824 classical root-organized entries** synthesizing *Lisan al-Arab*, *Taj al-Arus*, and *Al-Qamus* into detailed English definitions. *(Quranic subset: 1,651 roots, GPLv3).* | Perseus TEI XML / SQLite | Full XML size **unverified** (`arramooz` + Quranic Lane subset is ~40 MB combined) | **Public domain text (1863–1893)**; **Perseus XML digitization: CC BY-SA 3.0** (`https://creativecommons.org/licenses/by-sa/3.0/`) | **Yes (under CC BY-SA 3.0)** in an isolated ShareAlike pack with Perseus attribution | **Static / Archival** (complete scholarly reference) |
| **Qabas (SinaLab, Birzeit University)**<br>`https://sina.birzeit.edu/qabas`<br>`https://aclanthology.org/2024.lrec-main.1170/`<br>`https://arxiv.org/abs/2406.06598` | **~58,000 lemmas** (45K nominal, 12.5K verbal, 473 functional) with spellings, roots, POS, gender, number, person, voice + **256K links** to 110 lexicons & 12 corpora (~2M tokens). **Does NOT include external lexicon definitions**. | Web portal / downloadable tabular graph (W3C Lemon RDF planned) | **Unverified** (download portal inaccessible for byte audit) | **UNCLEAR** — paper describes Qabas as "open-source" without naming an SPDX dataset license; LREC paper PDF carries ELRA `CC BY-NC 4.0` while arXiv preprint carries `CC BY 4.0` (paper licenses do not govern dataset terms). | **NO until portal license file is verified** (and never redistribute the 110 linked external lexicons) | **Active (2024–2026)** (SinaLab actively maintains SinaTools v1.0.9, Apr 2026) |
| **OpenITI Classical Corpus & Lexicons** (*Lisan al-Arab*, *Al-Qamus al-Muhit*, *Mukhtar al-Sihah*, *Al-'Ayn*, *Shams al-Ulum*)<br>`http://openiti.org/documentation/`<br>`https://zenodo.org/records/19861912`<br>`https://github.com/openislamicrepo/openislamicrepo` | Pre-modern full texts (~7,593 works in `openislamicrepo` largely from OpenITI 2025.1.9) including `0711IbnManzurIfriqi.LisanCarab`, `0817MajdDinFiruzabadi.QamusMuhit`, `MukhtarSihah`. `islamlab/arabic-lexicons` parses 31 OpenITI lexicons (e.g., *Shams al-Ulum* 58,637 entries). | OpenITI `mARkdown`, JSON, SQLite | Full archive: **6.1 GB** (`OpenITI-Makhzan_Data_2026-1-2.zip`); *Kitab al-'Ayn* 4.1 MB; individual parsed lexicons vary | **CC BY-NC-SA 4.0** (primary OpenITI docs, Zenodo records, and `islamlab` datasets) | **NO** — Non-Commercial (`NC`) clause is incompatible with permissive GitHub releases; use **user-run fetch script** for personal/research use | **Actively maintained** (2025.1.9 & 2026-1-2 releases) |
| **Al-Maktaba Al-Shamela (`shamela.ws`)**<br>`https://shamela.ws`<br>`https://huggingface.co/datasets/AuthenticIlm/Shamela4_Full_DB` | 8,589 books (7.6M pages) covering classical lexicons, tafsir, grammar, and modern editions. | Proprietary DB / EPUB / JSONL & Parquet | **19.8 GB** (`Shamela4_Full_DB`) | **Custom / Non-profit / Research & Personal Use** — modern critical editions (`تحقيقات`) & digitization rights retained by editors/publishers | **NO — DO NOT BUNDLE** | **Actively maintained** (Apr 2026 HF extract; also offers online `mcp.shamela.ws`) |
| **Wise Dictionary Classical SQLite Compilations** (*Lisan*, *Qamus*, *Mukhtar*, *Taj al-Arus*, *Al-Sihah*)<br>`https://huggingface.co/datasets/mundiah/arabic-dictionaries/resolve/main/README.md?download=true`<br>`https://github.com/wizsk/arabic_lexicons` | *Lisan al-Arab* (9,393 roots), *Al-Qamus al-Muhit* (10,370), *Taj al-Arus* (11,766), *Al-Sihah* (5,643), *Maqayis* (4,669), *Asas al-Balagha* (3,787), *Mukhtar al-Sihah* (3,481). | Gzipped SQLite `.db.gz` | Per-file `.db.gz` sizes live in external `catalog.json` (**unverified** individually) | **UNKNOWN** — classical texts are public domain, but **compilation/digitization license is unverified** | **NO — DO NOT BUNDLE** (unverified provenance) | **Community mirror** (2026 HF curation explicitly flagging license gaps) |
| **Al-Mu'jam al-Wasit (المعجم الوسيط)**<br>`https://www.nli.org.il/ar/books/NNL_ALEPH990022363870205171/NLI`<br>`https://ddl.ae/book/150210`<br>`https://www.neelwafurat.com/itempage.aspx?id=egb27074-5027102&search=books` | Modern Standard Arabic dictionary by the Cairo Academy of the Arabic Language (2nd ed. 1972; 4th ed. 2004; 5th ed. 2025, 1,730 pp.; ~6,763 entries in scraped SQLite). | Print / PDF / unauthorized scraped SQLite (`mujamul_waseet`) | PDF **~30.7 MB** | **Copyrighted — All Rights Reserved** (Cairo Academy / Shorouk International) | **NO — STRICTLY EXCLUDE** | Actively reprinted commercially (2025 5th ed.) |
| **Al-Mu'jam al-Ghani / Al-Ghani al-Zahir (المعجم الغني)**<br>`https://bilarabi.mbrf.ae/ar/library/alghani`<br>`https://altibrah.ae/book/%D9%85%D8%B9%D8%AC%D9%85-%D8%A7%D9%84%D8%BA%D9%86%D9%8A-%D8%A7%D9%84%D8%B2%D8%A7%D9%87%D8%B1` | ~29,810–30,000 modern Arabic entries (Abdelghani Abou El-Azm, 2023 MBRF edition, 2,939 pp.) with alphabetical ordering, vocalization, roots, definitions, and literary citations. | Free-to-read PDF (MBRF) / scraped SQLite (`mujam_ghani`) | SQLite size **unverified** | **Copyrighted — All Rights Reserved** (free personal PDF on MBRF does not grant redistribution; `mundiah` flags compilation license unverified) | **NO — STRICTLY EXCLUDE** | Updated 2023 edition via MBRF |
| **Aralex (Boudelaa & Marslen-Wilson, 2010)**<br>`https://doi.org/10.3758/BRM.42.2.481`<br>`https://research.uaeu.ac.ae/en/publications/aralex-a-lexical-database-for-modern-standard-arabic/` | MSA frequency database (40M-word news corpus): surface, stem, root, pattern token/type frequencies & character bigrams/trigrams; **no definitions**. | Apache Lucene index / Java CLI | **Unverified** | **"GNU-like license"** (non-standard wording; unclear exact terms behind legacy login portal) | **NO — Unclear license & stale** | **Stale / Legacy (2010)** (legacy `mrc-cbu.cam.ac.uk:8081` portal) |

### Red-Flagged Datasets That Must Never Be Bundled Directly

In addition to *Al-Mu'jam al-Wasit*, *Al-Mu'jam al-Ghani*, *Al-Maktaba Al-Shamela*, and the *Wise Dictionary* dumps, five additional widely circulated Arabic lexical resources must be excluded from direct bundling in `Lisan_MCP`:

1. **Almaany.com scrapes (`maany` / `almaany`)**: Explicitly removed from the curated `mundiah/arabic-dictionaries` dataset (`https://huggingface.co/datasets/mundiah/arabic-dictionaries/resolve/main/README.md?download=true`) because Almaany's Terms of Service prohibit content duplication.
2. **Hans Wehr Arabic–English Dictionary transcriptions (`https://github.com/GibreelAbdullah/HansWehrDictionary`)**: Copyrighted by Otto Harrassowitz / Spoken Language Services; the GitHub transcription ships without a license file and is explicitly restricted to personal discretion by `arabic-dict-mcp` (`https://github.com/arnizamani/arabic-dict-mcp/blob/main/README.md`).
3. **Mu'jam al-Lugha al-Arabiyya al-Mu'asira (`muasirah`, 32,297 entries)**: A modern lexical work circulating in scraped SQLite bundles whose compilation license is explicitly flagged as unverified.
4. **LDC BAMA 2.0 (`http://www.ldc.upenn.edu/Catalog/CatalogEntry.jsp?catalogId=LDC2004L02`) and SAMA 3.1 (`http://www.ldc.upenn.edu/Catalog/CatalogEntry.jsp?catalogId=LDC2010L01`)**: Restricted to paid Linguistic Data Consortium members and superseded for open-source NLP by `CAMeL Morph MSA` (`CC BY 4.0`).
5. **Quranic Arabic Corpus morphology/lemmas**: Annotated with high quality, but distributed under a non-commercial **`CC BY-NC-SA`** license (`https://github.com/madhav1k/OpenCorpus`), so it must be treated as reference-only rather than bundled.

*(Licensing discrepancy note on OpenITI: an older 2019 Masader/BigScience catalog entry at `https://github.com/bigscience-workshop/data_tooling/issues/278` listed `openiti_proc` as `CC BY 4.0`, whereas OpenITI's own official documentation (`http://openiti.org/documentation/`), current 2026 Zenodo archives (`https://zenodo.org/records/19861912`), and downstream classical lexicon builds consistently specify **`CC BY-NC-SA 4.0`**. `Lisan_MCP` must treat all OpenITI texts strictly as `CC BY-NC-SA 4.0`.)*

### Separating Code Licensing from Data Licensing

To keep `Lisan_MCP` permissively licensed, commercially safe where upstream licenses permit, and legally auditable, adopt a **Four-Layer License Isolation Architecture** patterned after `openislamicrepo` (`https://github.com/openislamicrepo/openislamicrepo`), `tahaalrowaily/dhad` (`https://github.com/tahaalrowaily/dhad`), `iqra` (`https://crates.io/crates/iqra`), and `arabic-dict-mcp`:

1. **Layer 1 — Engine Code and Skill (`Apache-2.0` or `MIT`)**: The Rust MCP server, Python ETL scripts, SQLite schema DDL, and `SKILL.md` live in the main Git repository with **zero embedded third-party lexicon blobs**. Originally authored Arabic orthography and grammar rule explanations are licensed under `CC BY 4.0` (matching the Agent Skills documentation convention at `https://github.com/agentskills/agentskills`).
2. **Layer 2 — Redistributable Core Data Pack (`CC BY 4.0` + `MPL-1.1-or-later`)**: Compiled into `lisan_core.db` and distributed as a versioned GitHub Release asset alongside a SHA-256 manifest (`data/manifest.json`) and `THIRD_PARTY_NOTICES.md`. Contains strictly permissive upstream datasets: **CAMeL Morph MSA** (`CC BY 4.0`), **Arabic WordNet 4.0** (`CC BY 4.0`), and **AyaSpell** (`MPL-1.1-or-later`).
3. **Layer 3 — ShareAlike and Copyleft Attachable Packs (`CC BY-SA 4.0` / `CC BY-SA 3.0` / `GPL-3.0`)**: Compiled into independent read-only SQLite files (`pack_wiktionary_ar.db`, `pack_lane.db`, `pack_arramooz.db`) that the Rust server mounts at runtime via SQLite `ATTACH DATABASE ... AS <pack> READONLY`. Keeping ShareAlike (`Wiktionary`, `Lane`) and GPL (`Arramooz`) data in distinct downloadable files with per-pack license manifests avoids propagating copyleft obligations into `lisan_core.db` or the `Apache-2.0` binary.
4. **Layer 4 — User-Run Local Fetcher (`lisan-fetch`) for Non-Commercial and BYOD Lexicons**: A local CLI utility downloads OpenITI classical lexicons (*Lisan al-Arab*, *Al-Qamus al-Muhit*, *Mukhtar al-Sihah* — `CC BY-NC-SA 4.0`) directly from Zenodo/GitHub onto the user's machine after displaying the non-commercial license terms, or imports locally owned dictionaries into `pack_user_classical.db`. No `NC` or copyrighted data is ever hosted in `Lisan_MCP`'s repository.

---

## 2. Arabic Spellcheckers, Morphological Analyzers, and Diacritizers

A trustworthy Arabic verification tool must draw a clear boundary between **pure rule/lexicon engines** (100% deterministic, zero hallucination, fully auditable) and **statistical/neural models** (probabilistic, necessary only when context dictates diacritics or syntactic case). Empirical diacritization benchmarks on the **CATT benchmark dataset** illustrate why Phase 1 must keep orthography deterministic while deferring contextual diacritization to an opt-in neural ONNX engine in Phase 3: deterministic rule systems (Mishkal, AlKhalil) and legacy statistical tools (Farasa) record 40.2%–65.8% word error rates, whereas lightweight local `Apache-2.0` neural character taggers (**CATT EO** and **CATT ED**) outperform cloud **GPT-4** on both character-level DER and word-level WER.



### Comprehensive Comparison of Arabic NLP Engines (Deterministic vs. Statistical/ML)

The table below compares mature and 2024–2026 Arabic spellchecking, morphological, diacritization, and grammatical error correction (GEC) tools across determinism, verified accuracy/speed, ecosystem footprint, licensing, and offline Windows 10/11 (x64) compatibility without Docker or GPU acceleration.

| Tool & Primary URL | Paradigm | Ecosystem & Footprint | Accuracy & Offline Speed Evidence | Exact License | Offline Windows 10/11 (x64) Readiness |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Hunspell + AyaSpell**<br>`https://github.com/hunspell/hunspell`<br>`https://crates.io/crates/hunspell-sys` | **100% Deterministic** (stem + affix rules) | C++ / Rust (`hunspell-sys` v0.3.1 `bundled`); ~1.3 MB dict; low single-digit MB RAM | Third-party native Hunspell benchmark (`https://mooncakes.io/docs/Careylq/spell@0.5.0`, English/system wordlist — Arabic-specific timing unverified): **3.0 ms** start, **7.0 ms** dict load, **0.38 µs/word** hit, **1.55 µs/word** miss (~800K w/s). Zero syntactic context. | Upstream Hunspell & AyaSpell: **LGPL / GPL / MPL** tri-license; verify `hunspell-sys` crate metadata on install | **Excellent** — compiles statically via MSVC into a single Rust `.exe` |
| **CAMeL Tools (v1.6.0) + CAMeL Morph MSA**<br>`https://github.com/CAMeL-Lab/camel_tools`<br>`https://pypi.org/project/camel-tools/`<br>`https://github.com/CAMeL-Lab/camel_morph` | **Analyzer: 100% Deterministic**;<br>Disambiguator: MLE / BERT | Python 3.11–3.14 + Rust compiler + `torch>=2.0` + `transformers>=4.44.0`; `morphology-db-msa-r13` 40.5 MB; `disambig-mle-calima-msa-r13` 88.7 MB | Analyzer recall on ATB Dev: **99.6% Lemma**, **98.8% Lemma+POS**, **96.2% Lemma+POS+Gloss**. Cached MLE CPU speed: ~1.5M words in ~2 min (~12.5K w/s; 25 min uncached). *(Legacy CALIMA-Star abstract notes `CC BY-NC-SA 3.0`; superseded by CAMeL Morph MSA.)* | Code: **MIT** (`https://opensource.org/licenses/MIT`);<br>`calima-msa-r13` / MLE: **GPL v2**;<br>`CAMeL Morph MSA`: **CC BY 4.0** | **High friction** — pulls PyTorch, requires Rust compiler, **excludes `camel-kenlm` / Dialect ID on Windows**, and community guides report CMake/Boost friction. Ideal for **offline ETL**, poor for end-user runtime. |
| **PyArabic (v0.6.15) & Ghalatawi (v0.1)**<br>`https://github.com/linuxscout/pyarabic`<br>`https://pypi.org/project/PyArabic/`<br>`https://github.com/linuxscout/ghalatawi` | **100% Deterministic** (character rules, regex, wordlist) | Pure Python; PyArabic wheel **126.4 KB**; minimal RAM | Fast Unicode normalization, number-phrase detection, and common orthography/punctuation autocorrection (`اذا→إذا`, `و الحليب→والحليب`). | **GPLv3** (PyArabic) / **GPL** (Ghalatawi) | **Clean** (pure Python), though PyArabic last released Jun 2022 and Ghalatawi is **stale** (SourceForge Sep 2012; open PyPI packaging bug #3) |
| **Qalsadi (v0.5.1), Naftawayh (v0.3), Mishkal**<br>`https://github.com/linuxscout/qalsadi`<br>`https://github.com/linuxscout/naftawayh`<br>`https://github.com/linuxscout/mishkal` | **Deterministic** (lexicon + syntax/semantic heuristics) | Pure Python + `arramooz-pysqlite` (6.3 MB) + `CodernityDB` cache | Mishkal + Qalsadi 0.5.0: **~240–303 tokens/sec** (174 s for 41,756 tokens; 3,428 s for 1.04M tokens). CATT diacritization: **16.48% CE DER / 60.84% CE WER**; KSAA-2026 dialectal blind test: 76.76% DER / 90.49% WER. Naftawayh is **stale** (~8 yrs). | **GPL / GPL-3.0** | **Clean** (pure Python), but slow throughput, high diacritization WER, and GPL copyleft |
| **AlKhalil Morpho Sys 2 & `farahidi`**<br>`http://alkhalil.oujda-nlp-team.net/`<br>`https://sourceforge.net/projects/alkhalil/`<br>`https://getsafety.com/packages/pypi/farahidi` | **100% Deterministic** (out-of-context morphosyntax) | Java `.jar` + XML DB (requires JVM; typical default JVM footprint ~220 MB); `farahidi` is pure Python | Author-reported coverage **>99%**; **97.18%** lemmatizer coverage in 2026 corpus study; **94.45%** test lemmatization accuracy on Nemlar. CATT diacritization: **14.23% CE DER / 53.41% CE WER**. | **UNCLEAR / CONFLICTING** upstream (listed variably as `GPL-3.0+`, `Apache-2.0`, or `unknown`); `farahidi` port is **GPL-3.0-or-later** | **Moderate friction** — requires Java on Windows + JVM warmup; verify upstream JAR license before reuse |
| **BAMA / Aramorph (v1.2)**<br>`https://sourceforge.net/projects/aramorph/`<br>`https://github.com/akhiar/aramorph` | **100% Deterministic** (3-table Buckwalter) | Perl / Java / Python (`pyaramorph`) | Legacy 2002–2005 baseline; superseded by `CAMeL Morph MSA` (an order of magnitude larger than SAMA 3.1). | **GPL-2.0** (Aramorph 1.2); BAMA 2.0 / SAMA 3.1 are **LDC Proprietary** | **Stale / Legacy** — do not adopt for new builds |
| **LanguageTool (`language-ar` v6.6)**<br>`https://github.com/languagetool-org/languagetool` | **Deterministic** (XML pattern rules + Java rules) | Java JVM (~200–300 MB RAM) | Actively ships Arabic `grammar.xml`, `ArabicTransVerbRule`, and `Arabic Punctuations Whitespace Rules` (contributed by Taha Zerrouki). | **LGPL-2.1-or-later** | **Heavy** (JVM runtime & memory overhead), but a high-value open reference rule catalog |
| **Rust Arabic Crates (2024–2026)**<br>`https://github.com/AbdeldjalilChougui/arabic-normalize`<br>`https://crates.io/crates/dhad`<br>`https://crates.io/crates/symspell_rs`<br>`https://crates.io/crates/spellbook/0.1.0` | **100% Deterministic** | Native Rust, zero runtime dependencies, <5 MB RAM | `arabic-normalize`: 256-entry lookup table, zero-copy fast path + Light10 stemmer. `dhad`: canonical hashing. `symspell_rs` v7.0: sub-ms Symmetric Delete lookup. `spellbook` v0.1.0: pure-Rust Hunspell (**alpha; `suggest` API not yet implemented**). | **MIT** (`arabic-normalize`, `dhad`, `symspell_rs`) | **Excellent** — static Windows x64 `.exe`. *(Audit note: **no published Rust Arabic crates named `Mazen` or `Arrab`** exist on crates.io or GitHub.)* |
| **Farasa & `farasapy`**<br>`https://farasa.qcri.org/`<br>`https://github.com/MagedSaeed/farasapy`<br>`https://aclanthology.org/N16-3003.pdf` | **Statistical** (SVM-rank linear kernels) | Java `.jar` binaries (**~200 MB** download) + Python wrapper; requires Java 1.7+ | **98.94%** WikiNews segmentation accuracy; 10–50× faster than MADAMIRA. CATT diacritization: **17.83% CE DER / 65.78% CE WER**. Known bug: inserts a stray space before `.` after diacritization. | **RESTRICTIVE — Non-Commercial / Research Only** (`farasapy` wrapper is MIT, which does NOT alter Farasa's binary terms) | **Exclude** — non-commercial binary license + JVM dependency |
| **SinaTools / Alma (v1.0.9, Apr 2026)**<br>`https://github.com/SinaLab/sinatools`<br>`https://pypi.org/project/SinaTools/` | **Neural (BERT)** + lexicon utilities | Python 3.10–3.11 + PyTorch & fine-tuned BERT downloads | Author-reported strong accuracy on morphology tagging (`Alma`), WSD (`Salma`), and NER (`Wojood`). | **MIT** (code; verify individual downloaded model licenses) | **Moderate friction** — requires Python + PyTorch + large BERT weights; unsuited for lightweight MVP |
| **CATT ONNX (`abjadai/catt`), `tashkeel-rs` & `tashkeel-nano`**<br>`https://github.com/abjadai/catt`<br>`https://arxiv.org/html/2407.03236v2`<br>`https://github.com/ieasybooks/tashkeel-rs`<br>`https://huggingface.co/ahmadsy/tashkeel-nano-1p1m-commercial` | **Lightweight Neural ONNX** (character tagger; 0% base-letter mutation) | Native Rust + CPU ONNX Runtime (`ort`); `tashkeel-nano` is **4.6 MiB ONNX** (1.08M params); `CATT EO` is **~18.9M params** | `CATT EO`: **8.76% CE DER / 7.09% No-CE DER** (beats GPT-4's 9.52% on CATT MSA benchmark; degrades to 28.34% DER on KSAA-2026 dialectal text). `tashkeel-nano`: **12.64% mean DER** across 4 test sets (5.85% `fadel_test`), 100% PyTorch-ONNX argmax agreement. *(Also see `libtashkeel` / `ZirekHQ/dengjen-tashkeel`.)* | **Apache-2.0** (CATT relicensed from CC-BY-NC to Apache-2.0; `tashkeel-rs` MIT; **caveat**: both disclose Tashkeela `GPL-2.0` training-data lineage transparently) | **Excellent (Phase 3 Opt-In)** — `tashkeel-rs` ships prebuilt Windows x86_64 binaries needing only `onnxruntime.dll` + Microsoft VC++ v14 x64 Redistributable; zero GPU or Python |
| **CAMeL-Lab Text-Editing GEC (ACL 2025)**<br>`https://github.com/CAMeL-Lab/text-editing`<br>`https://arxiv.org/abs/2503.00985` | **Lightweight Neural Encoder** (`BertForTokenClassification` edit tagger) | PyTorch/Transformers (2-pass `nopnx` + `pnx`; exportable to ONNX, though exact quantized ONNX size is unverified upstream) | **>6× faster** than Seq2Seq Arabic GEC (`AraBART` / `AraT5`); achieves **80.3% F0.5 (QALB-14)** and **80.5% F0.5 (QALB-15)** vs. **67% F0.5** for GPT-4 (and beats `CAMeL-Lab/arabart-qalb15-gec-ged-13` at 79.6% / 80.3% with far lower latency). | **MIT** (`https://github.com/CAMeL-Lab/text-editing/blob/master/LICENSE`; verify QALB/ZAEBUC checkpoint redistribution terms before bundling weights) | **Good (Phase 3 Opt-In)** if exported to quantized ONNX and invoked via Rust `ort`; avoids slow autoregressive decoding |

### Critical Takeaway for Windows 10/11 Offline Execution

Two architectural realities stand out from this audit. First, **no existing Rust crate implements full Arabic morphological analysis**, while **no mature Python or Java Arabic NLP suite installs cleanly without runtime friction on Windows 10/11** (`CAMeL Tools` pulls PyTorch and drops `camel-kenlm`; `AlKhalil`, `Farasa`, and `LanguageTool` require a JVM; `Mishkal` runs at ~240–303 tokens/sec under GPL-3.0). Second, **deterministic orthography/lexicon verification and contextual neural inference belong in separate layers**: deterministic rules and compiled lexicons handle spelling, Hamza, `ة/ه`, `ى/ا/ي`, punctuation, and root/lemma lookup with 0% hallucination, whereas ONNX character/token taggers (`tashkeel-nano`, `CATT EO`, `CAMeL-Lab/text-editing`) should remain strictly opt-in Phase 3 CPU plugins.

---

## 3. Structured Arabic Orthography, Punctuation, Common Errors, and Grammar Rules

Every diagnostic returned by `Lisan_MCP` must carry a **verifiable taxonomic ID**, a **severity tier** (`error` vs. `style_advisory`), a **plain-Arabic explanation**, and a **normative citation**. Rather than inventing an ad-hoc taxonomy, `Lisan_MCP` should anchor its rule namespace on two open academic frameworks:

1. **ARETA (`https://github.com/CAMeL-Lab/arabic_error_type_annotation`, `MIT`, Belkebir & Habash, CoNLL 2021, `https://aclanthology.org/2021.conll-1.47/`)**: Defines **7 classes and 26 error tags** spanning Orthography (`OA`, `OH`, `OT`, `OW`, `ON`, `OC`, `OD`, `OG`, `OM`, `OR`, `OS`), Morphology (`MI`, `MT`), Syntax (`XC`, `XF`, `XG`, `XN`, `XM`, `XT`), Semantics (`SF`, `SW`), Punctuation (`PC`, `PM`, `PT`), Merge (`MG`), and Split (`SP`).
2. **ArabiGEE (Elhady, Kallas, Habash, & Alhafni, Jun/Nov 2026, `https://arxiv.org/abs/2606.10765`)**: Defines the first **hierarchical Arabic Grammatical Error Explanation (GEE) taxonomy** spanning orthographic, morphological, syntactic, and lexical dimensions, showing that a single Arabic mistake frequently requires layered explanations (for instance, `Hamza > Mid Waw > Damma` paired with `Case > Nominative > Subject`).

### Verifiable Deterministic Orthography Rules (`الإملاء`)

Empirical analyses of the Penn Arabic Treebank report that confusion across Alef/Hamza, Ya/Alif-Maqsura, and Ha/Ta-Marbuta alone affects **11% of all words (~4.5 errors per sentence)**. Grounded in the orthographic decisions of the **Academy of the Arabic Language in Cairo** and the **Damascus Arabic Language Academy (*قواعد الإملاء*, 2010)**, the deterministic orthography engine decomposes cleanly into eight high-precision rule families:

| Rule Family (`rule_id` prefix) | ARETA Tag | Deterministic Check Mechanism | Sample Plain-Arabic Explanation (`rule_explanation_ar`) | Regional & Precision Guardrail |
| :--- | :---: | :--- | :--- | :--- |
| **همزة الوصل والقطع**<br>`OH.HAMZA.INITIAL.*` | `OH` | Closed-set + morphological check: `وصل` in أمر الثلاثي (`اكتب`), ماضي/أمر/مصدر الخماسي والسداسي (`انطلاق، استخدام`), الأسماء المحفوظة (`اسم، ابن، اثنان، امرأة...`), و«ال»؛ `قطع` in الرباعي (`إكرام، أرسل`) والحروف (`إلى، إنّ، أو، إذا`). | «كلمة (استخدام) مصدر لفعل سداسي (استخدم)، وهمزة مصادر الخماسي والسداسي همزة وصل تُكتب ألفًا بلا همزة. للاختبار: أضف الواو قبلها (واستخدام) فتسقط الهمزة في النطق.» | Permit `الاثنين` (Monday) without hamza; distinguish verb `أبن` vs. noun `ابن` via morphology. |
| **الهمزة المتوسطة**<br>`OH.HAMZA.MEDIAL.*` | `OH` | Vocalized inputs: exact `قاعدة أقوى الحركتين` (كسرة > ضمة > فتحة > سكون) + exceptions (`قراءة، مروءة، هيئة`). Unvocalized inputs: lexicon-verified errors (`مسؤل→مسؤول`, `سئال→سؤال`). | «تُكتب الهمزة المتوسطة حسب أقوى الحركتين (حركتها وحركة ما قبلها)، وأقواها الكسرة (ئ) ثم الضمة (ؤ) ثم الفتحة (أ) ثم السكون.» | **Configurable `orthography_school`**: accept both Cairo (`شئون، مسئول`) and Levant/Gulf (`شؤون، مسؤول`) so valid regional conventions are never flagged as errors. |
| **الهمزة المتطرفة**<br>`OH.HAMZA.FINAL.*` | `OH` | Governed solely by the preceding letter's vowel (`شاطئ، تباطؤ، قرأ، شيء/جزء/ضوء`); plus tanween-fath seating (`شيئًا`, `جزءًا`, `سماءً` — flagging double alif `سماءاً` / `مساءاً`). | «تُكتب الهمزة المتطرفة على السطر إذا سبقها حرف ساكن أو حرف مد مثل (شيء، بطيء، جزء)، ولا تُكتب على ياء (شيئ)، ولا يُزاد بعدها ألف تنوين إذا سبقتها ألف (سماءً لا سماءاً).» | Uncontested across all Arabic academies; high precision even on unvocalized text. |
| **التاء المربوطة والهاء**<br>`OT.TAMARBUTA.*` | `OT` | Exact lexicon check against `CAMeL Morph` / `AyaSpell`: flag words ending in `ه` that are valid **only** with `ة` (`مدرسه→مدرسة`, `الصحه→الصحة`, `مشاركه→مشاركة`). | «تُكتب بالتاء المربوطة (ة) لأنها تُنطق تاءً عند الوصل أو التنوين (مدرسةٌ جميلة)، بخلاف الهاء الأصلية أو ضمير الغائب (مياه، كتابه).» | **Strict Ambiguity Whitelist**: never auto-flag valid `ه/ة` minimal pairs (`وجه/وجهة`, `عليه/علية`, `فيه/فية`, `مياه`, `هذه`, `الله`). |
| **الألف المقصورة والممدودة والياء**<br>`OA.ALEF_YEH.*` | `OA` | Closed high-frequency error map (`فى→في`, `التى→التي`, `الذى→الذي`, `على`, `إلى`, `حتى`) + triliteral/extended stem check (`دعا` from `يدعو`, not `دعى`; `دنيا` after `ي` except proper noun `يحيى`). | «الفعل الثلاثي (دعا) أصل ألفه واو بدليل المضارع (يدعو)، فتُكتب ألفه ممدودة (ا) لا مقصورة (ى). أما حرف الجر (في) فيُكتب بالياء المنقوطة.» | Never auto-convert `علي` (proper name / prepositional + `ي`) to `على`; respect regional dotless-ya settings if explicitly opted in. |
| **ألف التفريق**<br>`OW.ALIF_FARIQA.*` | `OW` | Distinguish plural-subject `واو الجماعة` (requires `ا`: `كتبوا، لن يذهبوا`) from radical `و` (`يدعو، نرجو، يصفو` — flag `نرجوا/أرجوا`) and construct sound masculine plurals (`معلمو المدرسة` — flag `معلموا`). | «الواو في الفعل (نرجو) أصلية من بنية الفعل وليست واو الجماعة، ولذلك لا تُزاد بعدها ألف التفريق.» | Exclude verbs where `واو الجماعة` attaches to an enclitic pronoun (`ضربوهم` — no alif before enclitic). |
| **الضاد والظاء**<br>`OR.DAD_ZAA.*` | `OR` | Leverage Arabic's closed ~32-root `ظ` inventory to deterministically flag non-words (`الضهيرة→الظهيرة`, `موضف→موظف`, `حفض→حفظ`). | «تُكتب بالظاء (الظهيرة) من الجذر (ظ هـ ر)، وليس بالضاد، فالتفريق بين الضاد والظاء يغيّر المعنى كليًّا.» | **Never auto-fix valid minimal pairs** (`ضلّ/ظلّ`, `حضر/حظر`, `غيض/غيظ`, `نضر/نظر`); emit an optional non-blocking warning only if requested. |
| **ال الشمسية والقمرية والحروف المحذوفة والمضاعفة**<br>`OM.LAM_DOUBLED.*` / `OD.SHAMSIYA.*` / `MG.*` | `OM`, `OD`, `MG` | On vocalized text: verify `ال الشمسية` places shadda on the following sun letter (`الشَّمس`) with no sukun on `ل`, while `ال القمرية` places sukun on `ل` (`الْقَمر`) with no shadda on the moon letter. On unvocalized text: flag dropped/extra `ل` (`اليل→الليل`, `لالمدرسة→للمدرسة`, `الذين` vs `اللذان/اللتان`), silent-alif insertions (`لاكن→لكن`, `هاذا→هذا`), and merged formulas (`انشاء الله→إن شاء الله`). | «عند دخول (ال) التعريف على اسم يبدأ بلام (ليل، لغة) تبقى اللامان معًا (الليل، اللغة)، وعند دخول لام الجر تُحذف الألف فقط مع الإدغام (لِلَّيل، لِلمدرسة لا لالمدرسة). وتُكتب (إن شاء الله) منفصلةً لأن وصلها (إنشاء) يغيّر المعنى إلى البناء.» | Whitelist foreign loanwords and proper nouns beginning with `ل` before flagging doubled-lam patterns. |

### Punctuation and Typography (`علامات الترقيم والطباعة`)

In the QALB corpus, **punctuation errors account for ~40% of all annotated edits**, while **detached conjunction `و` (`SP`) accounts for ~6%**. Four deterministic checks directly grounded in W3C's **Arabic Layout Requirements (`https://www.w3.org/TR/alreq/`)**, Cairo Academy punctuation standards, `Ghalatawi`, and LanguageTool's `Arabic Punctuations Whitespace Rules` achieve near-100% precision:

1. **Script-matched punctuation (`PC.SCRIPT_MISMATCH`)**: Flag ASCII `,` (`U+002C`), `;` (`U+003B`), and `?` (`U+003F`) when bounded by Arabic words, recommending Arabic comma `،` (`U+060C`), Arabic semicolon `؛` (`U+061B`), and Arabic question mark `؟` (`U+061F`). Exclude numeric separators (`3,500`), URLs, and Latin clauses.
2. **Punctuation attachment spacing (`PC.WHITESPACE`)**: Enforce zero spaces before `.` `،` `؛` `:` `؟` `!`, exactly one space after (unless followed by a closing bracket, quotation mark, or line break), and zero interior padding inside brackets/guillemets (`( نص )` → `(نص)`, `« نص »` → `«نص»`).
3. **Conjunction `و` attachment (`SP.WAW_SPACE`)**: Flag standalone `و ` preceding an Arabic word (`الخبز و الحليب` → `الخبز والحليب`), explaining that Arabic `واو العطف` attaches directly to the following word. Exclude enumerations (`أ، ب، و`) and linguistic metalanguage (`حرف و`).
4. **Unicode and foreign-keyboard hygiene (`OR.UNICODE_HYGIENE`)**: Detect Persian Kaf (`ک` `U+06A9` → `ك`), Farsi Yeh (`ی` `U+06CC` → `ي`), Urdu Heh (`ہ`/`ھ` → `ه`), decorative tatweel (`ـ` `U+0640`), and stray PDF directional control marks (`U+200E`/`U+200F`) embedded inside Arabic words.

### Common Arabic Writing Mistakes (`الأخطاء اللغوية الشائعة`) and Copyright Hygiene

Open curated rule references include **`Ghalatawi`** (`GPL`, `https://github.com/linuxscout/ghalatawi`), **LanguageTool `language-ar`** (`LGPL-2.1-or-later`, `https://github.com/languagetool-org/languagetool`), QCRI's **`Nahw`** dataset (`Apache-2.0`, `https://github.com/qcri/nahw-arabic-grammar-benchmark`), and UX copywriting guides such as `ux-araby` (`https://github.com/abadLife/ux-araby/tree/main`). By contrast, **`Tibyan`** (`https://pmc.ncbi.nlm.nih.gov/articles/PMC12190623/`, 6,192 synthetic pairs) is **`CC BY-NC 4.0`**, `A7'ta` (466–470 pairs from a press guide) is tiny and largely incomplete, and canonical Arabic style books—such as **Al Jazeera's Style Guide (*دليل الجزيرة الأسلوبي*)**, Mustafa Jawad's ***قل ولا تقل* (1970)**, and Marwan al-Bawwab & Ismail Marwa's ***دليل الأخطاء الشائعة في الكتابة والنطق*** —are **copyrighted literary works** whose verbatim entries must never be copied.

Because grammatical facts and linguistic rules are not copyrightable, `Lisan_MCP` must ship an **originally authored TOML/SQLite rule pack (`CC BY 4.0`)** phrased in clean contemporary Arabic and attributing normative authority to the Cairo or Damascus Academies. Crucially, the rule pack must separate **`severity: "error"`** (uncontested structural or orthographic mistakes such as `سوف لن` → `لن`, repeated `كلما ... كلما`, `لم يمضي` → `لم يمضِ`, `لا تنسى` → `لا تنسَ`, `انشاء الله` → `إن شاء الله`, `نرجوا` → `نرجو`) from **`severity: "style_advisory"`** (contested *قل ولا تقل* debates where Academy resolutions or classical usage accept modern forms, such as `مدراء` vs. `مديرون`, `تواجد` vs. `وُجد`, `بعضهم البعض` vs. `بعضهم بعضًا`, `أثر على` vs. `أثر في`, or `الكافة` vs. `كافة`). Explaining both the classical preference and modern Academy allowances prevents prescriptive purism from alienating native Arabic writers.

### High-Precision Deterministic Grammar Rules (`النحو`)

Without a deep syntactic parser, deterministic rules can still achieve high precision on six Arabic syntactic phenomena that expose **explicit orthographic or closed-class structural signals**:

1. **Future + future-negation clash (`XT.SAWFA_LAN`)**: Flag `سوف لن` or `سوف لا` → `لن`, because `لن` already carries future tense alongside negation.
2. **Definite article on `غير` (`XF.AL_GHAYR`)**: Flag `الغير + [صفة/اسم]` (`الغير مقبول` → `غير المقبول`, `الغير قانوني` → `غير القانوني`), since `غير` is annexed (`ملازمة للإضافة`) and definiteness belongs on the following `مضاف إليه`. Guardrail: whitelist standalone `الغير` meaning "third parties/others" (`حقوق الغير`, `الإضرار بالغير`), which the Cairo Academy permits.
3. **Retained `ن` in dual and sound-masculine-plural `إضافة` (`MI.IDAFA_NUN_DROP`)**: Flag an indefinite dual/plural noun ending in `ون`/`ين`/`ان` immediately followed by a definite noun (`مهندسين الشركة` → `مهندسي الشركة`, `معلمون المدرسة` → `معلمو المدرسة`, `طالبان العلم` → `طالبا العلم`). Guardrail: verify via Phase 2 `CAMeL Morph` analysis that the first token is an indefinite dual/plural noun (not a verb such as `يعلمون` or a singular stem such as `ميدان`/`ياسمين`) and that the following token is a noun rather than a verb or agreeing adjective.
4. **Number-gender polarity and counted-noun agreement (`XG.NUM_AGREEMENT`, `XN.NUM_COUNTED`)**: Enforce reverse gender polarity for `3–10` against the singular lemma of the plural counted noun (`ثلاث رجال` → `ثلاثة رجال`; `خمسة طالبات` → `خمس طالبات`) and require a singular accusative `تمييز` after `11–99` (`عشرون طلاب` → `عشرون طالبًا`, `خمسة عشر كتب` → `خمسة عشر كتابًا`), powered by Phase 2 morphological gender/number lookups.
5. **Orthographically visible case and mood violations (`XC.VISIBLE_CASE`, `MI.JUSSIVE_WEAK`)**: Catch preposition + nominative dual/sound-masculine-plural/five-noun mismatches (`في المسلمون` → `في المسلمين`, `إلى أخوك` → `إلى أخيك`); **`إنَّ` and its sisters** + immediate nominative subject (`إنّ المهندسون` → `إنّ المهندسين`, `إنّ أخوك` → `إنّ أخاك`); **`كان` and its sisters** + overt nominative dual/plural/five-noun predicate (`كان المهندسون حاضرون` → `حاضرين`, `ليس أخوك ذو مال` → `ذا مال`); and jussive particles (`لم`, `لما`) + defective verb retaining a final weak letter (`لم يمضي` → `لم يمضِ`, `لم يدعو` → `لم يدعُ`), carefully restricting `لا` checks to unambiguous 2nd-person `لا الناهية` structures (`لا تنسى` → `لا تنسَ`).
6. **High-confidence verb-preposition transitivity (`SW.TRANS_VERB`)**: Flag uncontested mismatches modeled on LanguageTool's `ArabicTransVerbRule` (e.g., `اعتذر على` → `اعتذر عن`), keeping contested usages in `style_advisory`.

### What Cannot Be Checked Reliably by Rules Alone

Honesty about deterministic limits is what keeps false positives near zero. Pure rules **cannot** reliably check: (1) unvocalized case endings (`الإعراب`) on regular singulars, broken plurals, and sound feminine plurals where no letter encodes case; (2) long-distance subject–verb or noun–adjective agreement spanning relative clauses, parentheticals, or VSO/SVO inversions (requiring a dependency parser like `CAMeLParser 2.0`); (3) context-dependent real-word substitutions (`SW`) and valid homographic minimal pairs (`ضل/ظل`, `على/علي`, `ساقَ/ساقُ`, `من/عن`); (4) missing interior punctuation (`PM`) in syndetic Arabic prose linked by `و` and `فـ`; and (5) unvocalized active vs. passive voice (`كَتَبَ` vs. `كُتِبَ`) or nuanced idiomatic collocations.

---

## 4. Recommended Technical Architecture (Rust vs. Python vs. Hybrid)

### Architectural Trade-Off Comparison for Windows 10/11 (x64)

Local MCP servers over `stdio` are spawned as child processes by AI hosts (Claude Desktop, Claude Code, Cursor, VS Code, Codex). On Windows 10/11, cold-start latency, RAM overhead, packaging simplicity, and stdout JSON-RPC hygiene directly dictate day-to-day reliability. Independent developer benchmarks comparing MCP server runtimes (`https://www.tmdevlab.com/mcp-server-performance-benchmark-v2.html`, `https://menuagentic.com/blogs/fastmcp-vs-typescript-sdk-vs-mcp-go-vs-rmcp/`, and `https://aigrowthagent.co/articles/mcp-framework-comparison-2026/`) alongside our empirical SQLite 3.46.1 Arabic query timings quantify the gap between Rust and Python.



| Dimension | Option A: Pure Rust MCP + SQLite | Option B: Pure Python MCP (`FastMCP` / `mcp`) | Option C (Recommended): Hybrid (Offline Python Build + Native Rust MCP Server) |
| :--- | :--- | :--- | :--- |
| **MCP SDK & Protocol (Dec 2026)** | Official **`rmcp`** (`https://github.com/modelcontextprotocol/rust-sdk`, `Apache-2.0`, Tier 1 SDK; v3.17.0 & 4,278 stars per Dec 26, 2026 `xerj.org` audit; supports `2026-07-28` & `2025-11-25`) | **`FastMCP` v4.2.11** (`https://github.com/PrefectHQ/fastmcp`, `Apache-2.0`) or official **`mcp` v2.3+/2.4.1** (`https://github.com/modelcontextprotocol/python-sdk`, `MIT`, `MCPServer`); dual-era negotiation | **`rmcp` v3.x** at runtime (`stdio`, `macros`, `outputSchema`); Python confined strictly to offline dev/CI ETL |
| **Cold Startup Latency** | **~5–20 ms** (engineering estimate informed by 3 ms native Hunspell & 4–6 ms compiled Go MCP benchmarks; no Windows-specific `rmcp` cold-start benchmark found) | **448–631 ms** for Python MCP framework alone (Oct 2026 `aigrowthagent.co` benchmark), plus multi-second load when initializing `CAMeL Tools` tables | **~5–20 ms** (`lisan-mcp.exe` opens pre-indexed SQLite DB instantaneously without deserializing Python dicts) |
| **Steady-State RAM** | **10.9 MB** (`tmdevlab.com` `rmcp` benchmark) + ~16 MB capped SQLite page cache | **150–600+ MB** (CPython + `CAMeL Tools` / PyTorch overhead) | **~15–30 MB** (Phase 1–2); bounded ~150–350 MB only if user enables Phase 3 ONNX |
| **Throughput & Latency** | **4,845 RPS** (`tmdevlab.com`), **0.38 ms** p50 request handling (`menuagentic.com`) | **259 RPS** (4 workers, `tmdevlab.com` FastMCP benchmark); **26.45 ms** avg latency (`tmdevlab.com` v1); GIL serializes CPU work | **4,845 RPS** protocol ceiling; **<0.5 ms** combined deterministic SQLite lookup + MCP overhead |
| **Windows 10/11 Distribution Friction** | **Zero** — single static `.exe` + `.db` file (statically bundled SQLite via `rusqlite`) | **Severe** — requires Python 3.11–3.14 + venv/`uv`; `camel-tools` pulls `torch>=2.0`, requires a Rust compiler, and disables `camel-kenlm` on Windows | **Zero for end users** — single release `.zip` (`lisan-mcp.exe` + `lisan_core.db`); no Python, JVM, or Docker |
| **Arabic NLP Ecosystem Access** | **Weak** for ETL — forces writing custom Rust parsers for ALMOR, WN-LMF, OpenITI, and ARETA | **Unmatched** (`CAMeL Tools`, `CAMeL Morph`, `ARETA`, `PyArabic`, Hugging Face datasets) | **Best of both worlds** — Python drives ETL & ARETA evaluation; Rust executes compiled DB & deterministic rules |
| **Maintainability** | Single-language repo, but high ongoing cost porting upstream Python NLP formats and evaluation scripts | Single Python codebase for rapid iteration, but fragile dependency maintenance across Windows Python/PyTorch/SDK upgrades | **High long-term maintainability** — two languages separated by an immutable SQLite schema contract + golden cross-language normalization tests |
| **AI-Agent Reliability** | Compile-time JSON Schema + `serde` guarantees; zero risk of noisy third-party `print()` calls corrupting `stdio` JSON-RPC | Elevated risk of third-party NLP libraries writing banners/warnings to `stdout` and breaking `stdio` JSON-RPC | **Maximum reliability** — strict `stderr`-only logging, static typing, deterministic cross-platform builds |

### End-to-End Hybrid System Topology

Option C isolates every heavyweight dependency inside the offline developer build pipeline while delivering a compact, self-contained Windows executable that mounts optional classical lexicons and CPU ONNX models only when explicitly enabled by the user.



### Concrete SQLite + FTS5 Schema and the Arabic Normalization Trap

Empirical testing directly on **SQLite 3.46.1** exposes a critical failure mode in naive Arabic FTS5 configurations. Creating an FTS5 table with `tokenize='unicode61 remove_diacritics 2'` and inserting vocalized or variant Arabic words (`مَدْرَسَة`, `مـــدرسة`, `إسلام`, `أحمد`, `آمن`, `ٱسم`, `على`) yields **zero matches (`[]`) across all seven plain queries** (`مدرسة`, `اسلام`, `احمد`, `امن`, `اسم`, `علي`, `مدرسه`). SQLite's `unicode61` tokenizer removes diacritics primarily on Latin-script canonical decompositions (`https://sqlite.org/fts5.html`); it leaves Arabic `Mn` combining marks (`U+064B–U+065F`, `U+0670`, `U+06D6–U+06ED`) intact, retains `Lm` tatweel (`U+0640`), and cannot fold distinct Arabic `Lo` characters (`أ`, `إ`, `آ`, `ٱ`, `ى`, `ة`, `ک`, `ی`).

To eliminate silent search misses while keeping spelling checks exact, `Lisan_MCP` must execute **deterministic two-tier Arabic normalization** in application code—using identical lookup tables in the Python ETL builder and Rust `arabic-normalize` runtime (`https://github.com/AbdeldjalilChougui/arabic-normalize`), verified by a cross-language golden byte test—and index those pre-normalized columns into both B-tree indexes and an **external-content FTS5 table**:

1. **Tier 1 — Strict Normalization (`*_plain`)**: NFKC + strip harakat (`U+0610–U+061A`, `U+064B–U+065F`, `U+0670`, `U+06D6–U+06ED`), tatweel (`U+0640`), and bidi controls + fold Persian `ک→ك` and `ی→ي`. **Preserves** `أ إ آ ا`, `ة ه`, and `ى ي` so spelling diagnostics never conflate distinct orthographic characters.
2. **Tier 2 — Search-Folded Normalization (`*_search`)**: Applies Tier 1 + unifies `أ إ آ ٱ → ا`, `ة → ه`, and `ى → ي` for forgiving lookup recall across user queries.

```sql
PRAGMA page_size = 4096;
PRAGMA journal_mode = OFF;        -- Immutable read-only distribution DB
PRAGMA foreign_keys = ON;

CREATE TABLE sources (
    source_id           TEXT PRIMARY KEY,  -- e.g. 'camel_morph_msa_1_0', 'awn_4_0'
    title_ar            TEXT NOT NULL,
    title_en            TEXT NOT NULL,
    license_spdx        TEXT NOT NULL,     -- e.g. 'CC-BY-4.0', 'MPL-1.1'
    redistribution_tier TEXT NOT NULL,     -- 'core_permissive' | 'copyleft_pack' | 'user_nc'
    upstream_url        TEXT NOT NULL,
    version             TEXT NOT NULL,
    sha256              TEXT NOT NULL
);

CREATE TABLE lexicon_entries (
    entry_id        INTEGER PRIMARY KEY,
    lemma_vocalized TEXT NOT NULL,         -- Display form: 'مَدْرَسَةٌ'
    lemma_plain     TEXT NOT NULL,         -- Tier-1 strict: 'مدرسة'
    lemma_search    TEXT NOT NULL,         -- Tier-2 folded: 'مدرسه'
    root            TEXT,                  -- Space-separated radicals: 'د ر س'
    pattern         TEXT,                  -- Morphological pattern (wazn): 'مَفْعَلَة'
    pos             TEXT NOT NULL,         -- 'noun' | 'verb' | 'adj' | 'func' | ...
    gender          TEXT,                  -- 'm' | 'f' | 'mf' | NULL
    number_val      TEXT,                  -- 'sg' | 'du' | 'pl' | NULL
    gloss_ar        TEXT,                  -- Arabic definition (where available)
    gloss_ar_search TEXT,                  -- Tier-2 folded Arabic gloss for FTS5
    gloss_en        TEXT,                  -- English gloss (CAMeL Morph / AWN / Lane)
    examples_json   TEXT,                  -- JSON array of attested examples
    source_id       TEXT NOT NULL REFERENCES sources(source_id),
    source_ref      TEXT                   -- Volume/page/synset/entry citation
);

CREATE INDEX idx_lex_plain   ON lexicon_entries(lemma_plain);
CREATE INDEX idx_lex_search  ON lexicon_entries(lemma_search);
CREATE INDEX idx_lex_root    ON lexicon_entries(root);
CREATE INDEX idx_lex_pattern ON lexicon_entries(pattern);

-- External-content FTS5 indexed strictly on pre-normalized Arabic columns
CREATE VIRTUAL TABLE lexicon_fts USING fts5(
    lemma_search,
    root,
    gloss_ar_search,
    content='lexicon_entries',
    content_rowid='entry_id',
    tokenize='unicode61'
);

-- Phase 2 compact morphological index (compiled offline from CAMeL Morph MSA)
CREATE TABLE morph_stems (
    stem_id        INTEGER PRIMARY KEY,
    stem_plain     TEXT NOT NULL,
    stem_vocalized TEXT NOT NULL,
    lemma_id       INTEGER NOT NULL REFERENCES lexicon_entries(entry_id),
    cat_id         INTEGER NOT NULL,       -- Prefix/suffix compatibility class
    pos            TEXT NOT NULL,
    features_mask  INTEGER NOT NULL        -- Packed bitmask: gender/number/person/tense/voice
);
CREATE INDEX idx_stem_plain ON morph_stems(stem_plain);

-- Verifiable, plain-Arabic orthography, punctuation, style & grammar rules
CREATE TABLE rules (
    rule_id             TEXT PRIMARY KEY,  -- e.g. 'OH.HAMZA.WASL.MASDAR_6'
    areta_tag           TEXT NOT NULL,     -- e.g. 'OH', 'OT', 'OA', 'OW', 'PC', 'SP', 'XG'
    arabigee_path       TEXT NOT NULL,     -- e.g. 'Orthography > Hamza > Initial > Wasl'
    severity            TEXT NOT NULL,     -- 'error' | 'style_advisory'
    orthography_school  TEXT NOT NULL DEFAULT 'general', -- 'general' | 'cairo' | 'levant_gulf'
    rule_title_ar       TEXT NOT NULL,
    rule_explanation_ar TEXT NOT NULL,
    examples_json       TEXT NOT NULL,
    source_citation     TEXT NOT NULL
);
```

Optional attachable packs (`pack_wiktionary_ar.db`, `pack_lane.db`, `pack_arramooz.db`, `pack_user_classical.db`) reuse the identical `sources`, `lexicon_entries`, and `lexicon_fts` table definitions so the Rust runtime queries across them uniformly via read-only `ATTACH DATABASE`. Empirical benchmarking of this exact schema on SQLite 3.46.1 with **50,000 Arabic rows**, 3 B-tree indexes, and a populated external-content FTS5 index (after `VACUUM`) measured **20.72 MB** on disk, **0.030 ms (30.2 µs)** average exact B-tree lookup latency, and **0.065 ms (65.3 µs)** average normalized FTS5 search latency. In Rust, configure `rmcp` with `default-features = false, features = ["base64", "macros", "server", "transport-io"]` (omitting `chrono` per `rmcp`'s `RUSTSEC-2026-0543` guidance) and `rusqlite` with `features = ["bundled"]` so SQLite + FTS5 compiles statically into `lisan-mcp.exe` with zero external DLLs.

---

## 5. MCP Tool Surface and Companion AI Skill Design

### Minimal, High-Signal MCP Tool Contract (6 Tools)

To prevent tool bloat and keep `tools/list` context overhead minimal, `Lisan_MCP` exposes exactly **six read-only, deterministic tools**. All six tools publish **JSON Schema 2020-12** `inputSchema` and `outputSchema` definitions (`https://modelcontextprotocol.io/specification/2025-11-25/server/tools`, `https://modelcontextprotocol.io/seps/2106-json-schema-2020-12`), return `structuredContent` alongside concise readable text, and declare MCP annotations `readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`, and `openWorldHint: false` to advertise closed-world, offline execution (`https://modelcontextprotocol.io/docs/2026-07-28/develop/build-server`, `https://blog.modelcontextprotocol.io/posts/2026-03-16-tool-annotations/`). Tool-level business errors (such as an unknown `rule_id` or missing optional pack) return `isError: true` with actionable guidance so the agent can self-correct, reserving JSON-RPC protocol errors strictly for malformed requests. All server logs write strictly to `stderr` so `stdout` carries pure JSON-RPC.

| Tool Name | Purpose | Primary Inputs | Key Structured Outputs |
| :--- | :--- | :--- | :--- |
| `check_spelling` | Deterministic orthography verification (Hamza, `ة/ه`, `ى/ا/ي`, `ألف التفريق`, `ض/ظ`, `ال الشمسية/القمرية`, OOV words) with protected-span masking | `text`, `orthography_school?` (`general`/`cairo`/`levant_gulf`), `check_quotes?` (`false`) | `issues[]`, `protected_spans_skipped[]`, `summary` |
| `check_style` | Punctuation (`،` `؛` `؟`), whitespace/`و` spacing, common linguistic errors (`الأخطاء الشائعة`), and high-precision grammar (`النحو`) | `text`, `include_advisories?` (`true`), `check_quotes?` (`false`) | `issues[]` (separating `error` vs. `style_advisory`), `protected_spans_skipped[]` |
| `lookup_lexicon` | Exact, search-folded, root-based, or FTS5 dictionary lookup across core and attached optional SQLite packs | `query`, `mode?` (`auto`/`exact`/`root`/`fts`), `packs?`, `limit?` (`10`) | `entries[]` (`lemma_vocalized`, `root`, `pattern`, `pos`, `gloss_ar`, `gloss_en`, `source_citation`, `license_spdx`) |
| `analyze_word` | Deterministic morphological decomposition returning all valid out-of-context analyses (zero hallucination) | `word`, `preserve_input_tashkeel?` (`true`) | `analyses[]` (`vocalized`, `lemma`, `root`, `pattern`, `proclitics`, `stem`, `enclitics`, `pos`, `features`, `source_citation`) |
| `explain_rule` | Retrieves plain-Arabic explanation, ArabiGEE path, Academy citations, and contrasting examples for a `rule_id` or topic | `rule_id?` or `topic_query?` | `rule_id`, `areta_tag`, `arabigee_path`, `rule_title_ar`, `rule_explanation_ar`, `examples[]`, `source_citation` |
| `suggest_fixes` | Ranked deterministic correction candidates for a flagged token using `symspell_rs` + Arabic confusion-matrix costs | `word`, `max_distance?` (`2`), `limit?` (`5`) | `candidates[]` (`suggestion`, `edit_distance`, `rule_id`, `confidence`, `source_citation`) |

#### Clean JSON Input and Output Contract (`check_spelling` / `check_style`)

```json
// Example Input Payload (check_spelling / check_style)
{
  "text": "إستخدام الذكاء الاصطناعي و الحاسوب يوافق قوله تعالى: ﴿وَقُلْ رَبِّ زِدْنِي عِلْمًا﴾.",
  "orthography_school": "general",
  "include_advisories": true,
  "check_quotes": false
}
```

```json
// Canonical Structured Output Payload
{
  "tool_version": "1.0.0",
  "orthography_school": "general",
  "protected_spans_skipped": [
    {
      "span": { "start_char": 53, "end_char": 84 },
      "reason": "quranic_ornate_brackets",
      "excerpt": "﴿وَقُلْ رَبِّ زِدْنِي عِلْمًا﴾"
    }
  ],
  "issues": [
    {
      "span": { "start_char": 0, "end_char": 7, "line": 1, "col": 1 },
      "original": "إستخدام",
      "suggestion": "استخدام",
      "rule_id": "OH.HAMZA.WASL.MASDAR_6",
      "areta_tag": "OH",
      "arabigee_path": "Orthography > Hamza > Initial > Wasl (Hexaliteral Masdar)",
      "severity": "error",
      "origin": "deterministic_rule",
      "confidence": 0.99,
      "rule_title_ar": "همزة الوصل في مصدر الفعل السداسي",
      "rule_explanation_ar": "كلمة (استخدام) مصدر للفعل السداسي (استخدم)، وهمزة ماضي السداسي وأمره ومصدره همزة وصل تُكتب ألفًا بلا همزة. للاختبار: أضف الواو قبلها (واستخدام) فتسقط الهمزة في الدرج.",
      "source_citation": "مجمع اللغة العربية بدمشق، قواعد الإملاء (2010)؛ CAMeL Morph MSA v1.0 (CC BY 4.0)"
    },
    {
      "span": { "start_char": 25, "end_char": 34, "line": 1, "col": 26 },
      "original": "و الحاسوب",
      "suggestion": "والحاسوب",
      "rule_id": "SP.WAW.DETACHED",
      "areta_tag": "SP",
      "arabigee_path": "Orthography > Word Boundary > Split Conjunction Waw",
      "severity": "error",
      "origin": "deterministic_rule",
      "confidence": 0.99,
      "rule_title_ar": "وصل واو العطف بما بعدها",
      "rule_explanation_ar": "تُكتب واو العطف متصلةً بالكلمة التي تليها مباشرةً دون مسافة فاصلة (والحاسوب، لا: و الحاسوب).",
      "source_citation": "قرارات مجمع اللغة العربية بالقاهرة في ضوابط الكتابة والترقيم؛ W3C ALREQ"
    }
  ]
}
```

### Companion AI Agent Skill (`lisan-mcp/SKILL.md`)

To conform strictly to the open **Agent Skills specification (`https://agentskills.io/specification`, `https://github.com/agentskills/agentskills`)**, the skill directory and frontmatter `name` must use lowercase letters and hyphens (`lisan-mcp`, never underscores `Lisan_MCP`) so `skills-ref validate` succeeds across Claude Code, Codex, Cursor, and other compliant hosts. Progressive disclosure keeps `SKILL.md` concise (well under the 500-line / 5,000-token guideline), offloading detailed ARETA/ArabiGEE tables and protected-span rules to one-level-deep files under `references/` (`references/areta-arabigee-map.md`, `references/protected-spans.md`).

---
name: lisan-mcp
description: Deterministic Arabic spelling, orthography (إملاء), punctuation (ترقيم), common errors (أخطاء شائعة), grammar (نحو), morphology (صرف), and lexicon verification via the local Lisan_MCP server. Use whenever proofreading, editing, vocalizing, explaining an Arabic rule, or verifying an Arabic root, pattern (وزن), or dictionary meaning.
license: Apache-2.0
compatibility: Requires local lisan-mcp stdio MCP server and compiled SQLite database (offline, Windows/macOS/Linux).
metadata:
  author: lisan-mcp
  version: "1.0.0"
allowed-tools: check_spelling check_style lookup_lexicon analyze_word explain_rule suggest_fixes
---

# Lisan_MCP — Deterministic Arabic Verification Protocol

## Non-Negotiable Grounding Mandate
1. **Never guess Arabic rules or dictionary facts from memory.** Before claiming a word is misspelled, asserting a root or pattern (وزن), or quoting a dictionary meaning, you MUST call the relevant `lisan-mcp` tool.
2. **Always include the Arabic explanation and citation.** Every reported fix must display `rule_title_ar`, `rule_explanation_ar`, and `source_citation` from tool output rather than a bare replacement.
3. **Respect severity and origin boundaries.** Auto-apply fixes only when `severity == "error"` and `origin == "deterministic_rule"`. Present `severity == "style_advisory"` and `origin == "neural_onnx"` findings as optional choices.
4. **Never alter protected spans.** Never modify Quranic verses (`﴿...﴾`), Hadith, classical poetry, direct quotations (`«...»`), code blocks, URLs, or technical identifiers listed in `protected_spans_skipped`.

## Standard Verification Workflow
1. Call `check_spelling` and `check_style` on the Arabic input (passing `orthography_school` if the user prefers Cairo or Levant/Gulf Hamza conventions).
2. For any out-of-vocabulary token or morphological query, call `analyze_word` and `lookup_lexicon`.
3. If `lookup_lexicon` finds no match across installed local packs, report that explicitly instead of inventing a definition.
4. When the user asks why a form is right or wrong, call `explain_rule` to retrieve the authoritative plain-Arabic explanation and contrasting examples.
5. Present a concise summary table (**النص الأصلي | التصويب المقترح | القاعدة والشرح | المصدر**), followed by the revised text only when the user requested an edited version.

## Edge-Case Guardrails
- **Partially or fully vocalized text:** Preserve existing tashkeel on all untouched words; never strip diacritics silently.
- **Mixed Arabic/English technical prose:** Leave inline code, identifiers, URLs, and Latin punctuation inside English spans untouched; apply Arabic punctuation (`،` `؛` `؟`) strictly inside Arabic clauses.
- **Regional variants:** Respect valid Cairo (`شئون، مسئول`) and Levant/Gulf (`شؤون، مسؤول`) choices unless inconsistent within the same document.

### Deterministic Edge-Case Handling in the Rust Pre-Lexer

Before any verification rule executes, a **Protected Span Guard** segments UTF-8 input into exact Unicode scalar (`char`) spans. First, **vocalized and unvocalized text** share a dual token representation `(raw_text, plain_text, search_text, has_tashkeel)`: medial/final Hamza and `ال الشمسية/القمرية` checks inspect `raw_text` when diacritics are present and fall back to lexicon lookup when absent, while replacements preserve surrounding user harakat. Second, **mixed Arabic/English technical prose** masks Markdown fenced code blocks, inline backticks, URLs, file paths, and pure Latin runs as `SKIP_TECH`, ensuring ASCII punctuation checks inspect adjacent script classes and never touch English clauses or JSON fragments. Third, **Quranic verses, Hadith, poetry, and direct quotations**—identified via ornate Quranic brackets `﴿...﴾`, canonical attribution formulas (`قال تعالى:`, `قوله تعالى:`), two-hemistich poetic layouts, and guillemets/quotes (`«...»`, `"..."`)—are logged in `protected_spans_skipped` and bypassed by default (`check_quotes: false`) so Uthmani Quranic orthography (`الصلوة`, `رحمت`) and poetic licenses (`ضرورة شعرية`) are never auto-altered.

---

## 6. Evaluation Benchmarks and Precision-First Testing Strategy

### Standard Open Arabic Spelling, GEC, Grammar, and Morphology Benchmarks

| Benchmark & Primary URL | Task & Scope | Size | Exact License | Availability & Role in Lisan_MCP |
| :--- | :--- | :--- | :--- | :--- |
| **Nahw Benchmark (EACL 2026, QCRI)**<br>`https://github.com/qcri/nahw-arabic-grammar-benchmark`<br>`https://aclanthology.org/2026.eacl-long.296/` | MSA Grammar Understanding (`Nahw-MCQ`), Error Detection, Correction, & Explanation (`Nahw-Passage`) across 80 grammar/morphology topics. | **5,000 MCQs** + **4,771 words / 511 gold errors** in `Nahw-Passage` | **Apache-2.0** (`http://www.apache.org/licenses/LICENSE-2.0`) | **CI-safe primary benchmark** for high-precision grammar checks and plain-Arabic explanation quality. |
| **ARETA (CoNLL 2021, CAMeL Lab)**<br>`https://github.com/CAMeL-Lab/arabic_error_type_annotation`<br>`https://aclanthology.org/2021.conll-1.47/` | Automatic `.m2` error-type classification across 26 error tags (85.8% micro-F1 on ALC blind test). | Evaluation toolkit (runs over QALB/ZAEBUC `.m2` alignments) | **MIT** (`https://opensource.org/licenses/MIT`) | **Core evaluation harness** to measure Precision, Recall, and F0.5 strictly per tag (`OH`, `OT`, `OA`, `OW`, `PC`, `SP`). |
| **CAMeL Morph Frozen Releases & Open Morphology Sets**<br>`https://github.com/CAMeL-Lab/camel_morph`<br>`http://oujda-nlp-team.net/en/corpora/nemlar-corpus-en/`<br>`https://barec.camel-lab.com/` | Morphological analysis, lemmatization, and POS evaluation tables (LREC-COLING 2024 / EACL 2024 / SIGMORPHON 2022 releases); Nemlar (~500K words), BAREC (98,676 tokens), WikiNews (18,300 tokens). | 100K+ lemmas (`CAMeL Morph`); 500K words (`Nemlar`, 50K test split) | **CAMeL Morph Data: CC BY 4.0** / **Code: MIT**; **Nemlar & BAREC exact SPDX licenses unverified** (described as open/publicly available) | **Phase 2 morphology regression** (`CAMeL Morph` frozen CSVs are CI-safe; Nemlar/BAREC used locally after verifying terms). |
| **QALB-2014 & QALB-2015**<br>`https://nyuad.nyu.edu/en/research/faculty-labs-and-projects/computational-approaches-to-modeling-language-lab/resources.html` | Manually corrected Al Jazeera L1 comments (2014/2015) + L2 learner essays (2015); gold `.m2` edits. | **QALB-14**: 21,396 sent (~1.2M words: ~19.4K train, 1K dev, ~51K-word L1 test);<br>**QALB-15**: 1,533 sent (L1 + L2) | **No explicit OSI license stated on NYUAD portal** (research distribution) | **Local evaluation only** (do not commit to GitHub); standard benchmark for L1/L2 orthography & punctuation recall. |
| **ZAEBUC / ZAEBUC\***<br>`https://aclanthology.org/2022.lrec-1.9/`<br>`https://nyuad.nyu.edu/en/research/faculty-labs-and-projects/computational-approaches-to-modeling-language-lab/resources.html` | Bilingual university essays (`ZAEBUC-W1/W2`) + spoken (`ZAEBUC-S`) with manual GEC, CEFR, and morphology. | **W1**: 214 AR essays (34,235 tokens); **W2**: 104 AR essays (21,358 tokens) | **CC BY-NC 4.0** (per UAEU & Lancaster metadata; NYUAD portal states "publicly available") | **Local evaluation only** (non-commercial); tests contemporary academic MSA with cleaner prose than Al Jazeera comments. |
| **ArabiGEE (Jun/Nov 2026)**<br>`https://arxiv.org/abs/2606.10765` | Hierarchical Arabic Grammatical Error Explanation annotations over GEC dev splits. | Annotated dev subsets of QALB & ZAEBUC | **Dataset license unverified** on arXiv preprint | Design blueprint and rubric for auditing `rule_explanation_ar` completeness. |
| **Tibyan Corpus (PeerJ CS 2025)**<br>`https://pmc.ncbi.nlm.nih.gov/articles/PMC12190623/`<br>`https://arxiv.org/abs/2411.04588` | Balanced synthetic + expert-validated Arabic GEC seeded from common-error books & `A7'ta`. | **6,192 sentence pairs (~600K tokens)**, 49% error rate across 7 ARETA classes | **CC BY-NC 4.0** | Local secondary test set for common writing mistakes (non-commercial; do not redistribute). |
| **UD_Arabic-PUD & UD_Arabic-PADT**<br>`https://github.com/UniversalDependencies/UD_Arabic-PUD`<br>`https://github.com/UniversalDependencies/UD_Arabic-PADT` | Universal Dependencies news/wiki treebanks with lemmas, POS, and (in PADT) ElixirFM roots & vocalized forms. | **PUD**: 1,000 sent;<br>**PADT**: 7,664 sent (282,384 tokens) | **PUD: CC BY-SA 3.0**;<br>**PADT: CC BY-NC-SA 3.0** (`https://github.com/UniversalDependencies/UD_Arabic-PADT/blob/master/LICENSE.txt`) | **Phase 2 morphology & lemmatization** regression benchmarks (PUD is open for CI). |
| **Root Extraction Validation Data**<br>`https://github.com/arabic-digital-humanities/root-extraction-validation-data` | Gold root extraction test set drawn from classical Arabic OpenITI text fragments. | Classical text fragments + gold roots | **CC BY 4.0** (`https://creativecommons.org/licenses/by/4.0`) | **CI-safe** benchmark for Phase 2 root extraction accuracy and classical-prose false-positive testing. |

### Precision-First Test Harness (Precision Over Recall)

For a native Arabic speaker who catches glaring typos intuitively, **false positives destroy trust far faster than conservative misses**. Standard GEC benchmarks already weight precision twice as heavily as recall via **F0.5**, and `Lisan_MCP` should enforce an even stricter **Four-Tier CI Test Harness**:

1. **Tier 1 — Golden Rule Regression Suite (CI Blocking)**: Maintain at least 15 positive and 15 negative minimal pairs per `rule_id` across Hamza, `ة/ه`, `ى/ا/ي`, `ألف التفريق`, `ض/ظ`, `ال الشمسية/القمرية`, punctuation, `و`-spacing, and deterministic syntax. **Release Gate**: ≥99.0% precision, exact UTF-8 character-span accuracy (including harakat and Windows `CRLF` line endings), and non-empty `rule_explanation_ar` + `source_citation` on every hit.
2. **Tier 2 — Adversarial Zero-Noise Suite (CI Blocking)**: Run against clean MSA journalism, classical Arabic excerpts (`root-extraction-validation-data`), Uthmani Quranic verses, classical metered poetry, Arab and foreign proper nouns (`يحيى`, `عمرو`, `سانت بطرسبرغ`), valid regional variants (`شؤون`/`شئون`), and mixed Arabic-English Markdown/code documents. **Release Gate**: False Positive Rate (FPR) < 0.5% on clean MSA/classical prose and **0.0% false flags** inside protected spans (Quran, code, URLs, quotations).
3. **Tier 3 — ARETA-Sliced Benchmark Evaluation (Local Nightly / Release Gate)**: Evaluate `Lisan_MCP` against `QALB-2014` Dev, `ZAEBUC` Dev, and `Nahw-Passage`, scoring `.m2` outputs through `ARETA` (`annotate_eval_ar.py`). Track **per-tag Precision, Recall, and F0.5** specifically on deterministic target tags (`OH`, `OT`, `OA`, `OW`, `PC`, `SP`). **Release Gate**: ≥95.0% precision on `severity == "error"` across target tags. *(Overall raw recall on un-sliced QALB will deliberately remain moderate—roughly 35%–55%—because over 40% of QALB edits involve contextual missing interior punctuation `PM`, dialectal rewrites, or semantic word swaps `SW` that a deterministic verifier properly refuses to guess.)*
4. **Tier 4 — Protocol, Normalization, and Skill Conformance (CI Blocking)**: Assert byte-identical Tier-1 and Tier-2 normalization between the Python ETL builder and Rust runtime; validate `lisan-mcp.exe` using `npx @modelcontextprotocol/inspector --cli` across both `2025-11-25` and `2026-07-28` handshakes; and lint `lisan-mcp/SKILL.md` using `skills-ref validate`.

---

## 7. Phased Roadmap (Phase 1 → Phase 2 → Phase 3)

| Dimension | Phase 1 (MVP): Deterministic Orthography, Style, Core Lexicon & MCP | Phase 2: Deterministic Morphology, High-Precision Grammar & Ranked Suggestions | Phase 3: Multi-Dictionary Classical Citations & Opt-In Local ONNX Scorer |
| :--- | :--- | :--- | :--- |
| **Core Deliverables** | Deterministic orthography (`OH`, `OT`, `OA`, `OW`, closed-set `OR`, `ال الشمسية/القمرية`), punctuation (`PC`), `و`-spacing (`SP`), Unicode hygiene, Protected Span Guard, core SQLite + FTS5 lexicon lookup, Rust `rmcp` server (6 tools), `lisan-mcp/SKILL.md` | Compiled morphological analyzer (roots, patterns `أوزان`, proclitics/enclitics, lemmas), high-precision deterministic grammar (`العدد والمعدود`, `حذف نون الإضافة`, visible-case `إنّ/كان/جر`, `سوف لن`, `الغير`, `كلما`), `symspell_rs` + Arabic confusion-weighted suggestions | User-run `lisan-fetch` attachable classical packs (*Lisan al-Arab*, *Al-Qamus*, *Mukhtar*, *Lane*, `arwiktionary`) via `ATTACH DATABASE`; strictly opt-in CPU ONNX diacritizer (`tashkeel-nano` / `CATT EO`) & quantized `text-editing` GEC assistant |
| **Exact Recommended Data Sources & Licenses** | • `CAMeL Morph MSA v1.0` lemma/root extract (`CC BY 4.0`, `https://github.com/CAMeL-Lab/camel_morph`) <br>• `Arabic WordNet 4.0` (`CC BY 4.0`, `https://github.com/Salah-Sal/arabic-wordnet-v4`) <br>• `AyaSpell` (`MPL-1.1-or-later`, `https://huggingface.co/cstr/ayaspell-ar-hunspell`) <br>• Authored `Lisan_MCP` rule pack (`CC BY 4.0`, ~250–350 rules) | • Full compiled `CAMeL Morph MSA` 6-table spec (`CC BY 4.0`) <br>• Arabic Wikipedia unigram frequency counts (`CC BY-SA 4.0` derived count table, separate pack) <br>• CI benchmarks: `Nahw` (`Apache-2.0`), `UD_Arabic-PUD` (`CC BY-SA 3.0`), `root-extraction-validation-data` (`CC BY 4.0`) | • *User-fetched (never bundled)*: `OpenITI` classical lexicons (`CC BY-NC-SA 4.0`), `arwiktionary` (`CC BY-SA 4.0`), `Lane` Perseus XML (`CC BY-SA 3.0`), `Arramooz` (`GPL`) <br>• *Opt-in ONNX*: `tashkeel-nano-1p1m-commercial` (4.6 MiB, `Apache-2.0`) or `CATT EO` (`Apache-2.0`); quantized `CAMeL-Lab/text-editing` (`MIT` code; verify weight terms) |
| **Expected Offline Footprint (Estimates)** | `lisan-mcp.exe`: **~12–18 MB** (informed by bundled `rusqlite` Rust builds)<br>`lisan_core.db`: **~25–45 MB** (extrapolated from 20.72 MB @ 50K rows)<br>**Total estimate: < 65 MB** | `lisan_core.db` + `lisan_morph.db` + SymSpell delete index:<br>**Total estimate: ~75–130 MB** *(exact `camel_morph_msa_v1.0.db` size unverified upstream; measure during ETL)* | Classical packs: **~180–350 MB** (modular per-dictionary `.db` files; *Kitab al-'Ayn* is 4.1 MB)<br>Opt-in ONNX: **4.6 MiB** verified (`tashkeel-nano`); `CATT EO` (~18.9M params) ≈ ~75 MB fp32 / ~20 MB INT8 (calculated from param count; measure on export); BERT `text-editing` ONNX size unverified upstream |
| **Query Latency & RAM Targets** | Cold start: **< 30 ms**<br>Lexicon lookup: **< 1 ms** (0.03–0.07 ms DB + 0.38 ms `rmcp`)<br>500-word check: **< 15 ms (p95)**<br>RAM: **< 30 MB** | `analyze_word`: **< 1 ms/word**<br>`suggest_fixes`: **< 3 ms/word**<br>500-word full check: **< 50 ms (p95)**<br>RAM: **< 80 MB** (capped SQLite page cache) | Multi-dict FTS5: **< 5 ms**<br>CPU ONNX `tashkeel-nano`: **< 50 ms/sent** (target)<br>CPU ONNX `CATT EO` / INT8 BERT: **80–250 ms/sent** (target; isolated Tokio blocking pool)<br>RAM (ONNX enabled): **< 350 MB** |
| **Windows 10/11 (x64) Risks & Mitigations** | • MSVC C++ Build Tools needed to *compile* bundled SQLite/Hunspell → publish prebuilt GitHub Release `.zip` binaries.<br>• `CRLF` offsets & legacy codepages → enforce binary UTF-8 stdio & scalar `char` spans.<br>• Unsigned `.exe` SmartScreen prompt → publish SHA-256 checksums / optional signing. | • Non-ASCII Arabic characters in `%LOCALAPPDATA%` paths → handle paths strictly via Rust `PathBuf` / Win32 UTF-16 APIs rather than raw ANSI C strings.<br>• Memory creep on 8 GB laptops → enforce `PRAGMA cache_size = -16000`. | • `onnxruntime.dll` discovery + **Microsoft Visual C++ v14 x64 Redistributable** requirement → bundle DLL beside `.exe` in the opt-in ML zip.<br>• **`SIGILL` crashes on older non-AVX2 CPUs** → offer an SSE4.2 fallback ORT sidecar & keep ML strictly opt-in (`--enable-onnx`). |
| **Definition of Done** | • Prebuilt Windows x64 `.exe` + `lisan_core.db` runs 100% offline with zero external runtimes.<br>• Passes MCP Inspector (`2025-11-25` & `2026-07-28`) and `skills-ref validate`.<br>• Tier-1 precision **≥99%**, clean-MSA FPR **< 0.5%**, **0%** edits in protected spans.<br>• Every hit returns `rule_explanation_ar` & verified `source_citation`. | • `analyze_word` hits **≥97%** lemma/root recall on `UD_Arabic-PUD` & `root-extraction-validation-data`.<br>• Deterministic grammar checks reach **≥95% precision** on `Nahw-Passage` and golden tests.<br>• `suggest_fixes` achieves Top-3 accuracy **≥90%** on QALB-2014 single-word `OH`/`OT`/`OA`/`OW` errors. | • `lisan-fetch` builds attachable classical `.db` packs with volume/root citations & per-pack SPDX license notices.<br>• Opt-in ONNX diacritizer runs offline on Windows CPU with **0% base-letter hallucination**.<br>• Neural outputs strictly tagged `origin: "neural_onnx"`, never mixed with deterministic rules. |

---

## Executive Recommendation for Lisan_MCP Phase 1

Select **Option C (Hybrid Architecture)** for **Lisan_MCP Phase 1**:

1. **Runtime Binary (Rust)**: Build a single static Windows 10/11 (x64) executable (`lisan-mcp.exe`) using the official **`rmcp`** Rust SDK (`https://github.com/modelcontextprotocol/rust-sdk`, `Apache-2.0`, `stdio` transport, `macros`, `outputSchema`, `chrono` disabled), **`rusqlite` (`bundled` SQLite + FTS5)**, **`arabic-normalize`** (`MIT`, `https://github.com/AbdeldjalilChougui/arabic-normalize`), and statically linked **`hunspell-sys` (`bundled`)** (`https://crates.io/crates/hunspell-sys`). This delivers <30 ms startup, <30 MB RAM, <1 ms lexicon lookup, and zero Python, PyTorch, JVM, or Docker friction for Windows users.
2. **Offline Build Pipeline (Python)**: Maintain a developer-only **Python 3.12 (`uv`)** ETL script to ingest upstream lexicons, apply the dual-tier `plain` + `search` Arabic normalization required to bypass SQLite FTS5 `unicode61`'s confirmed Arabic diacritic limitation, and compile immutable, checksummed SQLite release artifacts.
3. **Permissive, License-Clean Phase 1 Core Data**: Bundle **only** three legally clean upstream datasets into `lisan_core.db` — **CAMeL Morph MSA v1.0** (`CC BY 4.0`, `https://github.com/CAMeL-Lab/camel_morph`), **Arabic WordNet 4.0** (`CC BY 4.0`, `https://github.com/Salah-Sal/arabic-wordnet-v4`), and **AyaSpell** (`MPL-1.1-or-later`, `https://huggingface.co/cstr/ayaspell-ar-hunspell`) — alongside an originally authored **`CC BY 4.0` Arabic orthography, punctuation, and common-error rule pack** mapped to **ARETA** (`MIT`, `https://github.com/CAMeL-Lab/arabic_error_type_annotation`) and **ArabiGEE** (`https://arxiv.org/abs/2606.10765`) with Cairo/Damascus Academy citations. Strictly exclude *Al-Mu'jam al-Wasit*, *Al-Mu'jam al-Ghani*, *Al-Maktaba Al-Shamela*, *OpenITI* (`CC BY-NC-SA 4.0`), *Farasa* (non-commercial), *Almaany*, *Hans Wehr*, and unverified *Wise Dictionary* dumps from repository bundling; deliver classical lexicons exclusively via a user-run `lisan-fetch` CLI in Phase 3.
4. **Minimal Tool Contract & Precision Gate**: Expose the **6 read-only MCP tools** paired with the `agentskills.io`-compliant **`lisan-mcp/SKILL.md`**, enforce the **Protected Span Guard** (never altering Quranic verses, poetry, quotes, or technical code), and gate Phase 1 launch on **≥99% golden precision**, **<0.5% clean-MSA false-positive rate**, and **≥95% precision** on ARETA-sliced `OH`/`OT`/`OA`/`OW`/`PC`/`SP` benchmarks.