"""Lisan_MCP — Brain A (Statistical Averaged Perceptron + Viterbi) & Brain B
(Distilled bert-mini-arabic + bert-medium-arabic -> INT8 ONNX) on Kaggle GPU T4 x2.

Zero NC/GPL/LDC data! Uses ONLY:
  - BAREC-TB (MIT) — children's literature MSA sentences
  - MAQAM-Quranic-Corpus (MIT / CC-BY-4.0) — Imla'i verses with 22 ALMOR features
  - Teacher: CAMeL-Lab/bert-base-arabic-camelbert-msa-pos-msa (Apache-2.0)

Writes a tiny honest 4-way ablation matrix (`BRAIN_AB_MATRIX.json`) comparing:
  - Brain A (Rust-exportable Averaged Perceptron + Viterbi, ~few MB)
  - Brain B Mini (asafaya/bert-mini-arabic INT8 ONNX, ~12 MB)
  - Brain B Medium (asafaya/bert-medium-arabic INT8 ONNX, ~44 MB)
  - Ensemble A + B (agreement precision & disagreement review rate)
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

# Install onnx + onnxruntime if absent (fast on Kaggle)
subprocess.run(
    [sys.executable, "-m", "pip", "install", "-q", "onnx", "onnxruntime", "onnxscript"],
    check=False,
)

import numpy as np
import onnxruntime as ort
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset
from transformers import AutoConfig, AutoModelForTokenClassification, AutoTokenizer, get_linear_schedule_with_warmup

WORK = Path("/kaggle/working")
TMP = Path("/kaggle/tmp/lisan_brains")
DATA_DIR = TMP / "data"
OUT_DIR = TMP / "out"
for d in (TMP, DATA_DIR, OUT_DIR):
    d.mkdir(parents=True, exist_ok=True)

SEED = 42
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)

TEACHER_ID = "CAMeL-Lab/bert-base-arabic-camelbert-msa-pos-msa"
STUDENTS = [
    ("mini", "asafaya/bert-mini-arabic", 6, 3e-4, 32),
    ("medium", "asafaya/bert-medium-arabic", 5, 1.5e-4, 24),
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


def find_and_extract_wave1() -> None:
    inp = Path("/kaggle/input")
    zips = list(inp.rglob("lisan_wave1_core.zip"))
    print("Found wave1 core zips:", [str(z) for z in zips], flush=True)
    if not zips:
        raise FileNotFoundError("lisan_wave1_core.zip not found in /kaggle/input!")
    with zipfile.ZipFile(zips[0]) as z:
        z.extractall(DATA_DIR)
    print("Extracted top-level:", [p.name for p in DATA_DIR.iterdir()], flush=True)


def load_sentences_from_barec() -> tuple[list[list[str]], list[list[str]], list[list[str]]]:
    """Read BAREC-TB CoNLL-X / text splits cleanly."""
    root = DATA_DIR / "barec_tb"
    if not root.exists():
        return [], [], []
    all_files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".conllx", ".conllu", ".conll", ".txt", ".tsv"))
    print(f"BAREC-TB candidate files ({len(all_files)}):", [str(p.relative_to(root)) for p in all_files[:20]], flush=True)

    def parse_conll(path: Path) -> list[list[str]]:
        sents: list[list[str]] = []
        cur: list[str] = []
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line:
                if len(cur) >= 3:
                    sents.append(cur[:64])
                cur = []
                continue
            if line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) >= 2 and cols[0].isdigit():
                tok = cols[1].strip()
                if tok and not tok.startswith("#"):
                    cur.append(tok)
        if len(cur) >= 3:
            sents.append(cur[:64])
        return sents

    train_s, dev_s, test_s = [], [], []
    for p in all_files:
        if p.suffix.lower() not in (".conllx", ".conllu", ".conll"):
            continue
        pl = p.name.lower()
        sents = parse_conll(p)
        if not sents:
            continue
        if "dev" in pl or "val" in pl:
            dev_s.extend(sents)
        elif "test" in pl:
            test_s.extend(sents)
        elif "train" in pl:
            train_s.extend(sents)
        else:
            train_s.extend(sents)
    print(f"BAREC-TB parsed: train={len(train_s)}, dev={len(dev_s)}, test={len(test_s)}", flush=True)
    return train_s, dev_s, test_s


def load_sentences_from_maqam() -> tuple[list[list[str]], list[list[str]]]:
    """Read MAQAM Imla'i verses (MIT/CC-BY-4.0) — also check if gold `pos` & `cas` exist!"""
    root = DATA_DIR / "maqam_full"
    if not root.exists():
        return [], []
    tsv_files = sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".tsv", ".csv", ".txt", ".json"))
    print(f"MAQAM files ({len(tsv_files)}):", [str(p.relative_to(root)) for p in tsv_files[:15]], flush=True)
    # Grab Imla'i verse tokens grouped by verse_id if present
    verses: dict[str, list[str]] = defaultdict(list)
    for p in tsv_files:
        if p.suffix.lower() not in (".tsv", ".csv"):
            continue
        if "imla" not in p.name.lower() and "maqam" not in p.name.lower():
            continue
        sep = "\t" if p.suffix.lower() == ".tsv" else ","
        lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
        if not lines:
            continue
        hdr = [h.strip().lower() for h in lines[0].split(sep)]
        print(f"  MAQAM {p.name} cols ({len(hdr)}): {hdr[:12]}", flush=True)
        tok_col = next((i for i, h in enumerate(hdr) if h in ("word", "token", "imla", "imlaei", "imla_word", "surface", "diac", "form")), -1)
        vid_col = next((i for i, h in enumerate(hdr) if h in ("verse_id", "aya_id", "sent_id", "verse", "sura_aya", "id")), -1)
        if tok_col == -1 or vid_col == -1:
            continue
        for row in lines[1:]:
            cols = row.split(sep)
            if len(cols) <= max(tok_col, vid_col):
                continue
            tok = cols[tok_col].strip()
            vid = cols[vid_col].strip()
            if tok and vid and AR_RE.search(tok):
                verses[vid].append(tok)
        if len(verses) > 1000:
            break
    all_v = [v[:64] for v in verses.values() if 3 <= len(v) <= 80]
    random.shuffle(all_v)
    n_test = min(600, max(100, len(all_v) // 10))
    print(f"MAQAM parsed verses: {len(all_v)} (held-out test={n_test})", flush=True)
    return all_v[n_test:], all_v[:n_test]


def teacher_annotate(
    sents: list[list[str]],
    tokenizer,
    model,
    device,
    batch_size: int = 32,
    save_logits: bool = True,
) -> tuple[list[list[int]], list[np.ndarray] | None]:
    """Run CAMeLBERT-MSA-pos-msa teacher on pre-tokenized sentences (first-subtoken aligned)."""
    model.eval()
    all_preds: list[list[int]] = []
    all_logits: list[np.ndarray] | None = [] if save_logits else None
    for i in range(0, len(sents), batch_size):
        batch = sents[i : i + batch_size]
        enc = tokenizer(
            batch,
            is_split_into_words=True,
            padding=True,
            truncation=True,
            max_length=128,
            return_tensors="pt",
        )
        word_ids_batch = [enc.word_ids(batch_index=b) for b in range(len(batch))]
        enc_gpu = {k: v.to(device) for k, v in enc.items()}
        with torch.no_grad(), torch.amp.autocast("cuda", enabled=(device.type == "cuda")):
            logits = model(**enc_gpu).logits  # (B, L, C)
        logits_np = logits.float().cpu().numpy()
        for b, wids in enumerate(word_ids_batch):
            seen = set()
            w_logits = []
            w_preds = []
            for pos, wid in enumerate(wids):
                if wid is None or wid in seen:
                    continue
                seen.add(wid)
                vec = logits_np[b, pos]
                w_logits.append(vec.astype(np.float16))
                w_preds.append(int(np.argmax(vec)))
            # Pad/trim to exact original sentence length
            n = len(batch[b])
            if len(w_preds) < n:
                pad_id = 0
                w_preds.extend([pad_id] * (n - len(w_preds)))
                w_logits.extend([np.zeros(logits_np.shape[-1], dtype=np.float16)] * (n - len(w_logits)))
            all_preds.append(w_preds[:n])
            if all_logits is not None:
                all_logits.append(np.stack(w_logits[:n], axis=0))
    return all_preds, all_logits


# ======================== BRAIN A: Averaged Perceptron + Viterbi ========================

class AveragedPerceptronTagger:
    """Fast pure-statistical sequential POS tagger (exportable to native Rust!)."""

    def __init__(self, num_labels: int):
        self.num_labels = num_labels
        self.weights: dict[str, list[float]] = {}
        self.totals: dict[str, list[float]] = {}
        self.tstamps: dict[str, list[int]] = {}
        self.trans: np.ndarray = np.zeros((num_labels + 1, num_labels), dtype=np.float32)  # BOS = num_labels
        self.trans_totals: np.ndarray = np.zeros((num_labels + 1, num_labels), dtype=np.float32)
        self.trans_tstamps: np.ndarray = np.zeros((num_labels + 1, num_labels), dtype=np.int32)
        self.step = 0

    @staticmethod
    def features(words_plain: list[str], i: int) -> list[str]:
        w = words_plain[i]
        p1 = words_plain[i - 1] if i > 0 else "<BOS>"
        p2 = words_plain[i - 2] if i > 1 else "<BOS2>"
        n1 = words_plain[i + 1] if i + 1 < len(words_plain) else "<EOS>"
        f = [
            f"w={w}",
            f"p1={p1}",
            f"p2={p2}",
            f"n1={n1}",
            f"p1w={p1}|{w}",
            f"wn1={w}|{n1}",
            f"pre1={w[:1]}",
            f"pre2={w[:2]}",
            f"pre3={w[:3]}",
            f"suf1={w[-1:]}",
            f"suf2={w[-2:]}",
            f"suf3={w[-3:]}",
            f"al={1 if w.startswith('ال') else 0}",
            f"len={min(len(w), 10)}",
        ]
        return f

    def _emit_scores(self, feats: list[str]) -> np.ndarray:
        scores = np.zeros(self.num_labels, dtype=np.float32)
        for ft in feats:
            vec = self.weights.get(ft)
            if vec is not None:
                for c, val in enumerate(vec):
                    scores[c] += val
        return scores

    def _update_feat(self, ft: str, gold: int, pred: int) -> None:
        if ft not in self.weights:
            self.weights[ft] = [0.0] * self.num_labels
            self.totals[ft] = [0.0] * self.num_labels
            self.tstamps[ft] = [0] * self.num_labels
        w = self.weights[ft]
        t = self.totals[ft]
        ts = self.tstamps[ft]
        for c, delta in ((gold, 1.0), (pred, -1.0)):
            t[c] += (self.step - ts[c]) * w[c]
            ts[c] = self.step
            w[c] += delta

    def predict_viterbi(self, words: list[str]) -> list[int]:
        plain = [norm_plain(x) for x in words]
        n = len(plain)
        if n == 0:
            return []
        L = self.num_labels
        dp = np.full((n, L), -1e9, dtype=np.float32)
        bp = np.zeros((n, L), dtype=np.int32)
        e0 = self._emit_scores(self.features(plain, 0))
        dp[0] = e0 + self.trans[L]
        for i in range(1, n):
            ei = self._emit_scores(self.features(plain, i))
            # (L, 1) + (L, L) -> max over prev
            scores = dp[i - 1][:, None] + self.trans[:L]
            bp[i] = np.argmax(scores, axis=0)
            dp[i] = scores[bp[i], np.arange(L)] + ei
        path = [0] * n
        path[-1] = int(np.argmax(dp[-1]))
        for i in range(n - 2, -1, -1):
            path[i] = int(bp[i + 1, path[i + 1]])
        return path

    def train(self, sents: list[list[str]], gold_tags: list[list[int]], epochs: int = 5) -> None:
        idxs = list(range(len(sents)))
        L = self.num_labels
        for ep in range(epochs):
            random.shuffle(idxs)
            corr = tot = 0
            for idx in idxs:
                words = sents[idx]
                gold = gold_tags[idx]
                plain = [norm_plain(x) for x in words]
                self.step += 1
                pred = self.predict_viterbi(words)
                for i, (g, p) in enumerate(zip(gold, pred)):
                    tot += 1
                    if g == p:
                        corr += 1
                        continue
                    for ft in self.features(plain, i):
                        self._update_feat(ft, g, p)
                    # Update transition
                    prev_g = gold[i - 1] if i > 0 else L
                    prev_p = pred[i - 1] if i > 0 else L
                    self.trans_totals[prev_g, g] += (self.step - self.trans_tstamps[prev_g, g]) * self.trans[prev_g, g]
                    self.trans_tstamps[prev_g, g] = self.step
                    self.trans[prev_g, g] += 1.0
                    self.trans_totals[prev_p, p] += (self.step - self.trans_tstamps[prev_p, p]) * self.trans[prev_p, p]
                    self.trans_tstamps[prev_p, p] = self.step
                    self.trans[prev_p, p] -= 1.0
            print(f"  [Brain A] epoch {ep+1}/{epochs} train_acc={corr/max(tot,1):.4f} feats={len(self.weights):,}", flush=True)
        # Average + prune tiny weights
        pruned: dict[str, list[float]] = {}
        denom = float(max(self.step, 1))
        for ft, w in self.weights.items():
            t = self.totals[ft]
            ts = self.tstamps[ft]
            avg = [(t[c] + (self.step - ts[c]) * w[c]) / denom for c in range(L)]
            if max(abs(x) for x in avg) >= 0.03:
                pruned[ft] = avg
        self.weights = pruned
        self.totals.clear()
        self.tstamps.clear()
        self.trans = (self.trans_totals + (self.step - self.trans_tstamps) * self.trans) / denom

    def save_quantized_bin(self, path: Path, id2label: dict[int, str]) -> int:
        """Compact Rust-ready binary: magic='LSBA', ver=1, L, n_feats, trans(fp16), feat -> i16 sparse entries."""
        L = self.num_labels
        with path.open("wb") as f:
            f.write(b"LSBA")
            f.write(struct.pack("<III", 1, L, len(self.weights)))
            lbl_bytes = json.dumps(id2label, ensure_ascii=False).encode("utf-8")
            f.write(struct.pack("<I", len(lbl_bytes)))
            f.write(lbl_bytes)
            f.write(self.trans.astype(np.float16).tobytes())
            # Sparse (class_id: u8, weight_q: i16) per feature (scale=1000.0)
            for ft, avg in self.weights.items():
                fb = ft.encode("utf-8")
                nz = [(c, int(max(-32767, min(32767, round(v * 1000.0))))) for c, v in enumerate(avg) if abs(v) >= 0.02]
                if not nz:
                    continue
                f.write(struct.pack("<HB", len(fb), len(nz)))
                f.write(fb)
                for c, qv in nz:
                    f.write(struct.pack("<Bh", c, qv))
        return path.stat().st_size


# ======================== BRAIN B: Distilled TinyBERT/MediumBERT ========================

class DistillDataset(Dataset):
    def __init__(self, sents, hard_tags, teacher_logits, tokenizer, num_labels, max_len=128):
        self.items = []
        for words, tags, tlog in zip(sents, hard_tags, teacher_logits):
            enc = tokenizer(
                words,
                is_split_into_words=True,
                truncation=True,
                max_length=max_len,
            )
            wids = enc.word_ids()
            labels = []
            soft = []
            seen = set()
            for wid in wids:
                if wid is None or wid in seen or wid >= len(tags):
                    labels.append(-100)
                    soft.append(None)
                else:
                    seen.add(wid)
                    labels.append(tags[wid])
                    soft.append(tlog[wid])
            self.items.append((enc["input_ids"], enc["attention_mask"], labels, soft))
        self.num_labels = num_labels

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        return self.items[i]


def make_collate(pad_id: int, num_labels: int):
    def collate(batch):
        max_l = max(len(x[0]) for x in batch)
        B = len(batch)
        ids = torch.full((B, max_l), pad_id, dtype=torch.long)
        mask = torch.zeros((B, max_l), dtype=torch.long)
        labs = torch.full((B, max_l), -100, dtype=torch.long)
        soft = torch.zeros((B, max_l, num_labels), dtype=torch.float32)
        for b, (i_ids, m, l, s) in enumerate(batch):
            L = len(i_ids)
            ids[b, :L] = torch.tensor(i_ids)
            mask[b, :L] = torch.tensor(m)
            labs[b, :L] = torch.tensor(l)
            for p, sv in enumerate(s):
                if sv is not None:
                    soft[b, p] = torch.from_numpy(sv.astype(np.float32))
        return ids, mask, labs, soft
    return collate


def train_and_export_student(
    short_name: str,
    model_id: str,
    epochs: int,
    lr: float,
    batch_size: int,
    id2label: dict[int, str],
    train_sents, train_tags, train_logits,
    dev_sents, dev_tags,
    test_sents, test_tags,
    device,
) -> dict:
    t0 = time.time()
    print(f"\n=== Training Brain B ({short_name}: {model_id}) on {device} ===", flush=True)
    num_labels = len(id2label)
    label2id = {v: k for k, v in id2label.items()}
    tok = AutoTokenizer.from_pretrained(model_id)
    cfg = AutoConfig.from_pretrained(model_id, num_labels=num_labels, id2label=id2label, label2id=label2id)
    student = AutoModelForTokenClassification.from_pretrained(model_id, config=cfg).to(device)

    ds_tr = DistillDataset(train_sents, train_tags, train_logits, tok, num_labels)
    dl_tr = DataLoader(ds_tr, batch_size=batch_size, shuffle=True, collate_fn=make_collate(tok.pad_token_id or 0, num_labels))

    opt = torch.optim.AdamW(student.parameters(), lr=lr, weight_decay=0.01)
    total_steps = len(dl_tr) * epochs
    sched = get_linear_schedule_with_warmup(opt, max(1, total_steps // 10), total_steps)
    T = 2.0
    alpha = 0.5

    def eval_torch(sents, tags):
        student.eval()
        corr = tot = 0
        for i in range(0, len(sents), 64):
            bs = sents[i : i + 64]
            bt = tags[i : i + 64]
            enc = tok(bs, is_split_into_words=True, padding=True, truncation=True, max_length=128, return_tensors="pt")
            wids_b = [enc.word_ids(b) for b in range(len(bs))]
            with torch.no_grad():
                lg = student(input_ids=enc["input_ids"].to(device), attention_mask=enc["attention_mask"].to(device)).logits.cpu().numpy()
            for b, wids in enumerate(wids_b):
                seen = set()
                for pos, wid in enumerate(wids):
                    if wid is None or wid in seen or wid >= len(bt[b]):
                        continue
                    seen.add(wid)
                    if int(np.argmax(lg[b, pos])) == bt[b][wid]:
                        corr += 1
                    tot += 1
        return corr / max(tot, 1)

    best_dev = 0.0
    best_state = None
    for ep in range(epochs):
        student.train()
        tot_loss = 0.0
        for ids, mask, labs, soft in dl_tr:
            ids, mask, labs, soft = ids.to(device), mask.to(device), labs.to(device), soft.to(device)
            opt.zero_grad()
            out = student(input_ids=ids, attention_mask=mask).logits
            ce = F.cross_entropy(out.view(-1, num_labels), labs.view(-1), ignore_index=-100)
            active = labs != -100
            if active.any():
                s_logp = F.log_softmax(out[active] / T, dim=-1)
                t_p = F.softmax(soft[active] / T, dim=-1)
                kd = F.kl_div(s_logp, t_p, reduction="batchmean") * (T * T)
                loss = alpha * ce + (1.0 - alpha) * kd
            else:
                loss = ce
            loss.backward()
            torch.nn.utils.clip_grad_norm_(student.parameters(), 1.0)
            opt.step()
            sched.step()
            tot_loss += float(loss.item())
        dev_acc = eval_torch(dev_sents, dev_tags)
        print(f"  [{short_name}] ep {ep+1}/{epochs} loss={tot_loss/max(len(dl_tr),1):.4f} dev_acc={dev_acc:.4f}", flush=True)
        if dev_acc >= best_dev:
            best_dev = dev_acc
            best_state = {k: v.cpu().clone() for k, v in student.state_dict().items()}

    if best_state:
        student.load_state_dict(best_state)
    student.eval().cpu()

    # Export ONNX FP32 -> dynamic INT8 quantization!
    fp32_onnx = OUT_DIR / f"brain_b_{short_name}_fp32.onnx"
    int8_onnx = OUT_DIR / f"brain_b_{short_name}_int8.onnx"
    dummy_ids = torch.ones((1, 32), dtype=torch.long)
    dummy_mask = torch.ones((1, 32), dtype=torch.long)
    torch.onnx.export(
        student,
        (dummy_ids, dummy_mask),
        str(fp32_onnx),
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamic_axes={"input_ids": {0: "batch", 1: "seq"}, "attention_mask": {0: "batch", 1: "seq"}, "logits": {0: "batch", 1: "seq"}},
        opset_version=14,
        dynamo=False,
    )
    from onnxruntime.quantization import QuantType, quantize_dynamic
    quantize_dynamic(str(fp32_onnx), str(int8_onnx), weight_type=QuantType.QInt8)
    fp32_bytes = fp32_onnx.stat().st_size
    fp32_onnx.unlink(missing_ok=True)
    tok.save_pretrained(str(OUT_DIR / f"tokenizer_{short_name}"))

    # Benchmark INT8 ONNX on CPU on held-out test set!
    sess = ort.InferenceSession(str(int8_onnx), providers=["CPUExecutionProvider"])
    t_inf = time.time()
    preds_all: list[list[int]] = []
    corr = tot = 0
    for s, g in zip(test_sents, test_tags):
        enc = tok(s, is_split_into_words=True, truncation=True, max_length=128, return_tensors="np")
        wids = enc.word_ids()
        lg = sess.run(None, {"input_ids": enc["input_ids"].astype(np.int64), "attention_mask": enc["attention_mask"].astype(np.int64)})[0][0]
        seen = set()
        sp = []
        for pos, wid in enumerate(wids):
            if wid is None or wid in seen or wid >= len(g):
                continue
            seen.add(wid)
            p = int(np.argmax(lg[pos]))
            sp.append(p)
            if p == g[wid]:
                corr += 1
            tot += 1
        if len(sp) < len(g):
            sp.extend([0] * (len(g) - len(sp)))
        preds_all.append(sp[: len(g)])
    cpu_ms = ((time.time() - t_inf) * 1000.0) / max(len(test_sents), 1)
    test_acc = corr / max(tot, 1)
    print(f"  [{short_name} INT8 ONNX] size={int8_onnx.stat().st_size/(1024*1024):.2f} MB test_acc={test_acc:.4f} cpu={cpu_ms:.2f} ms/sent", flush=True)
    return {
        "model_id": model_id,
        "fp32_onnx_bytes": fp32_bytes,
        "int8_onnx_bytes": int8_onnx.stat().st_size,
        "int8_sha256": sha256_file(int8_onnx),
        "best_dev_acc": round(best_dev, 4),
        "test_acc_int8_cpu": round(test_acc, 4),
        "cpu_ms_per_sent": round(cpu_ms, 2),
        "train_sec": round(time.time() - t0, 1),
        "preds": preds_all,
    }


def main() -> None:
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    print(f"CUDA available: {torch.cuda.is_available()}, device count: {torch.cuda.device_count()}", flush=True)
    find_and_extract_wave1()

    b_tr, b_dev, b_test = load_sentences_from_barec()
    m_tr, m_test = load_sentences_from_maqam()

    # Cap sizes reasonably for crisp fast distillation (~10-15 min total) while staying high-quality
    random.shuffle(b_tr)
    random.shuffle(m_tr)
    train_sents = b_tr[:14000] + m_tr[:3500]
    random.shuffle(train_sents)
    dev_sents = b_dev[:1200] if b_dev else train_sents[:600]
    test_sents_barec = b_test[:1500] if b_test else dev_sents
    test_sents_maqam = m_test[:500]
    test_sents = test_sents_barec + test_sents_maqam
    print(f"Combined splits: train={len(train_sents)}, dev={len(dev_sents)}, test={len(test_sents)} (BAREC={len(test_sents_barec)}, MAQAM={len(test_sents_maqam)})", flush=True)
    if len(train_sents) < 100:
        raise RuntimeError(f"Not enough training sentences parsed! BAREC={len(b_tr)}, MAQAM={len(m_tr)}")

    print(f"Loading Teacher: {TEACHER_ID} (Apache-2.0)...", flush=True)
    t_tok = AutoTokenizer.from_pretrained(TEACHER_ID)
    t_model = AutoModelForTokenClassification.from_pretrained(TEACHER_ID).to(device)
    id2label = {int(k): v for k, v in t_model.config.id2label.items()}
    print(f"Teacher labels ({len(id2label)}): {list(id2label.values())[:15]}...", flush=True)

    t0 = time.time()
    train_tags, train_logits = teacher_annotate(train_sents, t_tok, t_model, device, batch_size=48, save_logits=True)
    dev_tags, _ = teacher_annotate(dev_sents, t_tok, t_model, device, batch_size=48, save_logits=False)
    test_tags, _ = teacher_annotate(test_sents, t_tok, t_model, device, batch_size=48, save_logits=False)
    print(f"Teacher labeling done in {time.time()-t0:.1f}s", flush=True)
    del t_model
    torch.cuda.empty_cache()

    (OUT_DIR / "id2label.json").write_text(json.dumps(id2label, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- BRAIN A ----
    print("\n=== Training Brain A (Averaged Perceptron + Viterbi) ===", flush=True)
    ta0 = time.time()
    brain_a = AveragedPerceptronTagger(len(id2label))
    brain_a.train(train_sents, train_tags, epochs=5)
    a_bin = OUT_DIR / "brain_a_pos_v1.bin"
    a_bytes = brain_a.save_quantized_bin(a_bin, id2label)

    ti = time.time()
    a_preds = [brain_a.predict_viterbi(s) for s in test_sents]
    a_cpu_ms = ((time.time() - ti) * 1000.0) / max(len(test_sents), 1)
    a_corr = sum(p == g for ps, gs in zip(a_preds, test_tags) for p, g in zip(ps, gs))
    a_tot = sum(len(gs) for gs in test_tags)
    a_acc = a_corr / max(a_tot, 1)
    print(f"  [Brain A] size={a_bytes/(1024*1024):.2f} MB test_acc={a_acc:.4f} cpu={a_cpu_ms:.2f} ms/sent", flush=True)

    # ---- BRAIN B (Mini + Medium) ----
    student_results = {}
    for short_name, model_id, epochs, lr, bs in STUDENTS:
        res = train_and_export_student(
            short_name, model_id, epochs, lr, bs,
            id2label, train_sents, train_tags, train_logits,
            dev_sents, dev_tags, test_sents, test_tags, device,
        )
        student_results[short_name] = res

    # ---- 4-WAY AGREEMENT ABLATION (A vs B_mini vs B_medium) ----
    ensembles = {}
    for sname in student_results:
        b_preds = student_results[sname].pop("preds")
        agree_corr = agree_tot = disagree_tot = 0
        for pa, pb, gs in zip(a_preds, b_preds, test_tags):
            for a, b, g in zip(pa, pb, gs):
                if a == b:
                    agree_tot += 1
                    if a == g:
                        agree_corr += 1
                else:
                    disagree_tot += 1
        ensembles[f"A_plus_{sname}"] = {
            "agreement_rate": round(agree_tot / max(a_tot, 1), 4),
            "accuracy_when_agreed": round(agree_corr / max(agree_tot, 1), 4),
            "review_rate_when_disagreed": round(disagree_tot / max(a_tot, 1), 4),
        }

    # Package compact bundle
    bundle = WORK / "lisan_brains_pack.zip"
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(OUT_DIR.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(OUT_DIR))

    matrix = {
        "teacher": {"id": TEACHER_ID, "license": "Apache-2.0", "note": "Used strictly as distillation teacher (zero NC/GPL data)"},
        "splits": {"train": len(train_sents), "dev": len(dev_sents), "test_barec": len(test_sents_barec), "test_maqam": len(test_sents_maqam), "test_tokens": a_tot},
        "num_labels": len(id2label),
        "brain_a_statistical": {
            "bytes": a_bytes,
            "sha256": sha256_file(a_bin),
            "test_acc_vs_teacher": round(a_acc, 4),
            "cpu_ms_per_sent": round(a_cpu_ms, 2),
            "train_sec": round(time.time() - ta0, 1),
        },
        "brain_b_onnx_int8": student_results,
        "ensemble_agreement": ensembles,
        "bundle_zip_bytes": bundle.stat().st_size,
        "bundle_zip_mb": round(bundle.stat().st_size / (1024 * 1024), 2),
        "honesty_note": "Accuracies above measure fidelity against CAMeLBERT-MSA-pos-msa (Apache-2.0) teacher on held-out BAREC-TB (MIT) + MAQAM (MIT/CC-BY-4.0) splits; final gold benchmarking vs Nahw-Passage/UD/QALB runs separately.",
    }
    (WORK / "BRAIN_AB_MATRIX.json").write_text(json.dumps(matrix, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=== BRAIN A + B COMPLETE ===", flush=True)
    print(json.dumps(matrix, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
