-- Lisan_MCP Canonical SQLite + FTS5 Schema (Layer 0 / Layer 1)
-- Apache-2.0. NOTE: SQLite FTS5's built-in `remove_diacritics 2` does NOT strip
-- Arabic tashkeel or fold alef/hamza/ta-marbuta/alef-maqsura. All searchable
-- columns (`*_plain`, `*_search`) are deterministically pre-normalized by the
-- shared Python/Rust normalizer prior to indexing.

PRAGMA foreign_keys = ON;
PRAGMA page_size = 4096;

-- 1. Provenance & License Registry (every rule, lemma, and definition links here)
CREATE TABLE IF NOT EXISTS sources (
    source_id           TEXT PRIMARY KEY,          -- e.g. 'lisan_rules_v1', 'camel_morph_msa_v1'
    title_ar            TEXT NOT NULL,
    title_en            TEXT NOT NULL,
    author_or_org       TEXT NOT NULL,
    version_or_ed       TEXT NOT NULL,
    upstream_url        TEXT NOT NULL,
    license_spdx        TEXT NOT NULL,             -- e.g. 'Apache-2.0', 'CC-BY-4.0', 'MPL-1.1'
    redistribution_tier TEXT NOT NULL CHECK (redistribution_tier IN (
        'core_permissive', 'sharealike_pack', 'copyleft_pack', 'user_nc'
    )),
    trust_tier          TEXT NOT NULL CHECK (trust_tier IN (
        'authored_rules', 'primary_academic', 'community_wiki', 'translated_lexicon', 'ocr_digitized'
    )),
    sha256              TEXT NOT NULL,
    imported_at         TEXT NOT NULL              -- ISO-8601 UTC
);

