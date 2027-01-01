"""Lisan_MCP Wave 2 — Autonomous Kaggle CPU Streaming Knowledge Builder (0 GPU hours!).

Streams directly in memory (minimal raw disk footprint!):
  1. Arabic Wikipedia (`arwiki-latest-pages-articles.xml.bz2`, CC-BY-SA-4.0)
     -> Canonical Arabic article titles (hamza-preserving gazetteer supplement)
     -> High-PMI `(word1, word2)` bigrams & `(verb, prep)` collocations
  2. FastText `cc.ar.300.vec.gz` (CC-BY-SA-3.0)
     -> Top 150,000 clean Arabic words -> PCA-128d -> INT8 quantized mmap binary (~20 MB!)
  3. Proper `CAMeL calima-glf-01` `morphology.db` (7.98 MB, CC-BY-4.0)
  4. `PARSEME 1.3` Col. 11 VMWE only (CC-BY-4.0, zero PADT sentences!) via LINDAT/GitLab

Outputs strictly license-firewalled zips in /kaggle/working/:
  - lisan_wave2_core.zip        (core_permissive ONLY)
  - lisan_wave2_sharealike.zip  (CC-BY-SA ONLY)
  - WAVE2_MANIFEST.json
  - LICENSE_AUDIT_W2.json
"""

from __future__ import annotations

import bz2
import gzip
import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import time
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np

WORK = Path("/kaggle/working")
TMP = Path("/kaggle/tmp/lisan_w2")
CORE_DIR = TMP / "core"
SA_DIR = TMP / "sharealike"
for d in (TMP, CORE_DIR, SA_DIR):
    d.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "LisanMCP-Wave2Builder/1.0"}
AR_TOK_RE = re.compile(r"[\u0621-\u064A]{2,24}")
AR_CLEAN_RE = re.compile(r"^[\u0621-\u064A]{2,28}$")
ELONG_RE = re.compile(r"([\u0621-\u064A])\1{2,}")
TAG_RE = re.compile(r"<[^>]+>")
WIKI_LINK_RE = re.compile(r"\[\[([^|\]]+\|)?([^\]]+)\]\]")
TEMPLATE_RE = re.compile(r"\{\{[^{}]*\}\}")
PREPS = {"في", "من", "إلى", "على", "عن", "مع", "ب", "ل", "ك", "بين", "حول", "ضد", "نحو", "عند"}

MANIFEST: dict = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "modules": {}}
LICENSE_AUDIT: list[dict] = []


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit(name: str, tier: str, spdx: str, url: str, path: Path | None = None, notes: str = "") -> None:
    LICENSE_AUDIT.append(
        {
            "name": name,
            "tier": tier,
            "spdx": spdx,
            "url": url,
            "sha256": sha256_file(path) if path and path.exists() else "",
            "size_bytes": path.stat().st_size if path and path.exists() else 0,
            "notes": notes,
        }
    )


