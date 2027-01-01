---
name: lisan-mcp
description: Deterministic, offline Arabic spelling, orthography (إملاء), punctuation (ترقيم), common-error, novel-consistency, and lexicon verification via the local Lisan_MCP server. Use whenever proofreading Arabic text or novels, checking Arabic rules, or looking up Arabic roots/definitions — always call deterministic tools before editing text or stating linguistic facts.
license: Apache-2.0
compatibility: Requires local lisan-mcp stdio MCP server and SQLite database (offline, Windows 10/11, macOS, Linux).
allowed-tools: check_spelling check_style lookup_lexicon analyze_word explain_rule suggest_fixes
---

# Lisan_MCP Verification Protocol

## Non-Negotiable Grounding Rules
1. **Verify first; never edit Arabic from intuition alone.** Call `check_spelling` and `check_style` on the exact text before proposing or applying edits.
2. **Never fabricate roots, patterns (أوزان), or dictionary definitions.** Call `analyze_word` and `lookup_lexicon` and report only returned records with `source_citation`. If no pack is loaded or a word is missing, state that honestly.
3. **Never modify protected spans.** Items listed in `text_stats.protected_spans` (Quranic verses `﴿...﴾`, poetry lines, direct quotes `«...»` / `"..."`, code blocks, inline code, URLs, emails) are strictly read-only.
4. **Respect the author's voice (especially in novels).** Never rewrite colloquial dialogue or words listed in the author's `glossary`. Present `L3` (`style_advisory`) findings as optional choices, never silent edits.

## Standard Workflow
1. Run `check_spelling` and `check_style` with `protect_quran_and_poetry: true` and `protect_quotes: true` (pass `glossary` for novel character names and fictional terms).
2. For each finding, report in plain Arabic: **Original → Suggestion**, **Rule Title & Explanation** (`rule_title_ar`, `rule_explanation_ar`), **Level** (`L1`/`L3`), and **Source** (`source_citation`).
3. Call `explain_rule` on a `rule_id` whenever the user asks *why* a rule applies or what its exceptions are.
4. Use `suggest_fixes` only for flagged or out-of-vocabulary tokens, and `lookup_lexicon` / `analyze_word` for lexical facts.
5. Auto-apply edits only for `level == "L1"` and `severity == "error"` items, and only when the user requested an edited version.

## References
- [references/ERROR_TAXONOMY.md](references/ERROR_TAXONOMY.md)
- [references/PROTECTED_SPANS.md](references/PROTECTED_SPANS.md)
