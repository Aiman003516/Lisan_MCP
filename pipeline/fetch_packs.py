"""`lisan-fetch`: License-aware pack inspector, SHA-256 verifier, and manifest builder.

Helps any new user or CI/commercial packager:
- Inspect every declared pack/model across `core_permissive`, `sharealike_pack`,
  `copyleft_pack`, and `user_nc` tiers (from `DATA_LICENSES.json`).
- Verify real SHA-256 digests against a locked manifest (`data/packs_sha256.json`).
- Enforce `--commercial-strict` (blocks `copyleft_pack` and `user_nc` unless explicitly opted in).
- Print exact `lisan-mcp` CLI flags for the user's installed & license-approved packs.

Usage:
    python -m pipeline.fetch_packs --status
    python -m pipeline.fetch_packs --status --commercial-strict
    python -m pipeline.fetch_packs --write-manifest
    python -m pipeline.fetch_packs --verify
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LICENSES_JSON = ROOT / "DATA_LICENSES.json"
MANIFEST_JSON = ROOT / "data" / "packs_sha256.json"

PACK_DEFS: list[dict[str, Any]] = [
    {
        "id": "lisan_core",
        "path": "data/lisan_core.db",
        "tier": "core_permissive",
        "spdx": "Apache-2.0 / CC-BY-4.0 / MPL-1.1",
        "cli_flag": "--db",
        "description": "Core SQLite DB (rules, ALMOR, AWN4, Ayaspell, MAQAM n-grams)",
    },
    {
        "id": "pack_wikidata_ar",
        "path": "data/packs/pack_wikidata_ar.db",
        "tier": "core_permissive",
        "spdx": "CC0-1.0",
        "cli_flag": "--wikidata-db",
        "description": "1.74M Arabic named entities & canonical hamza spelling",
    },
    {
        "id": "pack_geonames_ar",
        "path": "data/packs/pack_geonames_ar.db",
        "tier": "core_permissive",
        "spdx": "CC-BY-4.0",
        "cli_flag": "--geonames-db",
        "description": "14,346 global Arabic geographical entities",
    },
    {
        "id": "pack_gulf_dialect",
        "path": "data/packs/pack_gulf_dialect.db",
        "tier": "core_permissive",
        "spdx": "CC-BY-4.0",
        "cli_flag": "--gulf-db",
        "description": "CALIMA-GLF-01 Gulf Arabic cache (L3 register advisory)",
    },
    {
        "id": "pack_heritage_core",
        "path": "data/packs/pack_heritage_core.db",
        "tier": "core_permissive",
        "spdx": "Apache-2.0 / CC-BY-4.0",
        "cli_flag": "--heritage-db",
        "description": "Layer 7 Hybrid Heritage RAG (rules + MAQAM Imla'i 5,866 verses)",
    },
    {
        "id": "brain_a_v2_pos",
        "path": "data/models/brains_v2/brain_a_v2_pos.bin",
        "tier": "core_permissive",
        "spdx": "MIT / CC-BY-4.0",
        "cli_flag": None,
        "description": "Brain A v2 Viterbi tagger (POS head, pure Rust LSBA v2)",
    },
    {
        "id": "tashkeel_nano_1p1m",
        "path": "data/models/tashkeel_nano_1p1m/model.onnx",
        "tier": "core_permissive",
        "spdx": "Apache-2.0",
        "cli_flag": None,
        "description": "Layer 6 fast ONNX diacritizer (4.8 MB)",
    },
    {
        "id": "catt_ed_int8",
        "path": "data/models/catt_ed_int8/encoder_int8.onnx",
        "tier": "core_permissive",
        "spdx": "Apache-2.0",
        "cli_flag": None,
        "description": "Layer 6 accurate INT8 ONNX encoder-decoder diacritizer (26.7 MB)",
    },
    {
        "id": "pack_arwiktionary",
        "path": "data/packs/pack_arwiktionary.db",
        "tier": "sharealike_pack",
        "spdx": "CC-BY-SA-4.0",
        "cli_flag": "--wiktionary-db",
        "description": "Arabic Wiktionary sidecar (36.6K entries; --no-sa disables)",
    },
    {
        "id": "pack_camel_freq_sa",
        "path": "data/packs/pack_camel_freq_sa.db",
        "tier": "sharealike_pack",
        "spdx": "CC-BY-SA-4.0",
        "cli_flag": "--camel-freq-db",
        "description": "CAMeL Lab MSA/CA/DA frequency lists (986K rows; --no-sa disables)",
    },
    {
        "id": "pack_conceptnet_ar_sa",
        "path": "data/packs/pack_conceptnet_ar_sa.db",
        "tier": "sharealike_pack",
        "spdx": "CC-BY-SA-4.0",
        "cli_flag": "--conceptnet-db",
        "description": "ConceptNet Arabic semantic relations (143K edges; --no-sa disables)",
    },
    {
        "id": "pack_arwiki_pmi_sa",
        "path": "data/packs/pack_arwiki_pmi_sa.db",
        "tier": "sharealike_pack",
        "spdx": "CC-BY-SA-4.0",
        "cli_flag": "--arwiki-db",
        "description": "Wave 2 Arabic Wikipedia titles, bigrams & verb_prep PMI (--no-sa disables)",
    },
    {
        "id": "fasttext_ar_150k_128d_int8",
        "path": "data/models/fasttext_w2/fasttext_ar_150k_128d_int8.bin",
        "tier": "sharealike_pack",
        "spdx": "CC-BY-SA-3.0",
        "cli_flag": "--fasttext-bin",
        "description": "Wave 2 FastText PCA-128d INT8 (150K words; --no-sa disables)",
    },
    {
        "id": "pack_classical",
        "path": "data/packs/pack_classical.db",
        "tier": "copyleft_pack",
        "spdx": "GPL-3.0",
        "cli_flag": "--classical-db",
        "description": "Lane's Arabic-English Lexicon (GPL-3.0; excluded by --no-gpl / --commercial-strict)",
    },
    {
        "id": "pack_openiti_nc",
        "path": "data/packs/pack_openiti_nc.db",
        "tier": "user_nc",
        "spdx": "CC-BY-NC-SA-4.0",
        "cli_flag": "--openiti-nc-db",
        "description": "OpenITI 8 classical lexicons (OCR-digitized; NC-only; excluded by --no-nc / --commercial-strict)",
    },
]


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(chunk_size)
            if not buf:
                break
            h.update(buf)
    return h.hexdigest()


def tier_allowed(tier: str, commercial_strict: bool, no_sa: bool, no_gpl: bool, no_nc: bool) -> bool:
    if commercial_strict:
        no_nc = True
        no_gpl = True
    if tier == "user_nc" and no_nc:
        return False
    if tier == "copyleft_pack" and no_gpl:
        return False
    if tier == "sharealike_pack" and no_sa:
        return False
    return True


def build_status(
    root: Path = ROOT,
    commercial_strict: bool = False,
    no_sa: bool = False,
    no_gpl: bool = False,
    no_nc: bool = False,
) -> dict[str, Any]:
    items = []
    recommended_args: list[str] = []
    if commercial_strict:
        recommended_args.append("--commercial-strict")
    else:
        if no_nc:
            recommended_args.append("--no-nc")
        if no_gpl:
            recommended_args.append("--no-gpl")
    if no_sa:
        recommended_args.append("--no-sa")

    for pd in PACK_DEFS:
        fpath = root / pd["path"]
        exists = fpath.exists()
        allowed = tier_allowed(pd["tier"], commercial_strict, no_sa, no_gpl, no_nc)
        size_mb = round(fpath.stat().st_size / (1024 * 1024), 2) if exists else 0.0
        items.append({
            "id": pd["id"],
            "tier": pd["tier"],
            "spdx": pd["spdx"],
            "path": pd["path"],
            "installed": exists,
            "size_mb": size_mb,
            "allowed": allowed,
            "active": exists and allowed,
            "ocr_warning": pd["id"] == "pack_openiti_nc",
            "description": pd["description"],
        })
        if exists and allowed and pd["cli_flag"]:
            recommended_args.extend([pd["cli_flag"], str(fpath)])

    return {
        "commercial_strict": commercial_strict,
        "no_sa": no_sa,
        "no_gpl": no_gpl,
        "no_nc": no_nc,
        "packs": items,
        "recommended_cli_args": recommended_args,
    }


def write_manifest(root: Path = ROOT, out_path: Path = MANIFEST_JSON) -> dict[str, Any]:
    entries: dict[str, dict[str, Any]] = {}
    for pd in PACK_DEFS:
        fpath = root / pd["path"]
        if not fpath.exists():
            continue
        entries[pd["id"]] = {
            "path": pd["path"],
            "tier": pd["tier"],
            "spdx": pd["spdx"],
            "bytes": fpath.stat().st_size,
            "sha256": sha256_file(fpath),
        }
    manifest = {"schema_version": "1.0", "entries": entries}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def verify_manifest(root: Path = ROOT, manifest_path: Path = MANIFEST_JSON) -> tuple[bool, list[dict[str, Any]]]:
    if not manifest_path.exists():
        return False, [{"id": "*", "status": "missing_manifest", "path": str(manifest_path)}]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    results: list[dict[str, Any]] = []
    all_ok = True
    for pid, meta in manifest.get("entries", {}).items():
        fpath = root / meta["path"]
        if not fpath.exists():
            results.append({"id": pid, "status": "missing", "path": meta["path"]})
            all_ok = False
            continue
        actual_size = fpath.stat().st_size
        if actual_size != meta["bytes"]:
            results.append({"id": pid, "status": "size_mismatch", "expected": meta["bytes"], "actual": actual_size})
            all_ok = False
            continue
        actual_sha = sha256_file(fpath)
        if actual_sha != meta["sha256"]:
            results.append({"id": pid, "status": "sha256_mismatch", "expected": meta["sha256"], "actual": actual_sha})
            all_ok = False
            continue
        results.append({"id": pid, "status": "ok", "path": meta["path"], "bytes": actual_size})
    return all_ok, results


def main() -> None:
    parser = argparse.ArgumentParser(description="lisan-fetch: license-aware pack status & SHA-256 verifier")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--write-manifest", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--commercial-strict", action="store_true")
    parser.add_argument("--no-sa", action="store_true")
    parser.add_argument("--no-gpl", action="store_true")
    parser.add_argument("--no-nc", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    if args.write_manifest:
        m = write_manifest()
        print(f"[lisan-fetch] Wrote SHA-256 manifest ({len(m['entries'])} installed packs) -> {MANIFEST_JSON}")
        if not (args.verify or args.status):
            return

    if args.verify:
        ok, res = verify_manifest()
        if args.json:
            print(json.dumps({"ok": ok, "results": res}, ensure_ascii=False, indent=2))
        else:
            for r in res:
                print(f"  [{r['status'].upper():15s}] {r['id']} ({r.get('path', '')})")
            print(f"[lisan-fetch] Verification: {'PASSED' if ok else 'FAILED'}")
        sys.exit(0 if ok else 1)

    st = build_status(
        commercial_strict=args.commercial_strict,
        no_sa=args.no_sa,
        no_gpl=args.no_gpl,
        no_nc=args.no_nc,
    )
    if args.json:
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return
    print(f"[lisan-fetch] Pack Status (commercial_strict={args.commercial_strict}, no_sa={args.no_sa})")
    for p in st["packs"]:
        mark = "ACTIVE" if p["active"] else ("BLOCKED" if p["installed"] else "MISSING")
        ocr = " [OCR]" if p["ocr_warning"] else ""
        print(f"  [{mark:7s}] {p['id']:28s} {p['size_mb']:6.2f} MB | {p['tier']:15s} | {p['spdx']}{ocr}")


if __name__ == "__main__":
    main()
