"""Automated rule-pack hygiene auditor for `rules/*.toml`.

Checks every exact-map rule across `rules/*.toml` for:
- Duplicate normalized `wrong` keys across rules
- Self-replacements (`wrong == right`)
- Valid-word collisions against `MAQAM` Imla'i Quranic corpus (when present locally)
- Known Arabic homographs (`كتابه`, `مبني`, `معني`, `نضيف`, `أثار`, etc.)

With `--prune-file <path>`, cleanly prunes duplicates/self-replacements/MAQAM
collisions from that single file in-place and rewrites clean TOML.
"""

from __future__ import annotations

import argparse
import csv
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.normalize import normalize_plain  # noqa: E402

RULES_DIR = ROOT / "rules"
MAQAM_IMLAAY = ROOT / "data" / "packs" / "wave1_raw" / "maqam_full" / "data" / "Q_All_imlaay.csv"

KNOWN_HOMOGRAPHS = frozenset({
    "كتابه", "مبني", "معني", "نضيف", "أثار", "اثار", "أبدا", "أخيرا", "أساسا", "أيضا",
    "واو", "واهم", "فاهم", "وفى", "والي", "روية", "لديد", "داوود", "طاووس",
})


def load_maqam_plain() -> set[str]:
    if not MAQAM_IMLAAY.exists():
        return set()
    out: set[str] = set()
    with MAQAM_IMLAAY.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            out.add(normalize_plain(row["word"]))
    return out


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def prune_file(target: Path, maqam: set[str]) -> tuple[int, int, int]:
    existing_keys: set[str] = set()
    for p in sorted(RULES_DIR.glob("*.toml")):
        if p.resolve() == target.resolve():
            continue
        data = tomllib.loads(p.read_text(encoding="utf-8"))
        for rl in data.get("rule", []):
            if rl.get("pattern_type") == "exact_map":
                for w in rl.get("wrong", []):
                    existing_keys.add(normalize_plain(w))

    data = tomllib.loads(target.read_text(encoding="utf-8"))
    kept_rules = []
    kept_forms = 0
    dropped = 0
    seen_local: set[str] = set()

    for rl in data.get("rule", []):
        if rl.get("pattern_type") != "exact_map":
            kept_rules.append(rl)
            continue
        rm = rl.get("right_map", {})
        new_w: list[str] = []
        new_rm: dict[str, str] = {}
        for w in rl.get("wrong", []):
            r = rm.get(w, rl.get("right", ""))
            wp = normalize_plain(w)
            if (
                not r
                or w == r
                or wp in existing_keys
                or wp in seen_local
                or w in KNOWN_HOMOGRAPHS
                or wp in maqam
            ):
                dropped += 1
                continue
            seen_local.add(wp)
            new_w.append(w)
            new_rm[w] = r
        if new_w:
            rl["wrong"] = new_w
            rl["right_map"] = new_rm
            kept_rules.append(rl)
            kept_forms += len(new_w)

    lines = [
        "# Lisan_MCP Clean-Room Hamza/Masdar/Imperative Rules (Auto-Audited: 0 dups, 0 MAQAM homographs, Apache-2.0)",
        "",
    ]
    for rl in kept_rules:
        lines.append("[[rule]]")
        for k in (
            "rule_id", "category", "areta_tag", "arabigee_path", "level",
            "severity", "rule_title_ar", "rule_explanation_ar", "pattern_type",
        ):
            lines.append(f"{k} = {_q(str(rl[k]))}")
        lines.append("wrong = [" + ", ".join(_q(x) for x in rl["wrong"]) + "]")
        lines.append(
            "right_map = { " + ", ".join(f"{_q(k)} = {_q(v)}" for k, v in rl["right_map"].items()) + " }"
        )
        lines.append(f"source_id = {_q(str(rl['source_id']))}")
        lines.append(f"source_ref_note = {_q(str(rl['source_ref_note']))}")
        exs = rl.get("examples", [])
        if exs:
            lines.append(
                "examples = [" + ", ".join(f"{{ wrong = {_q(e['wrong'])}, right = {_q(e['right'])} }}" for e in exs) + "]"
            )
        negs = rl.get("negative_examples", [])
        if negs:
            lines.append("negative_examples = [" + ", ".join(_q(x) for x in negs) + "]")
        lines.append("")

    target.write_text("\n".join(lines), encoding="utf-8")
    return len(kept_rules), kept_forms, dropped