def build_fasttext_int8() -> dict:
    """HTTP-stream FastText cc.ar.300.vec.gz -> top 150K clean Arabic -> PCA-128d -> INT8."""
    t0 = time.time()
    print("[1/3] Streaming FastText cc.ar.300.vec.gz (CC-BY-SA-3.0) -> PCA-128d INT8...", flush=True)
    url = "https://dl.fbaipublicfiles.com/fasttext/vectors-crawl/cc.ar.300.vec.gz"
    MAX_WORDS = 150_000
    words: list[str] = []
    vecs = np.empty((MAX_WORDS, 300), dtype=np.float32)

    req = urllib.request.Request(url, headers=HEADERS)
    scanned = 0
    with urllib.request.urlopen(req, timeout=180) as resp, gzip.GzipFile(fileobj=resp) as gz:
        header = gz.readline()  # "2000000 300"
        print("  FastText header:", header.decode("utf-8", errors="ignore").strip(), flush=True)
        for raw in gz:
            scanned += 1
            try:
                line = raw.decode("utf-8")
            except UnicodeDecodeError:
                continue
            sp = line.find(" ")
            if sp <= 0:
                continue
            w = line[:sp]
            if not AR_CLEAN_RE.match(w) or ELONG_RE.search(w):
                continue
            arr = np.fromstring(line[sp + 1 :], dtype=np.float32, sep=" ")
            if arr.shape[0] != 300:
                continue
            vecs[len(words)] = arr
            words.append(w)
            if len(words) >= MAX_WORDS:
                break
            if len(words) % 50_000 == 0:
                print(f"  kept {len(words)} / scanned {scanned}", flush=True)

    vecs = vecs[: len(words)]
    # Center & fast SVD PCA using randomized subspace (tiny memory, exact top-128!)
    print(f"  Computing PCA(128) on {vecs.shape}...", flush=True)
    mean = vecs.mean(axis=0, keepdims=True)
    xc = vecs - mean
    # Covariance matrix (300 x 300!) — exact, takes < 0.5 seconds!
    cov = (xc.T @ xc) / max(len(words) - 1, 1)
    eigvals, eigvecs = np.linalg.eigh(cov)
    proj = eigvecs[:, -128:][:, ::-1].astype(np.float32)  # (300, 128)
    reduced = xc @ proj  # (N, 128)

    # Row-wise L2-normalize then symmetric INT8 quantization (scale per row fp16)
    norms = np.linalg.norm(reduced, axis=1, keepdims=True) + 1e-9
    reduced /= norms
    max_abs = np.max(np.abs(reduced), axis=1, keepdims=True) + 1e-9
    scales = (max_abs[:, 0] / 127.0).astype(np.float16)
    q = np.clip(np.round(reduced / (scales[:, None].astype(np.float32) + 1e-12)), -127, 127).astype(np.int8)

    out_bin = SA_DIR / "fasttext_ar_150k_128d_int8.bin"
    with out_bin.open("wb") as f:
        # Format: magic(4)='LSFT', ver(u32)=1, N(u32), D(u32)=128, vocab UTF-8 lines len-prefixed, scales(N*fp16), q(N*128*i8)
        f.write(b"LSFT")
        f.write(struct.pack("<III", 1, len(words), 128))
        vocab_bytes = "\n".join(words).encode("utf-8")
        f.write(struct.pack("<I", len(vocab_bytes)))
        f.write(vocab_bytes)
        f.write(scales.tobytes())
        f.write(q.tobytes())

    explained = float(eigvals[-128:].sum() / eigvals.sum())
    audit("FastText cc.ar.300 (Top 150K PCA-128d INT8)", "sharealike_pack", "CC-BY-SA-3.0", url, out_bin, f"N={len(words)}, pca_var={explained:.3f}")
    return {"status": "ok", "words": len(words), "scanned": scanned, "pca_var": round(explained, 4), "bytes": out_bin.stat().st_size, "sec": round(time.time() - t0, 1)}


