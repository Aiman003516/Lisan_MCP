"""Lisan_MCP — Brain A + Brain B v2: FULL-DATA, 9-HEAD, GOLD-SUPERVISED TRAINING
& INTENSIVE EXTERNAL BENCHMARKING ON KAGGLE GPU.

Zero NC/GPL/LDC training data! Strictly skips `maqam_full/db/calima-msa-r13.db` (GPL-2.0)!
Training corpora (~213K real tokens, ALL MIT / CC-BY-4.0):
  1. BAREC-TB train (`barec_tb/data/benchmark/train/barectb.conllx`, MIT, ~143K lines)
  2. MAQAM Q_Train_imlaay (`maqam_full/data/Q_Train_imlaay.csv`, MIT/CC-BY-4.0, ~70K tokens)
Dev tuning:
  - BAREC-TB gold Dev (`Dev.conllx`, ~43K lines) + MAQAM `Q_Tune_imlaay.csv` (~1.5K tokens)
STRICT Held-Out Gold Benchmarks (ZERO leakage):
  1. BAREC-TB Gold Test (`Test.conllx`, ~44K lines — modern MSA)
  2. MAQAM Gold Test (`MAQAM_Gold_data.csv`, ~5.6K expert tokens — Classical/Quranic)
  3. UD_Arabic-PUD (`ar_pud-ud-test.conllu`, external news MSA — CC-BY-SA-4.0, eval-ONLY!)

9 Morphosyntactic Heads predicted jointly over unsegmented Arabic surface words:
  pos, cas (الإعراب), mod (الحالة الفعلية), asp (الزمن), vox (البناء),
  gen (الجنس), num (العدد), stt (التعريف/الإضافة), per (الشخص)

Compares 5 systems head-by-head (Accuracy, Macro-F1, Active-only Case/Mood Acc, Latency, Size):
  - Brain A v2 (Multi-head Rust-ready Averaged Perceptron + Viterbi on pos/cas/mod)
  - Brain B Mini v2 (asafaya/bert-mini-arabic INT8 ONNX, ~12 MB, MIT)
  - Brain B Medium v2 (asafaya/bert-medium-arabic INT8 ONNX, ~44 MB, MIT)
  - Ensemble A + Mini (agreement precision & disagreement review rate)
  - Ensemble A + Medium (agreement precision & disagreement review rate)
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import random
import re
import struct
import subprocess
import sys
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

subprocess.run(
    [sys.executable, "-m", "pip", "-q", "install", "onnx", "onnxruntime", "onnxscript", "scikit-learn"],
    check=False,
)

import numpy as np
import onnxruntime as ort
import torch
import torch.nn as nn
import torch.nn.functional as F
from sklearn.metrics import f1_score
from torch.utils.data import DataLoader, Dataset
from transformers import AutoConfig, AutoModel, AutoTokenizer, get_linear_schedule_with_warmup

WORK = Path("/kaggle/working")
TMP = Path("/kaggle/tmp/lisan_v2")
DATA_DIR = TMP / "data"
OUT_DIR = TMP / "out"
for d in (TMP, DATA_DIR, OUT_DIR):
    d.mkdir(parents=True, exist_ok=True)

SEED = 42
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)

HEADS = ["pos", "cas", "mod", "asp", "vox", "gen", "num", "stt", "per"]
# Core syntactic heads trained in Brain A statistical Viterbi tagger (keeps binary tiny & blazing fast!)
BRAIN_A_HEADS = ["pos", "cas", "mod", "asp", "stt"]
STUDENTS = [
    ("mini", "asafaya/bert-mini-arabic", 8, 3e-4, 32),
    ("medium", "asafaya/bert-medium-arabic", 7, 1.5e-4, 24),
]

TASHKEEL_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
AR_RE = re.compile(r"[\u0621-\u064A]")


def norm_plain(s: str) -> str:
    return TASHKEEL_RE.sub("", s).strip()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_wave1_safe() -> None:
    zips = list(Path("/kaggle/input").rglob("lisan_wave1_core.zip"))
    if not zips:
        raise FileNotFoundError("lisan_wave1_core.zip not found in /kaggle/input!")
    with zipfile.ZipFile(zips[0]) as z:
        for info in z.infolist():
            # STRICT GPL HYGIENE: never extract calima-msa-r13.db!
            if "calima-msa-r13" in info.filename.lower():
                continue
            if info.filename.startswith(("barec_tb/data/", "maqam_full/data/")):
                z.extract(info, DATA_DIR)
    print("Safely extracted BAREC-TB + MAQAM data (skipped GPL calima-msa-r13.db).", flush=True)


def parse_feats(feat_str: str) -> dict[str, str]:
    out = {}
    for kv in feat_str.split("|"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def rejoin_barec_tokens(raw_toks: list[tuple[str, dict[str, str]]]) -> tuple[list[str], list[dict[str, str]]]:
    """Rejoin segmented BAREC clitics (e.g. `ب+` + `الفرد` -> `بالفرد`) keeping baseword morph tags!"""
    words: list[str] = []
    tags: list[dict[str, str]] = []
    pre_buf = ""
    for tok, feats in raw_toks:
        ttype = feats.get("token_type", "baseword")
        if tok.endswith("+") and (ttype.startswith("prc") or len(tok) <= 3):
            pre_buf += tok[:-1]
            continue
        if tok.startswith("+") and words:
            words[-1] = words[-1] + tok[1:]
            continue
        surf = pre_buf + tok
        pre_buf = ""
        row = {h: (feats.get(h, "na") or "na") for h in HEADS}
        # Normalize minor casing/empty tags
        for h in HEADS:
            if row[h] in ("_", "", "-", "0"):
                row[h] = "na"
        words.append(surf)
        tags.append(row)
    if pre_buf and words:
        words[-1] = pre_buf + words[-1]
    return words, tags


def load_barec_conllx(path: Path) -> list[tuple[list[str], list[dict[str, str]]]]:
    sents = []
    cur: list[tuple[str, dict[str, str]]] = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line:
            if cur:
                w, t = rejoin_barec_tokens(cur)
                if 2 <= len(w) <= 80:
                    # Chunk ultra-long passages cleanly at 64 words
                    for start in range(0, len(w), 64):
                        if len(w[start : start + 64]) >= 2:
                            sents.append((w[start : start + 64], t[start : start + 64]))
                cur = []
            continue
        if line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) >= 6 and cols[0].isdigit():
            cur.append((cols[1].strip(), parse_feats(cols[5])))
    if cur:
        w, t = rejoin_barec_tokens(cur)
        if 2 <= len(w) <= 80:
            sents.append((w[:64], t[:64]))
    return sents


def load_maqam_csv(path: Path) -> list[tuple[list[str], list[dict[str, str]]]]:
    verses: dict[str, tuple[list[str], list[dict[str, str]]]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for r in reader:
            vid = (r.get("sentence_index") or f"{r.get('surah_index')}:{r.get('verse_index')}").strip()
            word = (r.get("word") or "").strip()
            if not vid or not word:
                continue
            row = {}
            for h in HEADS:
                val = (r.get(h) or "na").strip()
                if val in ("_", "", "-", "0"):
                    val = "na"
                row[h] = val
            if vid not in verses:
                verses[vid] = ([], [])
            verses[vid][0].append(word)
            verses[vid][1].append(row)
    out = []
    for w, t in verses.values():
        if len(w) >= 2:
            for start in range(0, len(w), 64):
                if len(w[start : start + 64]) >= 2:
                    out.append((w[start : start + 64], t[start : start + 64]))
    return out


def fetch_and_load_ud_pud() -> list[tuple[list[str], list[dict[str, str]]]]:
    """Fetch external human-annotated UD_Arabic-PUD strictly for ZERO-LEAKAGE eval!"""
    pud_path = TMP / "ar_pud-ud-test.conllu"
    url = "https://raw.githubusercontent.com/UniversalDependencies/UD_Arabic-PUD/master/ar_pud-ud-test.conllu"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LisanMCP-Eval/2.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            pud_path.write_bytes(r.read())
    except Exception as e:
        print("UD_Arabic-PUD fetch failed:", e, flush=True)
        return []

    UD_TO_POS_GROUP = {
        "NOUN": "noun", "PROPN": "noun_prop", "ADJ": "adj", "VERB": "verb",
        "AUX": "verb", "ADP": "prep", "PRON": "pron", "DET": "part_det",
        "CCONJ": "conj", "SCONJ": "conj_sub", "PART": "part", "ADV": "adv",
        "NUM": "digit", "PUNCT": "punc", "INTJ": "interj", "X": "abbrev", "SYM": "punc",
    }
    CASE_MAP = {"Nom": "n", "Acc": "a", "Gen": "g"}
    MOOD_MAP = {"Ind": "i", "Sub": "s", "Jus": "j", "Imp": "i"}
    GEN_MAP = {"Masc": "m", "Fem": "f"}
    NUM_MAP = {"Sing": "s", "Dual": "d", "Plur": "p"}
    DEF_MAP = {"Def": "d", "Ind": "i", "Cons": "c"}
    VOX_MAP = {"Act": "a", "Pass": "p"}

    sents = []
    cur_surf: list[tuple[str, range | None]] = []
    sub_rows: dict[int, dict[str, str]] = {}
    multi_ranges: list[tuple[int, int, str]] = []

    def flush():
        if not sub_rows:
            return
        # Map surface word (skipping pure proclitic sub-tokens -> attach to head/content sub-token)
        consumed = set()
        w_out, t_out = [], []
        for s_start, s_end, surf in multi_ranges:
            for k in range(s_start, s_end + 1):
                consumed.add(k)
            # Pick main content sub-token (skip ADP/CCONJ/PART prefix if noun/verb exists)
            cands = [sub_rows[k] for k in range(s_start, s_end + 1) if k in sub_rows]
            main = next((c for c in cands if c["_upos"] not in ("ADP", "CCONJ", "SCONJ", "PART")), cands[0] if cands else None)
            if main:
                w_out.append(surf)
                t_out.append({h: main[h] for h in HEADS})
        # Wait: preserve sentence word order!
        ordered = []
        used_m = set()
        for idx in sorted(sub_rows):
            m = next(((a, b, sf) for (a, b, sf) in multi_ranges if a <= idx <= b), None)
            if m:
                if m[0] in used_m:
                    continue
                used_m.add(m[0])
                cands = [sub_rows[k] for k in range(m[0], m[1] + 1) if k in sub_rows]
                main = next((c for c in cands if c["_upos"] not in ("ADP", "CCONJ", "SCONJ", "PART")), cands[0])
                ordered.append((m[2], {h: main[h] for h in HEADS}))
            else:
                r = sub_rows[idx]
                ordered.append((r["_form"], {h: r[h] for h in HEADS}))
        if len(ordered) >= 2:
            sents.append(([x[0] for x in ordered[:64]], [x[1] for x in ordered[:64]]))

    for raw in pud_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line:
            flush()
            sub_rows.clear()
            multi_ranges.clear()
            continue
        if line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 6:
            continue
        tid = cols[0]
        if "-" in tid:
            a, b = tid.split("-", 1)
            if a.isdigit() and b.isdigit():
                multi_ranges.append((int(a), int(b), cols[1]))
            continue
        if not tid.isdigit():
            continue
        upos = cols[3]
        uf = parse_feats(cols[5]) if cols[5] != "_" else {}
        sub_rows[int(tid)] = {
            "_form": cols[1],
            "_upos": upos,
            "pos": UD_TO_POS_GROUP.get(upos, "na"),
            "cas": CASE_MAP.get(uf.get("Case", ""), "na"),
            "mod": MOOD_MAP.get(uf.get("Mood", ""), "na"),
            "asp": "p" if uf.get("Tense") == "Past" else ("i" if uf.get("Tense") == "Pres" else ("c" if uf.get("Mood") == "Imp" else "na")),
            "vox": VOX_MAP.get(uf.get("Voice", ""), "na"),
            "gen": GEN_MAP.get(uf.get("Gender", ""), "na"),
            "num": NUM_MAP.get(uf.get("Number", ""), "na"),
            "stt": DEF_MAP.get(uf.get("Definite", ""), "na"),
            "per": uf.get("Person", "na") if uf.get("Person") in ("1", "2", "3") else "na",
        }
    flush()
    print(f"UD_Arabic-PUD loaded for ZERO-LEAKAGE eval: {len(sents)} sentences", flush=True)
    return sents


def coarse_pos_bucket(tag: str) -> str:
    """Coarse cross-schema POS alignment for honest UD_Arabic-PUD evaluation."""
    if tag in ("noun", "noun_num", "noun_quant"):
        return "NOUN"
    if tag == "noun_prop":
        return "PROPN"
    if tag in ("adj", "adj_comp", "adj_num"):
        return "ADJ"
    if tag in ("verb", "verb_pseudo"):
        return "VERB"
    if tag == "prep":
        return "ADP"
    if tag.startswith("pron"):
        return "PRON"
    if tag.startswith("conj"):
        return "CONJ"
    if tag.startswith("part") or tag == "neg_part":
        return "PART"
    if tag.startswith("adv"):
        return "ADV"
    if tag == "digit":
        return "NUM"
    if tag == "punc":
        return "PUNCT"
    return "OTHER"


# ===================== BRAIN A v2: Multi-Head Averaged Perceptron + Viterbi =====================

class PerceptronViterbiHead:
    def __init__(self, head_name: str, num_labels: int):
        self.head_name = head_name
        self.L = num_labels
        self.weights: dict[str, dict[int, float]] = {}
        self.totals: dict[str, dict[int, float]] = {}
        self.tstamps: dict[str, dict[int, int]] = {}
        self.trans = np.zeros((num_labels + 1, num_labels), dtype=np.float32)
        self.trans_t = np.zeros((num_labels + 1, num_labels), dtype=np.float32)
        self.trans_ts = np.zeros((num_labels + 1, num_labels), dtype=np.int32)
        self.step = 0

    @staticmethod
    def features(plain: list[str], i: int) -> list[str]:
        w = plain[i]
        p1 = plain[i - 1] if i > 0 else "<BOS>"
        p2 = plain[i - 2] if i > 1 else "<BOS2>"
        n1 = plain[i + 1] if i + 1 < len(plain) else "<EOS>"
        n2 = plain[i + 2] if i + 2 < len(plain) else "<EOS2>"
        return [
            f"w={w}", f"p1={p1}", f"p2={p2}", f"n1={n1}", f"n2={n2}",
            f"p1w={p1}|{w}", f"wn1={w}|{n1}",
            f"pre1={w[:1]}", f"pre2={w[:2]}", f"pre3={w[:3]}",
            f"suf1={w[-1:]}", f"suf2={w[-2:]}", f"suf3={w[-3:]}",
            f"al={1 if w.startswith('ال') else 0}",
            f"p1suf2={p1[-2:]}", f"n1pre2={n1[:2]}",
            f"len={min(len(w), 10)}",
        ]

    def _emit(self, feats: list[str]) -> np.ndarray:
        s = np.zeros(self.L, dtype=np.float32)
        for ft in feats:
            d = self.weights.get(ft)
            if d:
                for c, v in d.items():
                    s[c] += v
        return s

    def _upd(self, ft: str, g: int, p: int) -> None:
        wd = self.weights.setdefault(ft, {})
        td = self.totals.setdefault(ft, {})
        tsd = self.tstamps.setdefault(ft, {})
        for c, delta in ((g, 1.0), (p, -1.0)):
            old = wd.get(c, 0.0)
            td[c] = td.get(c, 0.0) + (self.step - tsd.get(c, 0)) * old
            tsd[c] = self.step
            wd[c] = old + delta

    def predict(self, words: list[str]) -> list[int]:
        plain = [norm_plain(x) for x in words]
        n = len(plain)
        if n == 0:
            return []
        L = self.L
        dp = np.full((n, L), -1e9, dtype=np.float32)
        bp = np.zeros((n, L), dtype=np.int32)
        dp[0] = self._emit(self.features(plain, 0)) + self.trans[L]
        for i in range(1, n):
            scores = dp[i - 1][:, None] + self.trans[:L]
            bp[i] = np.argmax(scores, axis=0)
            dp[i] = scores[bp[i], np.arange(L)] + self._emit(self.features(plain, i))
        path = [0] * n
        path[-1] = int(np.argmax(dp[-1]))
        for i in range(n - 2, -1, -1):
            path[i] = int(bp[i + 1, path[i + 1]])
        return path

    def train(self, sents: list[list[str]], tags: list[list[int]], epochs: int = 4) -> None:
        idxs = list(range(len(sents)))
        L = self.L
        for ep in range(epochs):
            random.shuffle(idxs)
            corr = tot = 0
            for idx in idxs:
                words, gold = sents[idx], tags[idx]
                plain = [norm_plain(x) for x in words]
                self.step += 1
                pred = self.predict(words)
                for i, (g, p) in enumerate(zip(gold, pred)):
                    tot += 1
                    if g == p:
                        corr += 1
                        continue
                    for ft in self.features(plain, i):
                        self._upd(ft, g, p)
                    pg = gold[i - 1] if i > 0 else L
                    pp = pred[i - 1] if i > 0 else L
                    self.trans_t[pg, g] += (self.step - self.trans_ts[pg, g]) * self.trans[pg, g]
                    self.trans_ts[pg, g] = self.step
                    self.trans[pg, g] += 1.0
                    self.trans_t[pp, p] += (self.step - self.trans_ts[pp, p]) * self.trans[pp, p]
                    self.trans_ts[pp, p] = self.step
                    self.trans[pp, p] -= 1.0
            print(f"  [Brain A:{self.head_name}] ep {ep+1}/{epochs} acc={corr/max(tot,1):.4f} feats={len(self.weights):,}", flush=True)
        # Average & prune
        denom = float(max(self.step, 1))
        pruned: dict[str, dict[int, float]] = {}
        for ft, wd in self.weights.items():
            td = self.totals[ft]
            tsd = self.tstamps[ft]
            new_d = {}
            for c, val in wd.items():
                avg = (td.get(c, 0.0) + (self.step - tsd.get(c, 0)) * val) / denom
                if abs(avg) >= 0.04:
                    new_d[c] = avg
            if new_d:
                pruned[ft] = new_d
        self.weights = pruned
        self.totals.clear()
        self.tstamps.clear()
        self.trans = (self.trans_t + (self.step - self.trans_ts) * self.trans) / denom

    def save_bin(self, path: Path, id2label: dict[int, str]) -> int:
        with path.open("wb") as f:
            f.write(b"LSBA")
            f.write(struct.pack("<III", 2, self.L, len(self.weights)))
            meta = json.dumps({"head": self.head_name, "id2label": id2label}, ensure_ascii=False).encode("utf-8")
            f.write(struct.pack("<I", len(meta)))
            f.write(meta)
            f.write(self.trans.astype(np.float16).tobytes())
            for ft, wd in self.weights.items():
                fb = ft.encode("utf-8")
                nz = [(c, int(max(-32767, min(32767, round(v * 1000.0))))) for c, v in wd.items()]
                if not nz or len(fb) > 65000 or len(nz) > 255:
                    continue
                f.write(struct.pack("<HB", len(fb), len(nz)))
                f.write(fb)
                for c, qv in nz:
                    f.write(struct.pack("<Bh", c, qv))
        return path.stat().st_size


# ===================== BRAIN B v2: Multi-Head Transformer -> INT8 ONNX =====================

class MultiHeadMorphTagger(nn.Module):
    def __init__(self, backbone_id: str, head_dims: dict[str, int], dropout: float = 0.1):
        super().__init__()
        self.encoder = AutoModel.from_pretrained(backbone_id)
        hdim = self.encoder.config.hidden_size
        self.drop = nn.Dropout(dropout)
        self.head_names = list(head_dims.keys())
        self.heads = nn.ModuleList([nn.Linear(hdim, head_dims[h]) for h in self.head_names])

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor):
        x = self.drop(self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state)
        return tuple(head(x) for head in self.heads)


class MultiHeadDataset(Dataset):
    def __init__(self, items, tokenizer, label2ids: dict[str, dict[str, int]], max_len: int = 128):
        self.rows = []
        for words, tag_dicts in items:
            enc = tokenizer(words, is_split_into_words=True, truncation=True, max_length=max_len)
            wids = enc.word_ids()
            lab_lists = {h: [] for h in HEADS}
            seen = set()
            for wid in wids:
                if wid is None or wid in seen or wid >= len(tag_dicts):
                    for h in HEADS:
                        lab_lists[h].append(-100)
                else:
                    seen.add(wid)
                    td = tag_dicts[wid]
                    for h in HEADS:
                        lab_lists[h].append(label2ids[h].get(td[h], label2ids[h].get("na", 0)))
            self.rows.append((enc["input_ids"], enc["attention_mask"], lab_lists))

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        return self.rows[i]


def make_mh_collate(pad_id: int):
    def collate(batch):
        ml = max(len(x[0]) for x in batch)
        B = len(batch)
        ids = torch.full((B, ml), pad_id, dtype=torch.long)
        mask = torch.zeros((B, ml), dtype=torch.long)
        labs = {h: torch.full((B, ml), -100, dtype=torch.long) for h in HEADS}
        for b, (ii, mm, ll) in enumerate(batch):
            L = len(ii)
            ids[b, :L] = torch.tensor(ii)
            mask[b, :L] = torch.tensor(mm)
            for h in HEADS:
                labs[h][b, :L] = torch.tensor(ll[h])
        return ids, mask, labs
    return collate


def compute_head_metrics(gold_rows: list[list[dict[str, str]]], pred_rows: list[list[dict[str, str]]], ud_mode: bool = False) -> dict:
    out = {}
    for h in HEADS:
        g_all, p_all = [], []
        g_act, p_act = [], []
        for gr, pr in zip(gold_rows, pred_rows):
            for gd, pd in zip(gr, pr):
                gv, pv = gd[h], pd[h]
                if ud_mode and h == "pos":
                    gv = coarse_pos_bucket(gv)
                    pv = coarse_pos_bucket(pv)
                if ud_mode and gv == "na":
                    continue
                g_all.append(gv)
                p_all.append(pv)
                if gv != "na":
                    g_act.append(gv)
                    p_act.append(pv)
        if not g_all:
            continue
        acc = sum(a == b for a, b in zip(g_all, p_all)) / len(g_all)
        entry = {"acc": round(acc, 4), "n": len(g_all)}
        if not ud_mode:
            entry["macro_f1"] = round(float(f1_score(g_all, p_all, average="macro", zero_division=0)), 4)
        if g_act:
            entry["active_acc"] = round(sum(a == b for a, b in zip(g_act, p_act)) / len(g_act), 4)
            entry["active_n"] = len(g_act)
        out[h] = entry
    return out


def eval_onnx_cpu(int8_path: Path, tok, items, id2labels: dict[str, dict[int, str]]):
    sess = ort.InferenceSession(str(int8_path), providers=["CPUExecutionProvider"])
    t0 = time.time()
    preds_all: list[list[dict[str, str]]] = []
    for words, gold in items:
        enc = tok(words, is_split_into_words=True, truncation=True, max_length=128, return_tensors="np")
        wids = enc.word_ids()
        outs = sess.run(None, {"input_ids": enc["input_ids"].astype(np.int64), "attention_mask": enc["attention_mask"].astype(np.int64)})
        seen = set()
        sp: list[dict[str, str]] = []
        for pos, wid in enumerate(wids):
            if wid is None or wid in seen or wid >= len(gold):
                continue
            seen.add(wid)
            row = {}
            for hi, h in enumerate(HEADS):
                pid = int(np.argmax(outs[hi][0, pos]))
                row[h] = id2labels[h].get(pid, "na")
            sp.append(row)
        while len(sp) < len(gold):
            sp.append({h: "na" for h in HEADS})
        preds_all.append(sp[: len(gold)])
    ms = ((time.time() - t0) * 1000.0) / max(len(items), 1)
    return preds_all, round(ms, 2)


def train_brain_b_v2(
    short_name: str,
    model_id: str,
    epochs: int,
    lr: float,
    batch_size: int,
    train_items, dev_items,
    test_barec, test_maqam, test_ud,
    label2ids, id2labels,
    device,
) -> dict:
    t0 = time.time()
    print(f"\n=== Training Multi-Head Brain B v2 ({short_name}: {model_id}) ===", flush=True)
    tok = AutoTokenizer.from_pretrained(model_id)
    head_dims = {h: len(label2ids[h]) for h in HEADS}
    model = MultiHeadMorphTagger(model_id, head_dims).to(device)

    ds_tr = MultiHeadDataset(train_items, tok, label2ids)
    dl_tr = DataLoader(ds_tr, batch_size=batch_size, shuffle=True, collate_fn=make_mh_collate(tok.pad_token_id or 0))
    # Slightly higher loss weights on critical proofreading heads: pos, cas, mod, stt
    head_w = {"pos": 1.5, "cas": 2.0, "mod": 1.8, "asp": 1.2, "vox": 1.0, "gen": 0.9, "num": 0.9, "stt": 1.3, "per": 1.0}

    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=0.01)
    total_steps = len(dl_tr) * epochs
    sched = get_linear_schedule_with_warmup(opt, max(1, total_steps // 10), total_steps)

    def eval_dev():
        model.eval()
        g_pos, p_pos, g_cas, p_cas = [], [], [], []
        for i in range(0, len(dev_items), 64):
            bs = [x[0] for x in dev_items[i : i + 64]]
            bt = [x[1] for x in dev_items[i : i + 64]]
            enc = tok(bs, is_split_into_words=True, padding=True, truncation=True, max_length=128, return_tensors="pt")
            wids_b = [enc.word_ids(b) for b in range(len(bs))]
            with torch.no_grad(), torch.amp.autocast("cuda", enabled=(device.type == "cuda")):
                outs = model(enc["input_ids"].to(device), enc["attention_mask"].to(device))
            p_pos_np = outs[0].cpu().numpy()
            p_cas_np = outs[1].cpu().numpy()
            for b, wids in enumerate(wids_b):
                seen = set()
                for pos, wid in enumerate(wids):
                    if wid is None or wid in seen or wid >= len(bt[b]):
                        continue
                    seen.add(wid)
                    g_pos.append(bt[b][wid]["pos"])
                    p_pos.append(id2labels["pos"][int(np.argmax(p_pos_np[b, pos]))])
                    if bt[b][wid]["cas"] != "na":
                        g_cas.append(bt[b][wid]["cas"])
                        p_cas.append(id2labels["cas"][int(np.argmax(p_cas_np[b, pos]))])
        pa = sum(a == b for a, b in zip(g_pos, p_pos)) / max(len(g_pos), 1)
        ca = sum(a == b for a, b in zip(g_cas, p_cas)) / max(len(g_cas), 1)
        return pa, ca

    best_score = -1.0
    best_state = None
    for ep in range(epochs):
        model.train()
        tot_loss = 0.0
        for ids, mask, labs in dl_tr:
            ids, mask = ids.to(device), mask.to(device)
            opt.zero_grad()
            with torch.amp.autocast("cuda", enabled=(device.type == "cuda")):
                outs = model(ids, mask)
                loss = 0.0
                for hi, h in enumerate(HEADS):
                    lh = labs[h].to(device)
                    loss = loss + head_w[h] * F.cross_entropy(outs[hi].view(-1, head_dims[h]), lh.view(-1), ignore_index=-100)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
            tot_loss += float(loss.item())
        pa, ca = eval_dev()
        score = 0.45 * pa + 0.55 * ca
        print(f"  [{short_name}] ep {ep+1}/{epochs} loss={tot_loss/max(len(dl_tr),1):.3f} dev_pos={pa:.4f} dev_cas_active={ca:.4f}", flush=True)
        if score >= best_score:
            best_score = score
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}

    if best_state:
        model.load_state_dict(best_state)
    model.eval().cpu()

    fp32 = OUT_DIR / f"brain_b_{short_name}_v2_fp32.onnx"
    int8 = OUT_DIR / f"brain_b_{short_name}_v2_int8.onnx"
    dummy_ids = torch.ones((1, 32), dtype=torch.long)
    dummy_mask = torch.ones((1, 32), dtype=torch.long)
    torch.onnx.export(
        model,
        (dummy_ids, dummy_mask),
        str(fp32),
        input_names=["input_ids", "attention_mask"],
        output_names=[f"logits_{h}" for h in HEADS],
        dynamic_axes={
            "input_ids": {0: "batch", 1: "seq"},
            "attention_mask": {0: "batch", 1: "seq"},
            **{f"logits_{h}": {0: "batch", 1: "seq"} for h in HEADS},
        },
        opset_version=14,
        dynamo=False,
    )
    from onnxruntime.quantization import QuantType, quantize_dynamic
    quantize_dynamic(str(fp32), str(int8), weight_type=QuantType.QInt8)
    fp32.unlink(missing_ok=True)
    tok.save_pretrained(str(OUT_DIR / f"tokenizer_{short_name}_v2"))

    # Intensive CPU evaluation across ALL 3 held-out gold sets!
    p_barec, ms_barec = eval_onnx_cpu(int8, tok, test_barec, id2labels)
    p_maqam, ms_maqam = eval_onnx_cpu(int8, tok, test_maqam, id2labels)
    p_ud, ms_ud = eval_onnx_cpu(int8, tok, test_ud, id2labels) if test_ud else ([], 0.0)

    print(f"  [{short_name} INT8] size={int8.stat().st_size/(1024*1024):.2f} MB ms/sent={ms_barec} | BAREC={compute_head_metrics([x[1] for x in test_barec], p_barec)['pos']['acc']:.4f}", flush=True)
    return {
        "model_id": model_id,
        "int8_onnx_bytes": int8.stat().st_size,
        "int8_sha256": sha256_file(int8),
        "cpu_ms_per_sent": ms_barec,
        "train_sec": round(time.time() - t0, 1),
        "barec_gold_test": compute_head_metrics([x[1] for x in test_barec], p_barec),
        "maqam_gold_test": compute_head_metrics([x[1] for x in test_maqam], p_maqam),
        "ud_arabic_pud_external": compute_head_metrics([x[1] for x in test_ud], p_ud, ud_mode=True) if test_ud else {},
        "_preds": {"barec": p_barec, "maqam": p_maqam, "ud": p_ud},
    }


def main() -> None:
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    print(f"GPU: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU'} (count={torch.cuda.device_count()})", flush=True)
    extract_wave1_safe()

    barec_tr = load_barec_conllx(DATA_DIR / "barec_tb/data/benchmark/train/barectb.conllx")
    barec_dv = load_barec_conllx(DATA_DIR / "barec_tb/data/benchmark/gold/Dev.conllx")
    barec_te = load_barec_conllx(DATA_DIR / "barec_tb/data/benchmark/gold/Test.conllx")
    maqam_tr = load_maqam_csv(DATA_DIR / "maqam_full/data/Q_Train_imlaay.csv")
    maqam_dv = load_maqam_csv(DATA_DIR / "maqam_full/data/Q_Tune_imlaay.csv")
    maqam_te = load_maqam_csv(DATA_DIR / "maqam_full/data/MAQAM_Gold_data.csv")
    ud_pud = fetch_and_load_ud_pud()

    train_items = barec_tr + maqam_tr
    dev_items = barec_dv + maqam_dv
    random.shuffle(train_items)
    tr_toks = sum(len(x[0]) for x in train_items)
    print(
        f"FULL DATA SPLITS: train={len(train_items)} sents ({tr_toks:,} toks: BAREC={len(barec_tr)}, MAQAM={len(maqam_tr)}) | "
        f"dev={len(dev_items)} | test_barec={len(barec_te)} | test_maqam={len(maqam_te)} | ud_pud={len(ud_pud)}",
        flush=True,
    )

    # Build strict label maps across ALL training data
    label2ids: dict[str, dict[str, int]] = {}
    id2labels: dict[str, dict[int, str]] = {}
    for h in HEADS:
        cnt = Counter(td[h] for _, tds in train_items for td in tds)
        # Keep labels occurring >= 3 times (plus always 'na')
        kept = sorted(k for k, v in cnt.items() if v >= 3 or k == "na")
        if "na" not in kept:
            kept.append("na")
        label2ids[h] = {k: i for i, k in enumerate(kept)}
        id2labels[h] = {i: k for i, k in enumerate(kept)}
    print("Head vocab sizes:", {h: len(label2ids[h]) for h in HEADS}, flush=True)
    (OUT_DIR / "labels_v2.json").write_text(json.dumps(id2labels, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- BRAIN A v2 (Multi-head Statistical Averaged Perceptron + Viterbi) ----
    print("\n=== Training Brain A v2 (5 heads: pos, cas, mod, asp, stt) ===", flush=True)
    ta0 = time.time()
    brain_a_meta = {}
    brain_a_models = {}
    tr_words = [x[0] for x in train_items]
    for h in BRAIN_A_HEADS:
        h_tags = [[label2ids[h].get(td[h], label2ids[h]["na"]) for td in x[1]] for x in train_items]
        mod_a = PerceptronViterbiHead(h, len(label2ids[h]))
        mod_a.train(tr_words, h_tags, epochs=4)
        bin_p = OUT_DIR / f"brain_a_v2_{h}.bin"
        sz = mod_a.save_bin(bin_p, id2labels[h])
        brain_a_models[h] = mod_a
        brain_a_meta[h] = {"bytes": sz, "sha256": sha256_file(bin_p), "num_labels": len(label2ids[h])}

    def eval_brain_a(items):
        t_inf = time.time()
        preds = []
        for words, _ in items:
            by_h = {h: brain_a_models[h].predict(words) for h in BRAIN_A_HEADS}
            sent_rows = []
            for wi in range(len(words)):
                row = {h: "na" for h in HEADS}
                for h in BRAIN_A_HEADS:
                    row[h] = id2labels[h][by_h[h][wi]]
                sent_rows.append(row)
            preds.append(sent_rows)
        return preds, round(((time.time() - t_inf) * 1000.0) / max(len(items), 1), 2)

    a_barec, a_ms = eval_brain_a(barec_te)
    a_maqam, _ = eval_brain_a(maqam_te)
    a_ud, _ = eval_brain_a(ud_pud) if ud_pud else ([], 0.0)
    a_total_bytes = sum(v["bytes"] for v in brain_a_meta.values())
    a_report = {
        "total_bytes": a_total_bytes,
        "heads": brain_a_meta,
        "cpu_ms_per_sent": a_ms,
        "train_sec": round(time.time() - ta0, 1),
        "barec_gold_test": compute_head_metrics([x[1] for x in barec_te], a_barec),
        "maqam_gold_test": compute_head_metrics([x[1] for x in maqam_te], a_maqam),
        "ud_arabic_pud_external": compute_head_metrics([x[1] for x in ud_pud], a_ud, ud_mode=True) if ud_pud else {},
    }
    print("Brain A v2 total MB:", round(a_total_bytes / (1024 * 1024), 2), flush=True)

    # ---- BRAIN B v2 (Mini + Medium INT8 ONNX) ----
    b_reports = {}
    ensembles = {}
    for sname, mid, ep, lr, bs in STUDENTS:
        res = train_brain_b_v2(
            sname, mid, ep, lr, bs,
            train_items, dev_items, barec_te, maqam_te, ud_pud,
            label2ids, id2labels, device,
        )
        b_preds = res.pop("_preds")
        b_reports[sname] = res

        # Compute rigorous agreement-gated Ensemble stats on `pos`, `cas`, `mod`!
        ens = {}
        for dname, gold_items, pa_set, pb_set in (
            ("barec_gold_test", barec_te, a_barec, b_preds["barec"]),
            ("maqam_gold_test", maqam_te, a_maqam, b_preds["maqam"]),
        ):
            ens[dname] = {}
            for h in ("pos", "cas", "mod", "asp", "stt"):
                ag_corr = ag_tot = dis_tot = tot = 0
                for (_, gs), pa, pb in zip(gold_items, pa_set, pb_set):
                    for g, a, b in zip(gs, pa, pb):
                        tot += 1
                        if a[h] == b[h]:
                            ag_tot += 1
                            if a[h] == g[h]:
                                ag_corr += 1
                        else:
                            dis_tot += 1
                ens[dname][h] = {
                    "agreement_rate": round(ag_tot / max(tot, 1), 4),
                    "accuracy_when_agreed": round(ag_corr / max(ag_tot, 1), 4),
                    "review_rate_when_disagreed": round(dis_tot / max(tot, 1), 4),
                }
        ensembles[f"A_plus_{sname}"] = ens

    # Pack everything into compact zip
    bundle = WORK / "lisan_brains_v2_pack.zip"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(OUT_DIR.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(OUT_DIR))

    matrix = {
        "version": "v2_full_9head_gold_supervised",
        "license_hygiene": "ZERO NC/GPL/LDC training data (calima-msa-r13.db explicitly skipped!). UD_Arabic-PUD used STRICTLY for eval.",
        "splits": {
            "train_sents": len(train_items),
            "train_tokens": tr_toks,
            "train_barec": len(barec_tr),
            "train_maqam": len(maqam_tr),
            "dev_sents": len(dev_items),
            "test_barec": len(barec_te),
            "test_maqam": len(maqam_te),
            "test_ud_pud": len(ud_pud),
        },
        "head_vocab_sizes": {h: len(label2ids[h]) for h in HEADS},
        "brain_a_v2": a_report,
        "brain_b_v2_int8": b_reports,
        "ensembles_agreement": ensembles,
        "bundle_zip_bytes": bundle.stat().st_size,
        "bundle_zip_mb": round(bundle.stat().st_size / (1024 * 1024), 2),
    }
    (WORK / "BRAIN_AB_V2_MATRIX.json").write_text(json.dumps(matrix, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== BRAIN A + B v2 COMPLETE ===", flush=True)
    print(json.dumps(matrix, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
