"""Mechanical QA Gate for upstream lexicon entries and rule definitions.

NOTE (anti-circular validation principle):
This module enforces ONLY objective, mechanical/structural checks (checksums,
license allowlist, invalid Unicode, conflicting harakat, bad root length, empty
keys, cross-source disagreements). It does NOT pretend to judge Arabic linguistic
correctness — linguistic truth comes from external human-annotated benchmarks
(Nahw-Passage, QALB, ZAEBUC, MAQAM, UD_Arabic-PUD) and human reviewers.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pipeline.normalize import is_arabic_letter, is_haraka, normalize_plain, normalize_search

ALLOWED_CORE_LICENSES = frozenset(
    {
        "Apache-2.0",
        "MIT",
        "CC-BY-4.0",
        "MPL-1.1",
        "MPL-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
    }
)

VOWEL_MARKS = frozenset({"\u064b", "\u064c", "\u064d", "\u064e", "\u064f", "\u0650", "\u0652"})


@dataclass
class QaIssue:
    source_id: str
    reason_code: str
    detail: str
    raw_record: dict[str, Any]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check_license_for_core(license_spdx: str) -> tuple[bool, str]:
    if license_spdx in ALLOWED_CORE_LICENSES:
        return True, "ok"
    return (
        False,
        f"License '{license_spdx}' is not permitted in the permissive core pack "
        f"(allowed: {sorted(ALLOWED_CORE_LICENSES)}).",
    )


def has_conflicting_harakat(text: str) -> bool:
    """Detect two distinct primary vowels (e.g., fatha + kasra) stacked on the same base letter."""
    vowels_on_char: set[str] = set()
    for ch in text:
        if is_haraka(ch):
            if ch in VOWEL_MARKS:
                vowels_on_char.add(ch)
                if len(vowels_on_char) > 1:
                    return True
        else:
            vowels_on_char.clear()
    return False


def validate_lexicon_record(source_id: str, record: dict[str, Any]) -> tuple[bool, QaIssue | None]:
    """Run mechanical QA checks on a single lexicon entry record."""
    raw_lemma = str(record.get("lemma_vocalized") or "").strip()
    if not raw_lemma:
        return False, QaIssue(source_id, "EMPTY_KEY", "lemma_vocalized is empty", record)

    if "\ufffd" in raw_lemma or "\ufffd" in str(record.get("gloss_ar") or ""):
        return False, QaIssue(source_id, "INVALID_UNICODE", "Replacement char U+FFFD found", record)

    if has_conflicting_harakat(raw_lemma):
        return False, QaIssue(
            source_id,
            "CONFLICTING_HARAKAT",
            f"Multiple conflicting vowels on one letter in '{raw_lemma}'",
            record,
        )

    plain = normalize_plain(raw_lemma)
    if not any(is_arabic_letter(c) for c in plain):
        return False, QaIssue(
            source_id,
            "NO_ARABIC_LETTERS",
            f"No Arabic base letters found in '{raw_lemma}'",
            record,
        )

    root_spaced = str(record.get("root_spaced") or "").strip()
    if root_spaced:
        radicals = [r for r in root_spaced.split() if r]
        if not (3 <= len(radicals) <= 5) or not all(
            len(r) == 1 and is_arabic_letter(r) for r in radicals
        ):
            return False, QaIssue(
                source_id,
                "BAD_ROOT_LEN",
                f"Root '{root_spaced}' must have 3-5 single Arabic radicals",
                record,
            )

    pos = str(record.get("pos") or "").strip()
    if pos not in {"noun", "verb", "adj", "func", "prop_noun", "adv"}:
        return False, QaIssue(source_id, "INVALID_POS", f"Unsupported POS '{pos}'", record)

    # Ensure search key is non-empty after normalization.
    if not normalize_search(raw_lemma):
        return False, QaIssue(source_id, "EMPTY_SEARCH_KEY", "Normalized search key empty", record)

    return True, None


def validate_rule_record(rule: dict[str, Any]) -> list[str]:
    """Validate mechanical integrity of a rule definition from rules/*.toml."""
    errors: list[str] = []
    required = [
        "rule_id",
        "category",
        "areta_tag",
        "arabigee_path",
        "level",
        "severity",
        "rule_title_ar",
        "rule_explanation_ar",
        "pattern_type",
        "source_id",
        "source_ref_note",
    ]
    for field in required:
        if not str(rule.get(field) or "").strip():
            errors.append(f"Missing required field '{field}'")

    if rule.get("level") not in {"L1", "L2", "L3", "L4"}:
        errors.append(f"Invalid level: {rule.get('level')}")
    if rule.get("severity") not in {"error", "warning", "style_advisory"}:
        errors.append(f"Invalid severity: {rule.get('severity')}")

    if rule.get("pattern_type") == "exact_map":
        wrong = rule.get("wrong") or []
        right = rule.get("right")
        right_map = rule.get("right_map") or {}
        if not wrong:
            errors.append("exact_map rule has empty 'wrong' list")
        if not right and not right_map:
            errors.append("exact_map rule needs 'right' or 'right_map'")
        if right_map:
            for w in wrong:
                if w not in right_map and not right:
                    errors.append(f"exact_map missing mapping for '{w}'")

    return errors


def insert_quarantine(conn: Any, issue: QaIssue) -> None:
    conn.execute(
        """
        INSERT INTO quarantine (source_id, raw_record_json, reason_code, detail, detected_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            issue.source_id,
            json.dumps(issue.raw_record, ensure_ascii=False),
            issue.reason_code,
            issue.detail,
            utc_now_iso(),
        ),
    )


def record_conflict(
    conn: Any,
    lemma_plain: str,
    field_name: str,
    source_a_id: str,
    value_a: str,
    source_b_id: str,
    value_b: str,
) -> None:
    conn.execute(
        """
        INSERT INTO conflicts
            (lemma_plain, field_name, source_a_id, value_a, source_b_id, value_b, detected_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (lemma_plain, field_name, source_a_id, value_a, source_b_id, value_b, utc_now_iso()),
    )