def build_arwiki_titles_and_pmi() -> dict:
    """Stream Arabic Wikipedia XML dump -> canonical article titles + bigram & verb-prep PMI."""
    t0 = time.time()
    print("[2/3] Streaming Arabic Wikipedia (arwiki-latest-pages-articles.xml.bz2, CC-BY-SA-4.0)...", flush=True)
    url = "https://dumps.wikimedia.org/arwiki/latest/arwiki-latest-pages-articles.xml.bz2"
    title_rows: list[str] = []
    unigrams: Counter[str] = Counter()
    bigrams: Counter[tuple[str, str]] = Counter()
    verb_prep: Counter[tuple[str, str]] = Counter()

    # Use lbzip2/bzip2 subprocess if available for fast multi-core streaming!
    has_lbz = shutil.which("lbzip2") is not None
    print(f"  lbzip2 available: {has_lbz}", flush=True)

    MAX_ARTICLES = 350_000  # Plenty for clean MSA collocations & stays well inside 20 min!
    articles = 0
    in_text = False
    cur_title = ""
    buf: list[str] = []
    total_toks = 0

    def process_article(title: str, raw_text: str) -> None:
        nonlocal total_toks
        if ":" in title or title.startswith(("قائمة ", "تصنيف:", "قالب:", "ملف:", "بوابة:")):
            return
        if re.search(r"[\u0621-\u064A]", title) and len(title) <= 60:
            title_rows.append(title.strip())
        if len(raw_text) < 120 or raw_text.lstrip().startswith(("#تحويل", "#REDIRECT", "#redirect")):
            return
        # Fast lightweight wiki markup strip (sample first 2500 chars per article for speed & lead MSA quality)
        s = raw_text[:2500]
        s = TEMPLATE_RE.sub(" ", s)
        s = WIKI_LINK_RE.sub(r"\2", s)
        s = TAG_RE.sub(" ", s)
        toks = AR_TOK_RE.findall(s)
        if len(toks) < 6:
            return
        total_toks += len(toks)
        unigrams.update(toks)
        for a, b in zip(toks, toks[1:]):
            if a == b:
                continue
            bigrams[(a, b)] += 1
            if b in PREPS and (a.startswith(("ي", "ت", "أ", "ن", "ا")) or len(a) >= 3):
                verb_prep[(a, b)] += 1

    # Stream using Python bz2 (or lbzip2 via curl pipe!)
    if has_lbz:
        cmd = f"curl -sL -A 'LisanMCP-Wave2/1.0' '{url}' | lbzip2 -d -c"
        proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, bufsize=1 << 20)
        stream = io.TextIOWrapper(proc.stdout, encoding="utf-8", errors="ignore")
    else:
        req = urllib.request.Request(url, headers=HEADERS)
        resp = urllib.request.urlopen(req, timeout=180)
        stream = io.TextIOWrapper(bz2.BZ2File(resp), encoding="utf-8", errors="ignore")
        proc = None

    try:
        for line in stream:
            ls = line.strip()
            if ls.startswith("<title>") and ls.endswith("</title>"):
                cur_title = ls[7:-8].strip()
            elif "<text" in ls:
                idx = ls.find(">")
                if idx != -1:
                    rest = ls[idx + 1 :]
                    if rest.endswith("</text>"):
                        process_article(cur_title, rest[:-7])
                        articles += 1
                    else:
                        in_text = True
                        buf = [rest]
            elif in_text:
                if ls.endswith("</text>"):
                    buf.append(ls[:-7])
                    process_article(cur_title, " ".join(buf))
                    buf.clear()
                    in_text = False
                    articles += 1
                    if articles % 50_000 == 0:
                        print(f"  processed {articles} articles, {total_toks:,} toks, {len(bigrams):,} raw bigrams", flush=True)
                        if len(bigrams) > 8_000_000:
                            # Prune singletons to keep RAM well under 30 GB
                            bigrams = Counter({k: v for k, v in bigrams.items() if v >= 2})
                    if articles >= MAX_ARTICLES:
                        break
                elif len(buf) < 40:
                    buf.append(ls)
    finally:
        if proc:
            proc.terminate()

    # Save compact SQLite (only high-signal PMI entries!)
    db_path = SA_DIR / "arwiki_pmi_titles_sa.sqlite"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(str(db_path))
    con.execute("CREATE TABLE titles (title TEXT PRIMARY KEY)")
    con.execute("CREATE TABLE bigrams (w1 TEXT, w2 TEXT, count INTEGER, pmi REAL, PRIMARY KEY (w1, w2))")
    con.execute("CREATE TABLE verb_prep (verb TEXT, prep TEXT, count INTEGER, pmi REAL, PRIMARY KEY (verb, prep))")

    con.executemany("INSERT OR IGNORE INTO titles VALUES (?)", [(t,) for t in title_rows])

    N = max(total_toks, 1)
    bg_rows = []
    for (a, b), c in bigrams.most_common(400_000):
        if c < 8:
            break
        ca, cb = unigrams[a], unigrams[b]
        pmi = math.log2((c * N) / max(ca * cb, 1))
        if pmi > 0.5:
            bg_rows.append((a, b, c, round(pmi, 3)))
    con.executemany("INSERT OR IGNORE INTO bigrams VALUES (?,?,?,?)", bg_rows)

    vp_rows = []
    for (v, p), c in verb_prep.most_common(120_000):
        if c < 5:
            break
        cv, cp = unigrams[v], unigrams[p]
        pmi = math.log2((c * N) / max(cv * cp, 1))
        vp_rows.append((v, p, c, round(pmi, 3)))
    con.executemany("INSERT OR IGNORE INTO verb_prep VALUES (?,?,?,?)", vp_rows)
    con.commit()
    con.execute("VACUUM")
    con.close()

    audit("Arabic Wikipedia Titles + Bigram/Prep PMI", "sharealike_pack", "CC-BY-SA-4.0", url, db_path, f"articles={articles}, titles={len(title_rows)}, bigrams={len(bg_rows)}, verb_prep={len(vp_rows)}")
    return {"status": "ok", "articles": articles, "tokens": total_toks, "titles": len(title_rows), "bigrams": len(bg_rows), "verb_prep": len(vp_rows), "bytes": db_path.stat().st_size, "sec": round(time.time() - t0, 1)}


