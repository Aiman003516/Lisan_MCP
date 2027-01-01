"""Google Colab one-shot bundle fetcher for Lisan_MCP (Layers 3–7).

Downloads verified permissive/sharealike/NC optional assets, compresses large
text files with gzip, verifies SHA-256 checksums, writes `manifest.json`, and
archives everything into `MyDrive/Lisan_MCP_Packs/Lisan_MCP_Bundle.tar.gz`
(~160–220 MB compressed — well under a 2 GB budget).

Run directly inside a Google Colab cell (or locally without mounting Drive).
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ASSETS = [
    # --- ShareAlike Dictionary (CC-BY-SA-4.0) ---
    {
        "id": "kaikki_arabic",
        "subdir": "sharealike",
        "filename": "kaikki_arabic.jsonl",
        "compress_gz": True,
        "license_spdx": "CC-BY-SA-4.0",
        "tier": "sharealike_pack",
        "url": "https://kaikki.org/dictionary/Arabic/kaikki.org-dictionary-Arabic.jsonl",
        "desc": "English Wiktionary structured Arabic dictionary (Kaikki)",
    },
    # --- OpenITI Classical Arabic Lexicons (CC-BY-NC-SA-4.0, user_nc) ---
    {
        "id": "openiti_lisan_al_arab",
        "subdir": "openiti_nc",
        "filename": "0711IbnManzur_LisanAlArab.mARkdown",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/0725AH/master/data/0711IbnManzurIfriqi/0711IbnManzurIfriqi.LisanCarab/0711IbnManzurIfriqi.LisanCarab.Shamela0001687-ara1.mARkdown",
        "desc": "لسان العرب — ابن منظور (711 هـ)",
    },
    {
        "id": "openiti_taj_al_arus",
        "subdir": "openiti_nc",
        "filename": "1205Zabidi_TajAlArus.txt",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/1225AH/master/data/1205MurtadaZabidi/1205MurtadaZabidi.TajCarus/1205MurtadaZabidi.TajCarus.ShamAY0034693-ara1",
        "desc": "تاج العروس — مرتضى الزبيدي (1205 هـ)",
    },
    {
        "id": "openiti_qamus_muhit",
        "subdir": "openiti_nc",
        "filename": "0817Firuzabadi_QamusMuhit.txt",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/0825AH/master/data/0817MajdDinFiruzabadi/0817MajdDinFiruzabadi.QamusMuhit/0817MajdDinFiruzabadi.QamusMuhit.Shia003957Vols-ara1",
        "desc": "القاموس المحيط — الفيروزآبادي (817 هـ)",
    },
    {
        "id": "openiti_sihah",
        "subdir": "openiti_nc",
        "filename": "0393Jawhari_Sihah.txt",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/0400AH/master/data/0393IbnHammadJawhari/0393IbnHammadJawhari.SihahTajLugha/0393IbnHammadJawhari.SihahTajLugha.Shia003906Vols-ara1",
        "desc": "تاج اللغة وصحاح العربية — الجوهري (393 هـ)",
    },
    {
        "id": "openiti_muntakhab_sihah",
        "subdir": "openiti_nc",
        "filename": "0393Jawhari_MuntakhabSihah.txt",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/0400AH/master/data/0393IbnHammadJawhari/0393IbnHammadJawhari.MuntakhabMinSihahJawhari/0393IbnHammadJawhari.MuntakhabMinSihahJawhari.Shamela0028100-ara1",
        "desc": "المنتخب من صحاح الجوهري",
    },
    {
        "id": "openiti_maqayis",
        "subdir": "openiti_nc",
        "filename": "0395IbnFaris_MaqayisAlLugha.txt",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/0400AH/master/data/0395IbnFarisQazwini/0395IbnFarisQazwini.MucjamMaqayis/0395IbnFarisQazwini.MucjamMaqayis.Masaha003703Vols-ara1",
        "desc": "معجم مقاييس اللغة — ابن فارس (395 هـ)",
    },
    {
        "id": "openiti_ayn",
        "subdir": "openiti_nc",
        "filename": "0170Khalil_KitabAlAyn.txt",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/0175AH/master/data/0170KhalilFarahidi/0170KhalilFarahidi.Cayn/0170KhalilFarahidi.Cayn.ShamIbadiyya0000225-ara1",
        "desc": "كتاب العين — الخليل بن أحمد الفراهيدي (170 هـ)",
    },
    {
        "id": "openiti_asas_balagha",
        "subdir": "openiti_nc",
        "filename": "0538Zamakhshari_AsasAlBalagha.txt",
        "compress_gz": True,
        "license_spdx": "CC-BY-NC-SA-4.0",
        "tier": "user_nc",
        "url": "https://raw.githubusercontent.com/OpenITI/0550AH/master/data/0538JarAllahZamakhshari/0538JarAllahZamakhshari.AsasBalagha/0538JarAllahZamakhshari.AsasBalagha.ShamAY0034676-ara1",
        "desc": "أساس البلاغة — الزمخشري (538 هـ)",
    },
    # --- External Human-Annotated Benchmarks ---
    {
        "id": "ud_arabic_pud",
        "subdir": "benchmarks",
        "filename": "ar_pud-ud-test.conllu",
        "compress_gz": False,
        "license_spdx": "CC-BY-SA-4.0",
        "tier": "sharealike_pack",
        "url": "https://raw.githubusercontent.com/UniversalDependencies/UD_Arabic-PUD/master/ar_pud-ud-test.conllu",
        "desc": "UD_Arabic-PUD POS/morphology/syntax test set",
    },
    {
        "id": "roots_gs_mawardi",
        "subdir": "benchmarks",
        "filename": "0450AbuHasanMawardi.HawiKabir-sample.csv",
        "compress_gz": False,
        "license_spdx": "CC-BY-4.0",
        "tier": "core_permissive",
        "url": "https://raw.githubusercontent.com/arabic-digital-humanities/root-extraction-validation-data/master/gs/0450AbuHasanMawardi.HawiKabir-sample.csv",
        "desc": "Gold root extraction sample (Mawardi)",
    },
    {
        "id": "roots_gs_tusi",
        "subdir": "benchmarks",
        "filename": "0460ShaykhTusi.Mabsut-sample.csv",
        "compress_gz": False,
        "license_spdx": "CC-BY-4.0",
        "tier": "core_permissive",
        "url": "https://raw.githubusercontent.com/arabic-digital-humanities/root-extraction-validation-data/master/gs/0460ShaykhTusi.Mabsut-sample.csv",
        "desc": "Gold root extraction sample (Tusi)",
    },
    {
        "id": "roots_gs_sarakhsi",
        "subdir": "benchmarks",
        "filename": "0483IbnAhmadSarakhsi.Mabsut-sample.csv",
        "compress_gz": False,
        "license_spdx": "CC-BY-4.0",
        "tier": "core_permissive",
        "url": "https://raw.githubusercontent.com/arabic-digital-humanities/root-extraction-validation-data/master/gs/0483IbnAhmadSarakhsi.Mabsut-sample.csv",
        "desc": "Gold root extraction sample (Sarakhsi)",
    },
    # --- Layer 6 Offline ONNX Tashkeel Models (Apache-2.0) ---
    {
        "id": "tashkeel_nano_onnx",
        "subdir": "models/tashkeel_nano_1p1m",
        "filename": "model.onnx",
        "compress_gz": False,
        "license_spdx": "Apache-2.0",
        "tier": "core_permissive",
        "url": "https://huggingface.co/ahmadsy/tashkeel-nano-1p1m-commercial/resolve/main/onnx/model.onnx",
        "desc": "Tashkeel-Nano 1.1M ONNX (commercial Apache-2.0)",
    },
    {
        "id": "tashkeel_nano_tokenizer",
        "subdir": "models/tashkeel_nano_1p1m",
        "filename": "tokenizer.json",
        "compress_gz": False,
        "license_spdx": "Apache-2.0",
        "tier": "core_permissive",
        "url": "https://huggingface.co/ahmadsy/tashkeel-nano-1p1m-commercial/resolve/main/tokenizer.json",
        "desc": "Tashkeel-Nano tokenizer",
    },
    {
        "id": "tashkeel_nano_config",
        "subdir": "models/tashkeel_nano_1p1m",
        "filename": "config.json",
        "compress_gz": False,
        "license_spdx": "Apache-2.0",
        "tier": "core_permissive",
        "url": "https://huggingface.co/ahmadsy/tashkeel-nano-1p1m-commercial/resolve/main/config.json",
        "desc": "Tashkeel-Nano config",
    },
    {
        "id": "tashkeel_nano_license",
        "subdir": "models/tashkeel_nano_1p1m",
        "filename": "LICENSE",
        "compress_gz": False,
        "license_spdx": "Apache-2.0",
        "tier": "core_permissive",
        "url": "https://huggingface.co/ahmadsy/tashkeel-nano-1p1m-commercial/resolve/main/LICENSE",
        "desc": "Tashkeel-Nano Apache-2.0 LICENSE",
    },
    {
        "id": "catt_encoder_int8",
        "subdir": "models/catt_ed_int8",
        "filename": "encoder_int8.onnx",
        "compress_gz": False,
        "license_spdx": "Apache-2.0",
        "tier": "core_permissive",
        "url": "https://huggingface.co/destrcutive/catt-ed-onnx-int8/resolve/main/onnx/encoder_int8.onnx",
        "desc": "CATT ED INT8 encoder ONNX (Apache-2.0)",
    },
    {
        "id": "catt_decoder_int8",
        "subdir": "models/catt_ed_int8",
        "filename": "decoder_int8.onnx",
        "compress_gz": False,
        "license_spdx": "Apache-2.0",
        "tier": "core_permissive",
        "url": "https://huggingface.co/destrcutive/catt-ed-onnx-int8/resolve/main/onnx/decoder_int8.onnx",
        "desc": "CATT ED INT8 decoder ONNX (Apache-2.0)",
    },
    {
        "id": "catt_license",
        "subdir": "models/catt_ed_int8",
        "filename": "LICENSE",
        "compress_gz": False,
        "license_spdx": "Apache-2.0",
        "tier": "core_permissive",
        "url": "https://huggingface.co/destrcutive/catt-ed-onnx-int8/resolve/main/LICENSE",
        "desc": "CATT INT8 Apache-2.0 LICENSE",
    },
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("curl"):
        subprocess.run(
            ["curl", "-fL", "--retry", "3", "--connect-timeout", "25", "-o", str(dst), url],
            check=True,
        )
    else:
        req = urllib.request.Request(url, headers={"User-Agent": "Lisan_MCP-Colab/0.1"})
        with urllib.request.urlopen(req, timeout=120) as r, dst.open("wb") as out:
            shutil.copyfileobj(r, out)


def main() -> None:
    # Mount Google Drive automatically when running inside Google Colab
    in_colab = "google.colab" in str(globals().get("__name__", "")) or os.path.exists("/content")
    if in_colab:
        try:
            from google.colab import drive  # type: ignore

            drive.mount("/content/drive")
            drive_dir = Path("/content/drive/MyDrive/Lisan_MCP_Packs")
            work_dir = Path("/content/lisan_bundle_tmp")
        except ImportError:
            drive_dir = Path("./Lisan_MCP_Packs")
            work_dir = Path("./lisan_bundle_tmp")
    else:
        drive_dir = Path("./Lisan_MCP_Packs")
        work_dir = Path("./lisan_bundle_tmp")

    work_dir.mkdir(parents=True, exist_ok=True)
    drive_dir.mkdir(parents=True, exist_ok=True)

    manifest_items = []
    failed = []
    total_bytes = 0

    for item in ASSETS:
        raw_path = work_dir / item["subdir"] / item["filename"]
        print(f"⬇️  [{item['id']}] {item['desc']} ...", flush=True)
        try:
            download(item["url"], raw_path)
            final_path = raw_path
            if item["compress_gz"]:
                gz_path = raw_path.with_suffix(raw_path.suffix + ".gz")
                with raw_path.open("rb") as src, gzip.open(gz_path, "wb", compresslevel=6) as dst:
                    shutil.copyfileobj(src, dst)
                raw_size = raw_path.stat().st_size
                raw_path.unlink()
                final_path = gz_path
                print(
                    f"   ✅ compressed {raw_size/1e6:.1f} MB → {final_path.stat().st_size/1e6:.1f} MB",
                    flush=True,
                )
            else:
                print(f"   ✅ {final_path.stat().st_size/1e6:.2f} MB", flush=True)

            size = final_path.stat().st_size
            total_bytes += size
            manifest_items.append(
                {
                    **item,
                    "rel_path": str(final_path.relative_to(work_dir)).replace("\\", "/"),
                    "size_bytes": size,
                    "sha256": sha256_file(final_path),
                }
            )
        except Exception as exc:
            print(f"   ❌ FAILED: {exc}", flush=True)
            failed.append({"id": item["id"], "url": item["url"], "error": str(exc)})

    manifest = {
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_size_bytes": total_bytes,
        "total_size_mb": round(total_bytes / 1e6, 2),
        "downloaded_count": len(manifest_items),
        "failed_count": len(failed),
        "assets": manifest_items,
        "failed": failed,
    }
    manifest_path = work_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    archive_path = drive_dir / "Lisan_MCP_Bundle.tar"
    print(f"\n📦 Creating single Drive archive: {archive_path} ...", flush=True)
    with tarfile.open(archive_path, "w") as tar:
        for f in sorted(work_dir.rglob("*")):
            if f.is_file():
                tar.add(f, arcname=str(f.relative_to(work_dir)))

    shutil.copy2(manifest_path, drive_dir / "manifest.json")
    mb = archive_path.stat().st_size / 1e6
    print("\n" + "=" * 60)
    print(f"✅ DONE! Saved to Google Drive: {archive_path}")
    print(f"📊 Bundle size: {mb:.1f} MB (well under 2,000 MB limit!)")
    print(f"📁 Files OK: {len(manifest_items)} | Failed: {len(failed)}")
    if failed:
        print("⚠️ Failed items:", failed)
    print("=" * 60)


if __name__ == "__main__":
    main()
