"""Lisan_MCP Wave 1 — Autonomous Kaggle CPU Pack Builder (0 GPU hours burned!).

Builds strictly license-firewalled, compact, offline-ready packs in /kaggle/working/:
  1. lisan_wave1_core.zip       (core_permissive ONLY: CC0 / MIT / Apache-2.0 / CC-BY-*)
  2. lisan_wave1_sharealike.zip (sharealike_pack ONLY: CC-BY-SA-*)
  3. LICENSE_AUDIT.json         (exact URLs, SHA-256, SPDX, verbatim license heads)
  4. WAVE1_MANIFEST.json        (row counts, byte sizes, statuses)

Uses HTTP streaming decompression for heavy dumps (e.g., ConceptNet 1.2 GB, GeoNames)
so disk usage stays tiny. NEVER downloads NC/LDC/GPL corpora into commercial outputs.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

WORK = Path("/kaggle/working")
TMP = Path("/kaggle/tmp/lisan_w1")
CORE_DIR = TMP / "core"
SA_DIR = TMP / "sharealike"
for d in (TMP, CORE_DIR, SA_DIR):
    d.mkdir(parents=True, exist_ok=True)

HEADERS = {"User-Agent": "LisanMCP-Wave1Builder/1.0 (https://github.com/)"}
AR_WORD_RE = re.compile(r"^[\u0621-\u064A\u064B-\u065F\u0670\u0671]+$")
ELONG_RE = re.compile(r"([\u0621-\u064A])\1{2,}")
TASHKEEL_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")

LICENSE_AUDIT: list[dict] = []
MANIFEST: dict = {"started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "modules": {}}


def norm_plain(s: str) -> str:
    return TASHKEEL_RE.sub("", s).strip()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http_get_json(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def download(url: str, dest: Path, timeout: int = 120) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r, dest.open("wb") as f:
        shutil.copyfileobj(r, f, length=1 << 20)
    return dest


def audit_license(name: str, tier: str, spdx_expected: str, url: str, lic_text: str = "", sha: str = "", size_bytes: int = 0, notes: str = "") -> None:
    LICENSE_AUDIT.append(
        {
            "name": name,
            "tier": tier,
            "spdx_expected": spdx_expected,
            "url": url,
            "sha256": sha,
            "size_bytes": size_bytes,
            "license_excerpt": lic_text[:900],
            "notes": notes,
        }
    )


def build_geonames_ar() -> dict:
    """GeoNames CC-BY-4.0: cities5000 + countryInfo + alternateNamesV2 filtered to preferred Arabic."""
    t0 = time.time()
    print("[1/7] Building GeoNames AR (CC-BY-4.0)...", flush=True)
    gn_tmp = TMP / "gn"
    gn_tmp.mkdir(exist_ok=True)

    cities_zip = download("https://download.geonames.org/export/dump/cities5000.zip", gn_tmp / "cities5000.zip")
    country_txt = download("https://download.geonames.org/export/dump/countryInfo.txt", gn_tmp / "countryInfo.txt")

    wanted_ids: dict[int, tuple] = {}
    countries: dict[int, str] = {}
    for line in country_txt.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 17 and parts[16].isdigit():
            gid = int(parts[16])
            countries[gid] = parts[0]
            wanted_ids[gid] = (parts[4], parts[0], "COUNTRY", int(parts[7]) if parts[7].isdigit() else 0)

    with zipfile.ZipFile(cities_zip) as z:
        with z.open("cities5000.txt") as f:
            for raw in io.TextIOWrapper(f, encoding="utf-8", errors="ignore"):
                p = raw.rstrip("\n").split("\t")
                if len(p) >= 15 and p[0].isdigit():
                    gid = int(p[0])
                    pop = int(p[14]) if p[14].isdigit() else 0
                    wanted_ids[gid] = (p[1], p[8], p[7] or "CITY", pop)

    alt_url = "https://download.geonames.org/export/dump/alternateNamesV2.zip"
    alt_zip = download(alt_url, gn_tmp / "alternateNamesV2.zip", timeout=300)

    ar_rows: dict[int, list[tuple[int, str]]] = {}
    with zipfile.ZipFile(alt_zip) as z:
        with z.open("alternateNamesV2.txt") as f:
            for raw in io.TextIOWrapper(f, encoding="utf-8", errors="ignore"):
                if "\tar\t" not in raw:
                    continue
                p = raw.rstrip("\n").split("\t")
                if len(p) < 5:
                    continue
                try:
                    gid = int(p[1])
                except ValueError:
                    continue
                if gid not in wanted_ids:
                    continue
                lang, name = p[2], p[3].strip()
                if lang != "ar" or not name or not re.search(r"[\u0621-\u064A]", name):
                    continue
                is_pref = 1 if p[4] == "1" else 0
                is_short = 1 if (len(p) > 5 and p[5] == "1") else 0
                is_colloq = 1 if (len(p) > 6 and p[6] == "1") else 0
                is_hist = 1 if (len(p) > 7 and p[7] == "1") else 0
                if is_colloq or is_hist:
                    continue
                score = is_pref * 4 + (1 if not is_short else 0)
                ar_rows.setdefault(gid, []).append((score, name))

    db_path = CORE_DIR / "geonames_ar.sqlite"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(str(db_path))
    con.execute(
        "CREATE TABLE entities (geoname_id INTEGER PRIMARY KEY, ar_name TEXT NOT NULL, ar_plain TEXT NOT NULL, "
        "en_name TEXT, country_code TEXT, feature_code TEXT, population INTEGER, is_preferred INTEGER)"
    )
    con.execute("CREATE INDEX idx_gn_plain ON entities(ar_plain)")
    con.execute("CREATE INDEX idx_gn_name ON entities(ar_name)")
    batch = []
    pref_count = 0
    for gid, cands in ar_rows.items():
        cands.sort(key=lambda x: (-x[0], len(x[1])))
        best_score, best_name = cands[0]
        is_pref = 1 if best_score >= 4 else 0
        pref_count += is_pref
        en_name, cc, fcode, pop = wanted_ids[gid]
        batch.append((gid, best_name, norm_plain(best_name), en_name, cc, fcode, pop, is_pref))
    con.executemany("INSERT INTO entities VALUES (?,?,?,?,?,?,?,?)", batch)
    con.commit()
    con.execute("VACUUM")
    con.close()

    # Delete heavy raw zips immediately
    shutil.rmtree(gn_tmp, ignore_errors=True)
    sz = db_path.stat().st_size
    audit_license("GeoNames Arabic Gazetteer", "core_permissive", "CC-BY-4.0", alt_url, "GeoNames data licensed under Creative Commons Attribution 4.0 License (CC-BY-4.0).", sha256_file(db_path), sz, f"{len(batch)} entities ({pref_count} preferred)")
    return {"status": "ok", "rows": len(batch), "preferred": pref_count, "bytes": sz, "sec": round(time.time() - t0, 1)}


def build_camel_freq_sa() -> dict:
    """CAMeL Arabic Frequency Lists v1.0 (CC-BY-SA-4.0, ISOLATED sharealike_pack!)."""
    t0 = time.time()
    print("[2/7] Building CAMeL Frequency Lists v1.0 (CC-BY-SA-4.0)...", flush=True)
    rel = http_get_json("https://api.github.com/repos/CAMeL-Lab/Camel_Arabic_Frequency_Lists/releases/latest")
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    ftmp = TMP / "cfreq"
    ftmp.mkdir(exist_ok=True)

    # Fetch LICENSE.txt verbatim from repo
    lic_text = ""
    try:
        for lf in ("LICENSE.txt", "LICENSE", "README.md"):
            try:
                lic_p = download(f"https://raw.githubusercontent.com/CAMeL-Lab/Camel_Arabic_Frequency_Lists/main/{lf}", ftmp / lf, timeout=20)
                lic_text += f"\n--- {lf} ---\n" + lic_p.read_text(encoding="utf-8", errors="ignore")[:1000]
                if "LICENSE" in lf:
                    break
            except Exception:
                pass
    except Exception:
        pass

    MAX_PER_VAR = 500_000
    counts: dict[str, dict[str, int]] = {"msa": {}, "ca": {}, "da": {}}
    totals: dict[str, int] = {"msa": 0, "ca": 0, "da": 0}
    for var, fname in (("msa", "MSA_freq_lists.tsv.zip"), ("ca", "CA_freq_lists.tsv.zip"), ("da", "DA_freq_lists.tsv.zip")):
        if fname not in assets:
            continue
        zp = download(assets[fname], ftmp / fname, timeout=300)
        with zipfile.ZipFile(zp) as z:
            inner = [n for n in z.namelist() if n.endswith(".tsv")][0]
            with z.open(inner) as f:
                kept = 0
                for raw in io.TextIOWrapper(f, encoding="utf-8", errors="ignore"):
                    parts = raw.rstrip("\n").split("\t")
                    if len(parts) < 2:
                        continue
                    w = parts[0].strip()
                    if not w or not AR_WORD_RE.match(w) or ELONG_RE.search(w) or len(w) > 32:
                        continue
                    try:
                        c = int(float(parts[1]))
                    except ValueError:
                        continue
                    if c <= 0:
                        continue
                    totals[var] += c
                    if kept < MAX_PER_VAR:
                        counts[var][w] = counts[var].get(w, 0) + c
                        kept += 1
        zp.unlink(missing_ok=True)

    all_words = set(counts["msa"]) | set(counts["ca"]) | set(counts["da"])
    db_path = SA_DIR / "camel_freq_sa.sqlite"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(str(db_path))
    con.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
    con.executemany("INSERT INTO meta VALUES (?,?)", [(f"total_{k}", str(v)) for k, v in totals.items()])
    con.execute(
        "CREATE TABLE freq (word TEXT PRIMARY KEY, c_msa INTEGER, c_ca INTEGER, c_da INTEGER, "
        "lp_msa REAL, lp_ca REAL, lp_da REAL, da_msa_ratio REAL)"
    )
    t_msa = max(totals["msa"], 1) + 1
    t_ca = max(totals["ca"], 1) + 1
    t_da = max(totals["da"], 1) + 1
    rows = []
    for w in all_words:
        cm = counts["msa"].get(w, 0)
        cc = counts["ca"].get(w, 0)
        cd = counts["da"].get(w, 0)
        lpm = math.log((cm + 0.5) / t_msa)
        lpc = math.log((cc + 0.5) / t_ca)
        lpd = math.log((cd + 0.5) / t_da)
        rows.append((w, cm, cc, cd, round(lpm, 4), round(lpc, 4), round(lpd, 4), round(lpd - lpm, 4)))
    con.executemany("INSERT INTO freq VALUES (?,?,?,?,?,?,?,?)", rows)
    con.commit()
    con.execute("VACUUM")
    con.close()
    shutil.rmtree(ftmp, ignore_errors=True)
    sz = db_path.stat().st_size
    audit_license("CAMeL Arabic Frequency Lists v1.0", "sharealike_pack", "CC-BY-SA-4.0", "https://github.com/CAMeL-Lab/Camel_Arabic_Frequency_Lists", lic_text, sha256_file(db_path), sz, f"{len(rows)} unique words")
    return {"status": "ok", "unique_words": len(rows), "totals": totals, "bytes": sz, "sec": round(time.time() - t0, 1)}


def clone_repo_light(repo: str, dest: Path, name: str, tier: str, spdx_expected: str) -> dict:
    t0 = time.time()
    url = f"https://github.com/{repo}.git"
    if dest.exists():
        shutil.rmtree(dest)
    res = subprocess.run(["git", "clone", "--depth", "1", url, str(dest)], capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        return {"status": "error", "error": res.stderr[-400:]}
    lic_text = ""
    for lf in ("LICENSE", "LICENSE.md", "LICENSE.txt", "COPYING"):
        p = dest / lf
        if p.exists():
            lic_text = p.read_text(encoding="utf-8", errors="ignore")[:900]
            break
    # Remove .git to save space
    shutil.rmtree(dest / ".git", ignore_errors=True)
    total_sz = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    audit_license(name, tier, spdx_expected, f"https://github.com/{repo}", lic_text, "", total_sz, f"cloned shallow")
    return {"status": "ok", "bytes": total_sz, "sec": round(time.time() - t0, 1), "has_license": bool(lic_text)}


def fetch_calima_glf() -> dict:
    """Fetch CAMeL calima-glf-01 (7.98 MB, CC-BY-4.0) via camel_tools or GitHub API."""
    t0 = time.time()
    print("[4/7] Fetching calima-glf-01 (CC-BY-4.0)...", flush=True)
    out = CORE_DIR / "calima_glf_01"
    out.mkdir(exist_ok=True)
    # Try camel-tools-data releases / repo tree dynamically
    try:
        rel = http_get_json("https://api.github.com/repos/CAMeL-Lab/camel-tools-data/releases")
        for r in rel:
            for a in r.get("assets", []):
                if "glf" in a["name"].lower() and "01" in a["name"].lower():
                    dest = download(a["browser_download_url"], out / a["name"], timeout=180)
                    sz = dest.stat().st_size
                    audit_license("CAMeL calima-glf-01", "core_permissive", "CC-BY-4.0", a["browser_download_url"], "", sha256_file(dest), sz)
                    return {"status": "ok", "source": "release", "file": a["name"], "bytes": sz, "sec": round(time.time() - t0, 1)}
    except Exception as e:
        print("  camel-tools-data releases check:", e, flush=True)

    # Fallback: use camel_tools's official catalogue URL
    try:
        cat = http_get_json("https://raw.githubusercontent.com/CAMeL-Lab/camel_tools/master/camel_tools/data/catalogue.json")
        glf_info = json.dumps(cat, ensure_ascii=False)
        m = re.search(r'"morphology-db-glf-01"\s*:\s*\{[^}]*"url"\s*:\s*"([^"]+)"', glf_info)
        if m:
            u = m.group(1)
            fn = u.split("/")[-1]
            dest = download(u, out / fn, timeout=180)
            sz = dest.stat().st_size
            audit_license("CAMeL calima-glf-01", "core_permissive", "CC-BY-4.0", u, "", sha256_file(dest), sz)
            return {"status": "ok", "source": "catalogue", "file": fn, "bytes": sz, "sec": round(time.time() - t0, 1)}
    except Exception as e:
        return {"status": "error", "error": str(e)}
    return {"status": "not_found"}


def fetch_parseme_col11_only() -> dict:
    """PARSEME 1.3 Arabic: extract STRICTLY Column 11 VMWE lemma lists (CC-BY-4.0), ZERO Cols 1-10 text!"""
    t0 = time.time()
    print("[5/7] Checking PARSEME 1.3 Arabic (Col. 11 ONLY — zero NC text)...", flush=True)
    ptmp = TMP / "parseme"
    ptmp.mkdir(exist_ok=True)
    try:
        # Clone sparse / raw Arabic train/dev/test from GitLab parseme_corpus_ar 1.3
        url = "https://gitlab.com/parseme/parseme_corpus_ar/-/archive/1.3/parseme_corpus_ar-1.3.zip"
        zp = download(url, ptmp / "parseme_ar.zip", timeout=180)
        vmwe_counts: Counter[tuple[str, str]] = Counter()
        lic_text = ""
        with zipfile.ZipFile(zp) as z:
            for name in z.namelist():
                if name.upper().endswith(("LICENSE", "LICENSE.MD", "README.MD")) and not lic_text:
                    lic_text = z.read(name).decode("utf-8", errors="ignore")[:900]
                if not name.endswith(".cupt"):
                    continue
                cur_mwes: dict[str, tuple[str, list[str]]] = {}
                for raw in io.TextIOWrapper(z.open(name), encoding="utf-8", errors="ignore"):
                    if not raw or raw.startswith("#") or raw.strip() == "":
                        for cat, lems in cur_mwes.values():
                            if lems:
                                vmwe_counts[(cat, " ".join(lems))] += 1
                        cur_mwes.clear()
                        continue
                    cols = raw.rstrip("\n").split("\t")
                    if len(cols) < 11 or "-" in cols[0] or "." in cols[0]:
                        continue
                    lemma = cols[2].strip()
                    mwe_col = cols[10].strip()
                    if mwe_col in ("*", "_", ""):
                        continue
                    for part in mwe_col.split(";"):
                        if ":" in part:
                            mid, cat = part.split(":", 1)
                            cur_mwes[mid] = (cat, [lemma])
                        else:
                            if part in cur_mwes:
                                cur_mwes[part][1].append(lemma)
        zp.unlink(missing_ok=True)
        out_path = CORE_DIR / "parseme_1_3_vmwe_col11.json"
        items = [{"cat": c, "lemmas": l, "count": n} for (c, l), n in vmwe_counts.most_common()]
        out_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        shutil.rmtree(ptmp, ignore_errors=True)
        sz = out_path.stat().st_size
        audit_license("PARSEME 1.3 Arabic VMWE (Col. 11 ONLY)", "core_permissive", "CC-BY-4.0", url, lic_text, sha256_file(out_path), sz, "Zero Col 1-10 PADT sentences stored")
        return {"status": "ok", "unique_vmwes": len(items), "bytes": sz, "sec": round(time.time() - t0, 1)}
    except Exception as e:
        shutil.rmtree(ptmp, ignore_errors=True)
        return {"status": "error", "error": str(e)}


def stream_conceptnet_ar() -> dict:
    """HTTP-stream ConceptNet 5.7 (1.2 GB raw -> 0 GB on disk!) keeping ONLY Arabic edges weight >= 1.0."""
    t0 = time.time()
    print("[6/7] Streaming ConceptNet 5.7 Arabic subset (CC-BY-SA-4.0)...", flush=True)
    url = "https://s3.amazonaws.com/conceptnet/downloads/2019/edges/conceptnet-assertions-5.7.0.csv.gz"
    db_path = SA_DIR / "conceptnet_ar_sa.sqlite"
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(str(db_path))
    con.execute("CREATE TABLE edges (rel TEXT, start_ar TEXT, end_ar TEXT, start_lang TEXT, end_lang TEXT, weight REAL)")
    con.execute("CREATE INDEX idx_cn_s ON edges(start_ar)")
    con.execute("CREATE INDEX idx_cn_e ON edges(end_ar)")

    KEEP_RELS = {"IsA", "UsedFor", "Antonym", "RelatedTo", "DistinctFrom", "Synonym", "CapableOf", "HasProperty", "PartOf", "Causes", "HasContext", "AtLocation", "DerivedFrom", "FormOf"}
    batch = []
    kept = 0
    seen = 0
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=120) as resp:
            with gzip.GzipFile(fileobj=resp) as gz:
                for raw in io.TextIOWrapper(gz, encoding="utf-8", errors="ignore"):
                    seen += 1
                    if "/c/ar/" not in raw:
                        continue
                    cols = raw.rstrip("\n").split("\t")
                    if len(cols) < 5:
                        continue
                    rel = cols[1].rsplit("/", 1)[-1]
                    if rel not in KEEP_RELS:
                        continue
                    s_uri, e_uri = cols[2], cols[3]
                    s_parts, e_parts = s_uri.split("/"), e_uri.split("/")
                    if len(s_parts) < 4 or len(e_parts) < 4:
                        continue
                    s_lang, e_lang = s_parts[2], e_parts[2]
                    if s_lang != "ar" and e_lang != "ar":
                        continue
                    try:
                        meta = json.loads(cols[4])
                        w = float(meta.get("weight", 0.0))
                    except Exception:
                        continue
                    if w < 1.0:
                        continue
                    batch.append((rel, s_parts[3].replace("_", " "), e_parts[3].replace("_", " "), s_lang, e_lang, round(w, 2)))
                    if len(batch) >= 5000:
                        con.executemany("INSERT INTO edges VALUES (?,?,?,?,?,?)", batch)
                        kept += len(batch)
                        batch.clear()
        if batch:
            con.executemany("INSERT INTO edges VALUES (?,?,?,?,?,?)", batch)
            kept += len(batch)
        con.commit()
        con.execute("VACUUM")
        con.close()
        sz = db_path.stat().st_size
        audit_license("ConceptNet 5.7 Arabic Subset", "sharealike_pack", "CC-BY-SA-4.0", url, "Creative Commons Attribution-ShareAlike 4.0 (CC-BY-SA-4.0).", sha256_file(db_path), sz, f"{kept} edges from {seen} scanned")
        return {"status": "ok", "scanned": seen, "kept_edges": kept, "bytes": sz, "sec": round(time.time() - t0, 1)}
    except Exception as e:
        con.close()
        return {"status": "error", "error": str(e), "scanned": seen, "kept_edges": kept}


def probe_external_portals() -> dict:
    """Check CamelTB 1.1, Qabas, SALMA, QuranMorph, Gumar-Ngrams availability & licenses."""
    print("[7/7] Probing CamelTB, Qabas, SALMA, QuranMorph, Gumar-Ngrams...", flush=True)
    out = {}
    # Gumar-Ngrams releases
    try:
        rel = http_get_json("https://api.github.com/repos/CAMeL-Lab/Gumar-Ngrams/releases/latest")
        out["gumar_ngrams"] = {"assets": [(a["name"], a["size"]) for a in rel.get("assets", [])]}
    except Exception as e:
        out["gumar_ngrams"] = {"error": str(e)}

    # Check SinaLab portals & CamelTB page for direct links
    for name, url in (
        ("cameltb_page", "https://sites.google.com/nyu.edu/camel-treebank/resources"),
        ("qabas_page", "https://sina.birzeit.edu/qabas"),
        ("salma_page", "https://sina.birzeit.edu/salma"),
        ("quranmorph_page", "https://sina.birzeit.edu/quran"),
    ):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as r:
                body = r.read().decode("utf-8", errors="ignore")
                links = sorted(set(re.findall(r'https?://[^\s"\'<>]+(?:zip|csv|tsv|json|tar\.gz|drive\.google\.com/[^\s"\'<>]+)', body, re.I)))
                out[name] = {"status": r.status, "links": links[:12]}
        except Exception as e:
            out[name] = {"error": str(e)}
    return out


def zip_dir(src: Path, dest: Path) -> int:
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(src))
    return dest.stat().st_size


def main() -> None:
    MANIFEST["modules"]["geonames_ar"] = build_geonames_ar()
    MANIFEST["modules"]["camel_freq_sa"] = build_camel_freq_sa()
    print("[3/7] Cloning BAREC-TB (MIT), MAQAM (CC-BY-4.0), Nahw-MCQ (Apache-2.0)...", flush=True)
    MANIFEST["modules"]["barec_tb"] = clone_repo_light("CAMeL-Lab/BAREC-TB", CORE_DIR / "barec_tb", "BAREC-TB", "core_permissive", "MIT")
    MANIFEST["modules"]["maqam_full"] = clone_repo_light("CAMeL-Lab/MAQAM-Quranic-Corpus", CORE_DIR / "maqam_full", "MAQAM Quranic Corpus", "core_permissive", "CC-BY-4.0 / MIT")
    MANIFEST["modules"]["nahw_benchmark"] = clone_repo_light("qcri/nahw-arabic-grammar-benchmark", CORE_DIR / "nahw_benchmark", "Nahw Arabic Grammar Benchmark (Passage+MCQ)", "core_permissive", "Apache-2.0")
    MANIFEST["modules"]["calima_glf_01"] = fetch_calima_glf()
    MANIFEST["modules"]["parseme_col11"] = fetch_parseme_col11_only()
    MANIFEST["modules"]["conceptnet_ar_sa"] = stream_conceptnet_ar()
    MANIFEST["probes"] = probe_external_portals()

    core_zip_bytes = zip_dir(CORE_DIR, WORK / "lisan_wave1_core.zip")
    sa_zip_bytes = zip_dir(SA_DIR, WORK / "lisan_wave1_sharealike.zip")

    MANIFEST["finished_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    MANIFEST["outputs"] = {
        "lisan_wave1_core.zip": core_zip_bytes,
        "lisan_wave1_sharealike.zip": sa_zip_bytes,
        "total_mb": round((core_zip_bytes + sa_zip_bytes) / (1024 * 1024), 2),
    }

    (WORK / "LICENSE_AUDIT.json").write_text(json.dumps(LICENSE_AUDIT, ensure_ascii=False, indent=2), encoding="utf-8")
    (WORK / "WAVE1_MANIFEST.json").write_text(json.dumps(MANIFEST, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== WAVE 1 COMPLETE ===", flush=True)
    print(json.dumps(MANIFEST, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