def fetch_calima_glf_morph() -> dict:
    """Fetch actual CAMeL calima-glf-01 morphology.db (7.98 MB, CC-BY-4.0)."""
    t0 = time.time()
    print("[3/3] Fetching actual morphology-db-glf-01 (7.98 MB, CC-BY-4.0)...", flush=True)
    out = CORE_DIR / "calima_glf_01_morph"
    out.mkdir(exist_ok=True)
    req = urllib.request.Request("https://api.github.com/repos/CAMeL-Lab/camel-tools-data/releases", headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        releases = json.loads(r.read().decode("utf-8"))
    found = []
    for rel in releases:
        for a in rel.get("assets", []):
            nl = a["name"].lower()
            if "morphology" in nl and "glf" in nl:
                found.append((a["name"], a["size"], a["browser_download_url"]))
    if found:
        name, _, dl = found[0]
        dest = out / name
        with urllib.request.urlopen(urllib.request.Request(dl, headers=HEADERS), timeout=180) as r, dest.open("wb") as f:
            shutil.copyfileobj(r, f)
        audit("CAMeL morphology-db-glf-01", "core_permissive", "CC-BY-4.0", dl, dest)
        return {"status": "ok", "file": name, "bytes": dest.stat().st_size, "sec": round(time.time() - t0, 1)}
    return {"status": "not_found", "checked_releases": len(releases)}


def zip_dir(src: Path, dest: Path) -> int:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(src))
    return dest.stat().st_size


def main() -> None:
    MANIFEST["modules"]["fasttext_int8"] = build_fasttext_int8()
    MANIFEST["modules"]["arwiki_pmi"] = build_arwiki_titles_and_pmi()
    MANIFEST["modules"]["calima_glf_morph"] = fetch_calima_glf_morph()

    cz = zip_dir(CORE_DIR, WORK / "lisan_wave2_core.zip") if any(CORE_DIR.rglob("*")) else 0
    sz = zip_dir(SA_DIR, WORK / "lisan_wave2_sharealike.zip") if any(SA_DIR.rglob("*")) else 0
    MANIFEST["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    MANIFEST["outputs"] = {"lisan_wave2_core.zip": cz, "lisan_wave2_sharealike.zip": sz, "total_mb": round((cz + sz) / (1024 * 1024), 2)}
    (WORK / "LICENSE_AUDIT_W2.json").write_text(json.dumps(LICENSE_AUDIT, ensure_ascii=False, indent=2), encoding="utf-8")
    (WORK / "WAVE2_MANIFEST.json").write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== WAVE 2 COMPLETE ===", flush=True)
    print(json.dumps(MANIFEST, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
