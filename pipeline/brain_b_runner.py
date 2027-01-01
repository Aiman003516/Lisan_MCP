"""Standalone CPU INT8 ONNX runner for Lisan_MCP Brain B v2 (`mini` & `medium`).

Zero PyTorch dependency at runtime — uses only `onnxruntime` + `numpy` + tokenizer JSON!
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import onnxruntime as ort

ROOT = Path(__file__).resolve().parent.parent
BRAINS_DIR = ROOT / "data" / "models" / "brains_v2"
HEADS = ["pos", "cas", "mod", "asp", "vox", "gen", "num", "stt", "per"]


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - np.max(x, axis=-1, keepdims=True))
    return e / np.sum(e, axis=-1, keepdims=True)


class BrainBOnnx:
    def __init__(self, variant: str = "medium", models_dir: Path = BRAINS_DIR):
        self.variant = variant
        self.model_path = models_dir / f"brain_b_{variant}_v2_int8.onnx"
        self.tok_path = models_dir / f"tokenizer_{variant}_v2" / "tokenizer.json"
        self.labels_path = models_dir / "labels_v2.json"
        if not self.model_path.exists():
            raise FileNotFoundError(f"Missing {self.model_path}")

        self.id2labels: dict[str, dict[str, str]] = json.loads(
            self.labels_path.read_text(encoding="utf-8")
        )
        # Lightweight pure-HF-tokenizers fallback (zero transformers/torch!)
        from tokenizers import Tokenizer  # type: ignore

        self.tok = Tokenizer.from_file(str(self.tok_path))
        self.sess = ort.InferenceSession(str(self.model_path), providers=["CPUExecutionProvider"])

    def predict(self, words: list[str]) -> list[dict[str, Any]]:
        if not words:
            return []
        enc = self.tok.encode(words, is_pretokenized=True)
        ids = np.array([enc.ids[:128]], dtype=np.int64)
        mask = np.array([enc.attention_mask[:128]], dtype=np.int64)
        wids = enc.word_ids[:128]
        outs = self.sess.run(None, {"input_ids": ids, "attention_mask": mask})

        seen: set[int] = set()
        results: list[dict[str, Any]] = [{"word": w} for w in words]
        for pos, wid in enumerate(wids):
            if wid is None or wid in seen or wid >= len(words):
                continue
            seen.add(wid)
            row = results[wid]
            for hi, h in enumerate(HEADS):
                probs = _softmax(outs[hi][0, pos])
                best_id = int(np.argmax(probs))
                row[h] = self.id2labels[h].get(str(best_id), "na")
                row[f"{h}_conf"] = round(float(probs[best_id]), 4)
        return results


def demo() -> None:
    tests = [
        ["وبعيدًا", "عن", "أهلك", "لم", "أرَ", "شيئًا"],
        ["وإلى", "كل", "من", "اكتشف", "متأخرًا", "الحقيقة"],
        ["إن", "المسلمين", "يحترمون", "العلماء"],
        ["تسعة", "آلاف", "ومئة", "وخمسون", "فرصة"],
        ["ربما", "تكون", "هناك", "أشياء", "لم", "تنتهِ", "قصتها", "بعد"],
    ]
    for variant in ("mini", "medium"):
        b = BrainBOnnx(variant)
        t0 = time.time()
        print(f"\n=== Brain B v2 ({variant}) ===")
        for words in tests:
            res = b.predict(words)
            compact = [f"{r['word']}[{r.get('pos')}/{r.get('cas')}/{r.get('mod')}/{r.get('asp')}]" for r in res]
            print("  " + " ".join(compact))
        print(f"Elapsed: {(time.time()-t0)*1000:.1f} ms for {len(tests)} sentences")


if __name__ == "__main__":
    demo()