-- 2. Arabic Roots (3-, 4-, and 5-radical roots)
CREATE TABLE IF NOT EXISTS roots (
    root_id         INTEGER PRIMARY KEY,
    root_spaced     TEXT NOT NULL UNIQUE,          -- e.g. 'ك ت ب'
    root_compact    TEXT NOT NULL,                 -- e.g. 'كتب'
    radical_count   INTEGER NOT NULL CHECK (radical_count IN (3, 4, 5)),
    core_gloss_ar   TEXT,
    source_id       TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_roots_compact ON roots(root_compact);

-- 3. Canonical Lexicon Entries (Lemmas, POS, Root, Pattern, Definitions, Citations)
CREATE TABLE IF NOT EXISTS lexicon_entries (
    entry_id         INTEGER PRIMARY KEY,
    lemma_vocalized  TEXT NOT NULL,                -- Display form: 'مَدْرَسَة'
    lemma_plain      TEXT NOT NULL,                -- Tier-1 strict: 'مدرسة'
    lemma_search     TEXT NOT NULL,                -- Tier-2 folded: 'مدرسه'
    root_id          INTEGER REFERENCES roots(root_id),
    root_spaced      TEXT,
    pattern_wazn     TEXT,
    pos              TEXT NOT NULL,                -- 'noun' | 'verb' | 'adj' | 'func' | 'prop_noun'
    gender           TEXT,                         -- 'm' | 'f' | 'mf' | NULL
    number_cat       TEXT,                         -- 'sg' | 'du' | 'pl' | 'broken_pl' | NULL
    gloss_ar         TEXT,
    gloss_ar_search  TEXT,
    gloss_en         TEXT,
    examples_json    TEXT,
    citation_loc     TEXT,
    source_id        TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_lex_plain   ON lexicon_entries(lemma_plain);
CREATE INDEX IF NOT EXISTS idx_lex_search  ON lexicon_entries(lemma_search);
CREATE INDEX IF NOT EXISTS idx_lex_root    ON lexicon_entries(root_spaced);
CREATE INDEX IF NOT EXISTS idx_lex_pattern ON lexicon_entries(pattern_wazn);

-- External-content FTS5 indexed strictly on pre-normalized Arabic columns
CREATE VIRTUAL TABLE IF NOT EXISTS lexicon_fts USING fts5(
    lemma_search,
    root_spaced,
    gloss_ar_search,
    content='lexicon_entries',
    content_rowid='entry_id',
    tokenize='unicode61 remove_diacritics 0'
);

-- 4. Surface Forms (Layer 1/3 spelling validation & morphological lookup)
CREATE TABLE IF NOT EXISTS surface_forms (
    surface_id      INTEGER PRIMARY KEY,
    form_vocalized  TEXT,
    form_plain      TEXT NOT NULL,
    form_search     TEXT NOT NULL,
    entry_id        INTEGER REFERENCES lexicon_entries(entry_id),
    proclitic       TEXT,
    stem_plain      TEXT,
    enclitic        TEXT,
    morph_tags_json TEXT,
    freq_rank       INTEGER,
    source_id       TEXT NOT NULL REFERENCES sources(source_id)
);
CREATE INDEX IF NOT EXISTS idx_surface_plain  ON surface_forms(form_plain);
CREATE INDEX IF NOT EXISTS idx_surface_search ON surface_forms(form_search);

-- 5. Deterministic Rules (Orthography, Punctuation, Typography, Common Errors, Grammar)
CREATE TABLE IF NOT EXISTS rules (
    rule_id             TEXT PRIMARY KEY,
    category            TEXT NOT NULL,             -- 'orthography' | 'punctuation' | 'common_error' | 'consistency' | 'grammar'
    areta_tag           TEXT NOT NULL,
    arabigee_path       TEXT NOT NULL,
    level               TEXT NOT NULL CHECK (level IN ('L1', 'L2', 'L3', 'L4')),
    severity            TEXT NOT NULL CHECK (severity IN ('error', 'warning', 'style_advisory')),
    orthography_school  TEXT NOT NULL DEFAULT 'general',
    rule_title_ar       TEXT NOT NULL,
    rule_explanation_ar TEXT NOT NULL,
    pattern_type        TEXT NOT NULL CHECK (pattern_type IN ('exact_map', 'regex', 'builtin')),
    pattern_payload     TEXT NOT NULL,
    examples_json       TEXT NOT NULL,
    source_id           TEXT NOT NULL REFERENCES sources(source_id),
    source_ref_note     TEXT NOT NULL
);

-- 6. Mechanical QA Quarantine Table (rejected/suspect upstream entries; NEVER silently dropped)
CREATE TABLE IF NOT EXISTS quarantine (
    quarantine_id   INTEGER PRIMARY KEY,
    source_id       TEXT NOT NULL,
    raw_record_json TEXT NOT NULL,
    reason_code     TEXT NOT NULL,                 -- e.g. 'INVALID_UNICODE', 'CONFLICTING_HARAKAT', 'BAD_ROOT_LEN', 'EMPTY_KEY'
    detail          TEXT NOT NULL,
    detected_at     TEXT NOT NULL
);

-- 7. Cross-Source Conflict Table (disagreements surfaced for human review)
CREATE TABLE IF NOT EXISTS conflicts (
    conflict_id     INTEGER PRIMARY KEY,
    lemma_plain     TEXT NOT NULL,
    field_name      TEXT NOT NULL,                 -- e.g. 'root_spaced', 'pos', 'pattern_wazn'
    source_a_id     TEXT NOT NULL,
    value_a         TEXT NOT NULL,
    source_b_id     TEXT NOT NULL,
    value_b         TEXT NOT NULL,
    resolution      TEXT NOT NULL DEFAULT 'unresolved',
    detected_at     TEXT NOT NULL
);

-- 8. Unbracketed Quranic N-gram Hashes (built from MAQAM CC-BY-4.0)
-- Used as a Layer 2 zero-edit shield for Quranic quotes written without ﴿...﴾ brackets.
CREATE TABLE IF NOT EXISTS quran_ngrams (
    hash64      INTEGER PRIMARY KEY,
    ngram_len   INTEGER NOT NULL,                  -- 4 (strict plain) or 5 (search-folded)
    script_kind TEXT NOT NULL                      -- 'uthmani' | 'imlaay' | 'both'
);

-- 9. Build Metadata & Schema Version
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
