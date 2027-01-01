"""Download license-verified upstream datasets and benchmarks locally.

All downloads go to `data/downloads/` and `eval/datasets/` (both gitignored)
with a recorded SHA-256 manifest (`data/downloads/manifest.json`).
No copyrighted dictionaries or unverified sources are included.
"""

from __future__ import annotations

import hashlib
import json
import sys
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DOWNLOADS_DIR = ROOT / "data" / "downloads"
EVAL_DIR = ROOT / "eval" / "datasets"
MANIFEST_PATH = DOWNLOADS_DIR / "manifest.json"


@dataclass(frozen=True)
class Asset:
    id: str
    url: str
    dest: Path
    license_spdx: str
    upstream_repo: str
    purpose: str


ASSETS: list[Asset] = [
    Asset(
        id="awn4_xml_gz",
        url="https://raw.githubusercontent.com/Salah-Sal/arabic-wordnet-v4/main/output/awn4.xml.gz",
        dest=DOWNLOADS_DIR / "awn4.xml.gz",
        license_spdx="CC-BY-4.0",
        upstream_repo="https://github.com/Salah-Sal/arabic-wordnet-v4",
        purpose="Arabic WordNet 4.0 synsets & lexical entries",
    ),
    Asset(
        id="awn4_notice",
        url="https://raw.githubusercontent.com/Salah-Sal/arabic-wordnet-v4/main/NOTICE",
        dest=DOWNLOADS_DIR / "awn4_NOTICE.txt",
        license_spdx="CC-BY-4.0",
        upstream_repo="https://github.com/Salah-Sal/arabic-wordnet-v4",
        purpose="Required attribution notice for Arabic WordNet 4.0",
    ),
    Asset(
        id="ayaspell_dic",
        url="https://raw.githubusercontent.com/linuxscout/ayaspell/master/dict/arb_alias.dic",
        dest=DOWNLOADS_DIR / "ayaspell_arb_alias.dic",
        license_spdx="MPL-1.1",
        upstream_repo="https://github.com/linuxscout/ayaspell",
        purpose="Ayaspell Arabic spellcheck dictionary stems (elected MPL-1.1)",
    ),
    Asset(
        id="ayaspell_copying",
        url="https://raw.githubusercontent.com/linuxscout/ayaspell/master/COPYING",
        dest=DOWNLOADS_DIR / "ayaspell_COPYING.txt",
        license_spdx="MPL-1.1",
        upstream_repo="https://github.com/linuxscout/ayaspell",
        purpose="Ayaspell tri-license notice",
    ),
    Asset(
        id="camel_morph_msa_v1",
        url="https://raw.githubusercontent.com/CAMeL-Lab/camel_morph/main/official_releases/lrec-coling2024_release/databases/camel-morph-msa/camel_morph_msa_v1.0.db",
        dest=DOWNLOADS_DIR / "camel_morph_msa_v1.0.db",
        license_spdx="CC-BY-4.0",
        upstream_repo="https://github.com/CAMeL-Lab/camel_morph",
        purpose="CAMeL Morph MSA v1.0 ALMOR morphological database",
    ),
    Asset(
        id="maqam_uthmani",
        url="https://raw.githubusercontent.com/CAMeL-Lab/MAQAM-Quranic-Corpus/main/data/Q_All_uthmani.csv",
        dest=EVAL_DIR / "MAQAM_Q_All_uthmani.csv",
        license_spdx="CC-BY-4.0",
        upstream_repo="https://github.com/CAMeL-Lab/MAQAM-Quranic-Corpus",
        purpose="Full Quranic Uthmani text (zero-edit protected-span benchmark)",
    ),
    Asset(
        id="maqam_imlaay",
        url="https://raw.githubusercontent.com/CAMeL-Lab/MAQAM-Quranic-Corpus/main/data/Q_All_imlaay.csv",
        dest=EVAL_DIR / "MAQAM_Q_All_imlaay.csv",
        license_spdx="CC-BY-4.0",
        upstream_repo="https://github.com/CAMeL-Lab/MAQAM-Quranic-Corpus",
        purpose="Full Quranic Imla'i text (zero-edit protected-span benchmark)",
    ),
    Asset(
        id="nahw_passage",
        url="https://raw.githubusercontent.com/qcri/nahw-arabic-grammar-benchmark/main/Data/Nahw-Passage.json",
        dest=EVAL_DIR / "Nahw-Passage.json",
        license_spdx="Apache-2.0",
        upstream_repo="https://github.com/qcri/nahw-arabic-grammar-benchmark",
        purpose="External human-annotated MSA grammar/orthography benchmark (511 errors)",
    ),
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def download_asset(asset: Asset, force: bool = False) -> dict[str, Any]:
    import shutil
    import subprocess

    asset.dest.parent.mkdir(parents=True, exist_ok=True)
    if asset.dest.exists() and not force and asset.dest.stat().st_size > 0:
        print(f"[SKIP] {asset.id} already exists ({asset.dest.stat().st_size:,} bytes)", flush=True)
    else:
        print(f"[GET]  {asset.id} -> {asset.dest.name} ...", flush=True)
        tmp = asset.dest.with_suffix(asset.dest.suffix + ".part")
        if tmp.exists():
            tmp.unlink()
        curl = shutil.which("curl.exe") or shutil.which("curl")
        if curl:
            subprocess.run(
                [curl, "-fL", "--retry", "3", "--retry-delay", "2", "-sS", "-o", str(tmp), asset.url],
                check=True,
            )
        else:
            req = urllib.request.Request(asset.url, headers={"User-Agent": "Lisan_MCP/0.1"})
            with urllib.request.urlopen(req, timeout=180) as resp, tmp.open("wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
        tmp.replace(asset.dest)
        print(f"[DONE] {asset.id} ({asset.dest.stat().st_size:,} bytes)", flush=True)

    return {
        "id": asset.id,
        "path": str(asset.dest),
        "size_bytes": asset.dest.stat().st_size,
        "sha256": sha256_file(asset.dest),
        "license_spdx": asset.license_spdx,
        "upstream_repo": asset.upstream_repo,
        "url": asset.url,
        "purpose": asset.purpose,
    }


def main() -> None:
    force = "--force" in sys.argv
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    records = [download_asset(a, force=force) for a in ASSETS]
    manifest = {
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "assets": records,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nManifest written to {MANIFEST_PATH} ({len(records)} assets).")


if __name__ == "__main__":
    main()