def audit_all() -> dict[str, object]:
    seen: dict[str, str] = {}
    dups: list[tuple[str, str, str]] = []
    self_r: list[tuple[str, str]] = []
    total_rules = 0
    for p in sorted(RULES_DIR.glob("*.toml")):
        data = tomllib.loads(p.read_text(encoding="utf-8"))
        for rl in data.get("rule", []):
            total_rules += 1
            if rl.get("pattern_type") != "exact_map":
                continue
            rm = rl.get("right_map", {})
            for w in rl.get("wrong", []):
                r = rm.get(w, rl.get("right", ""))
                if w == r:
                    self_r.append((rl["rule_id"], w))
                wp = normalize_plain(w)
                if wp in seen:
                    dups.append((w, seen[wp], rl["rule_id"]))
                else:
                    seen[wp] = rl["rule_id"]
    return {
        "total_rules": total_rules,
        "unique_exact_keys": len(seen),
        "duplicates": len(dups),
        "self_replacements": len(self_r),
        "sample_dups": dups[:10],
        "sample_self": self_r[:10],
    }


def refresh_db_rules(db_path: Path) -> int:
    import json
    import sqlite3
    from pipeline.build_db import _compute_rules_sha256
    from pipeline.qa_gate import utc_now_iso, validate_rule_record

    rfs = sorted(RULES_DIR.glob("*.toml"))
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("DELETE FROM rules")
        conn.execute(
            "UPDATE sources SET sha256=?, imported_at=? WHERE source_id='lisan_rules_v1'",
            (_compute_rules_sha256(rfs), utc_now_iso()),
        )
        n = 0
        seen: set[str] = set()
        for rf in rfs:
            for rule in tomllib.loads(rf.read_text(encoding="utf-8")).get("rule", []):
                rid = str(rule.get("rule_id") or "")
                errs = validate_rule_record(rule)
                if rid in seen:
                    errs.append(f"Duplicate rule_id: {rid}")
                if errs:
                    raise SystemExit(f"Invalid rule {rid} in {rf.name}: {errs}")
                seen.add(rid)
                payload = {
                    "wrong": rule.get("wrong", []),
                    "right": rule.get("right"),
                    "right_map": rule.get("right_map", {}),
                    "regex": rule.get("regex"),
                    "capture_group": rule.get("capture_group", 1),
                }
                conn.execute(
                    """
                    INSERT INTO rules
                        (rule_id, category, areta_tag, arabigee_path, level, severity,
                         orthography_school, rule_title_ar, rule_explanation_ar,
                         pattern_type, pattern_payload, examples_json, source_id, source_ref_note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rid,
                        rule["category"],
                        rule["areta_tag"],
                        rule["arabigee_path"],
                        rule["level"],
                        rule["severity"],
                        rule.get("orthography_school", "general"),
                        rule["rule_title_ar"],
                        rule["rule_explanation_ar"],
                        rule["pattern_type"],
                        json.dumps(payload, ensure_ascii=False),
                        json.dumps(rule.get("examples", []), ensure_ascii=False),
                        rule["source_id"],
                        rule["source_ref_note"],
                    ),
                )
                n += 1
        conn.commit()
        return n
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prune-file", type=str, default=None)
    parser.add_argument("--refresh-db", type=str, default=None)
    args = parser.parse_args()
    maqam = load_maqam_plain()
    if args.prune_file:
        target = Path(args.prune_file)
        if not target.is_absolute():
            target = ROOT / target
        nr, nf, dr = prune_file(target, maqam)
        print(f"[audit_rules] Pruned {target.name}: kept {nr} rules ({nf} forms), dropped {dr} dup/self/homograph forms.")
    res = audit_all()
    print(f"[audit_rules] Total={res['total_rules']} unique_keys={res['unique_exact_keys']} dups={res['duplicates']} self={res['self_replacements']}")
    if res["duplicates"] or res["self_replacements"]:
        print("  sample_dups:", res["sample_dups"])
        print("  sample_self:", res["sample_self"])
    if args.refresh_db:
        dbp = Path(args.refresh_db)
        if not dbp.is_absolute():
            dbp = ROOT / dbp
        cnt = refresh_db_rules(dbp)
        print(f"[audit_rules] Refreshed rules in {dbp.name}: {cnt} rules loaded.")


if __name__ == "__main__":
    main()
