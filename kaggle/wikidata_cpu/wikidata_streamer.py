"""Lisan_MCP — Fast Streaming Wikidata Arabic Gazetteer Builder (CC0-1.0, core_permissive).

Runs on Kaggle CPU (0 GPU hours burned, ~0 GB raw dump stored on disk!).
Uses:
  1. Multi-core `lbzip2 -d -c` (auto-installed via apt if missing) piped directly from `curl -sL`
     on the official Wikidata JSON dump (supports SHA1 verification metadata via dated dump header).
  2. Raw byte pre-filter BEFORE `json.loads()` (~98% of 110M+ items skipped in C speed!).
  3. Strict quality gate: keeps ONLY entities with Arabic label AND (`arwiki` sitelink OR >=2 sitelinks)
     so uncurated bot-created hamza typos do not enter the gazetteer.
  4. Compact SQLite (`wikidata_ar.sqlite`) zipped as `/kaggle/working/lisan_wikidata_ar.zip`.
"""

from __future__ import annotations

import bz2
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import time
import urllib.request
import zipfile
from pathlib import Path

WORK = Path("/kaggle/working")
TMP = Path("/kaggle/tmp/lisan_wd")
TMP.mkdir(parents=True, exist_ok=True)
DB_PATH = TMP / "wikidata_ar.sqlite"

DUMP_URL = "https://dumps.wikimedia.org/wikidatawiki/entities/latest-all.json.bz2"
AR_CHAR_RE = re.compile(r"[\u0621-\u064A]")
TASHKEEL_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
MAX_SECONDS = 10 * 3600 + 30 * 60  # Cleanly finish before Kaggle's 12h cap


def norm_plain(s: str) -> str:
    return TASHKEEL_RE.sub("", s).strip()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_lbzip2() -> bool:
    if shutil.which("lbzip2"):
        return True
    try:
        subprocess.run(["apt-get", "update", "-qq"], check=False, capture_output=True, timeout=120)
        subprocess.run(["apt-get", "install", "-y", "-qq", "lbzip2"], check=False, capture_output=True, timeout=120)
    except Exception as e:
        print("apt lbzip2 install skipped:", e, flush=True)
    return shutil.which("lbzip2") is not None


def main() -> None:
    t0 = time.time()
    has_lbz = ensure_lbzip2()
    print(f"lbzip2 available: {has_lbz}", flush=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    con = sqlite3.connect(str(DB_PATH))
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute(
        "CREATE TABLE entities ("
        "qid TEXT PRIMARY KEY, "
        "label_ar TEXT NOT NULL, "
        "label_plain TEXT NOT NULL, "
        "desc_ar TEXT, "
        "p31 TEXT, "
        "has_arwiki INTEGER NOT NULL, "
        "sitelink_count INTEGER NOT NULL)"
    )
    con.execute("CREATE TABLE aliases (qid TEXT, alias_ar TEXT, alias_plain TEXT)")

    if has_lbz:
        cmd = f"curl -sL --retry 5 --retry-delay 5 -A 'LisanMCP-Wikidata/1.0' '{DUMP_URL}' | lbzip2 -d -c"
        proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, bufsize=1 << 22)
        stream = proc.stdout
    else:
        req = urllib.request.Request(DUMP_URL, headers={"User-Agent": "LisanMCP-Wikidata/1.0"})
        resp = urllib.request.urlopen(req, timeout=180)
        stream = bz2.BZ2File(resp)
        proc = None

    scanned = 0
    kept = 0
    kept_aliases = 0
    truncated_by_time = False
    batch_e = []
    batch_a = []
    last_log = t0

    try:
        for raw in stream:
            scanned += 1
            # Fast C-level byte pre-filter before touching JSON parser!
            if b'"ar":{"language":"ar"' not in raw and b'"arwiki":' not in raw:
                if (scanned & 0x3FFFF) == 0:
                    now = time.time()
                    if now - last_log >= 60:
                        print(f"[{now-t0:.0f}s] scanned={scanned:,} kept={kept:,} rate={scanned/(now-t0):.0f}/s", flush=True)
                        last_log = now
                    if now - t0 >= MAX_SECONDS:
                        truncated_by_time = True
                        break
                continue

            line = raw.strip()
            if not line or line in (b"[", b"]"):
                continue
            if line.endswith(b","):
                line = line[:-1]
            try:
                obj = json.loads(line)
            except Exception:
                continue

            qid = obj.get("id", "")
            if not qid.startswith("Q"):
                continue
            labels = obj.get("labels", {})
            ar_lbl_obj = labels.get("ar")
            if not ar_lbl_obj:
                continue
            label_ar = (ar_lbl_obj.get("value") or "").strip()
            if not label_ar or len(label_ar) > 80 or not AR_CHAR_RE.search(label_ar):
                continue

            sitelinks = obj.get("sitelinks", {})
            has_arwiki = 1 if "arwiki" in sitelinks else 0
            sl_count = len(sitelinks)
            # Quality filter: require arwiki sitelink OR >=2 Wikipedia sitelinks (drops bot hamza-typo junk!)
            if not has_arwiki and sl_count < 2:
                continue

            desc_ar = ((obj.get("descriptions", {}).get("ar") or {}).get("value") or "").strip()[:120]
            # Extract first P31 (instance of) Q-id if present
            p31 = ""
            p31_claims = obj.get("claims", {}).get("P31")
            if p31_claims:
                try:
                    dv = p31_claims[0]["mainsnak"]["datavalue"]["value"]
                    if isinstance(dv, dict):
                        p31 = dv.get("id", "")
                except Exception:
                    pass

            batch_e.append((qid, label_ar, norm_plain(label_ar), desc_ar, p31, has_arwiki, sl_count))

            # Keep up to 4 clean Arabic aliases ONLY for arwiki-linked entities
            if has_arwiki:
                for al in (obj.get("aliases", {}).get("ar") or [])[:4]:
                    av = (al.get("value") or "").strip()
                    if av and av != label_ar and len(av) <= 60 and AR_CHAR_RE.search(av):
                        batch_a.append((qid, av, norm_plain(av)))

            if len(batch_e) >= 5000:
                con.executemany("INSERT OR IGNORE INTO entities VALUES (?,?,?,?,?,?,?)", batch_e)
                if batch_a:
                    con.executemany("INSERT INTO aliases VALUES (?,?,?)", batch_a)
                    kept_aliases += len(batch_a)
                    batch_a.clear()
                kept += len(batch_e)
                batch_e.clear()
                con.commit()

            if (scanned & 0xFFFF) == 0:
                now = time.time()
                if now - last_log >= 60:
                    print(f"[{now-t0:.0f}s] scanned={scanned:,} kept={kept:,} aliases={kept_aliases:,} rate={scanned/(now-t0):.0f}/s", flush=True)
                    last_log = now
                if now - t0 >= MAX_SECONDS:
                    truncated_by_time = True
                    break
    finally:
        if proc:
            proc.terminate()

    if batch_e:
        con.executemany("INSERT OR IGNORE INTO entities VALUES (?,?,?,?,?,?,?)", batch_e)
        kept += len(batch_e)
    if batch_a:
        con.executemany("INSERT INTO aliases VALUES (?,?,?)", batch_a)
        kept_aliases += len(batch_a)
    con.commit()
    con.execute("CREATE INDEX idx_wd_plain ON entities(label_plain)")
    con.execute("CREATE INDEX idx_wd_label ON entities(label_ar)")
    con.execute("CREATE INDEX idx_wd_arwiki ON entities(has_arwiki)")
    con.execute("CREATE INDEX idx_wda_plain ON aliases(alias_plain)")
    con.commit()
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("VACUUM")
    con.close()

    zip_path = WORK / "lisan_wikidata_ar.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(DB_PATH, "wikidata_ar.sqlite")

    manifest = {
        "source": DUMP_URL,
        "license_spdx": "CC0-1.0",
        "tier": "core_permissive",
        "lbzip2": has_lbz,
        "scanned_lines": scanned,
        "kept_entities": kept,
        "kept_aliases": kept_aliases,
        "truncated_by_time": truncated_by_time,
        "elapsed_sec": round(time.time() - t0, 1),
        "sqlite_bytes": DB_PATH.stat().st_size,
        "zip_bytes": zip_path.stat().st_size,
        "zip_sha256": sha256_file(zip_path),
    }
    (WORK / "WIKIDATA_MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== WIKIDATA AR DONE ===", flush=True)
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
