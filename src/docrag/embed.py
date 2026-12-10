"""Local sentence embeddings: bge-small-en-v1.5 (int8 ONNX) + HF fast tokenizer. CPU only, fully offline."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from . import config


class Embedder:
    dim = 384

    def __init__(self, model_dir: Path = config.MODEL_DIR):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        model_path = model_dir / config.MODEL_FILE
        if not model_path.exists():
            raise FileNotFoundError(
                f"Embedding model not found at {model_path}. Run `uv run rag fetch-model` once (needs internet)."
            )
        self.tok = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        self.tok.enable_truncation(config.MAX_SEQ_LEN)
        self.tok.no_padding()
        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        opts.intra_op_num_threads = int(os.environ.get("DOCRAG_THREADS", "0")) or min(8, os.cpu_count() or 4)
        self.sess = ort.InferenceSession(str(model_path), opts, providers=["CPUExecutionProvider"])

    def _run(self, texts: list[str]) -> np.ndarray:
        encs = self.tok.encode_batch(texts)
        n = max(len(e.ids) for e in encs)
        ids = np.zeros((len(encs), n), dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, e in enumerate(encs):
            ids[i, : len(e.ids)] = e.ids
            mask[i, : len(e.ids)] = 1
        out = self.sess.run(None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)})[0]
        v = out[:, 0, :]  # CLS pooling (bge)
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    def embed_passages(self, texts: list[str], batch: int = 4, progress=None) -> np.ndarray:
        # small, length-sorted batches: minimal padding; measured fastest + lowest RAM (batch 4: ~60 chunks/s, <0.7 GB)
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for s in range(0, len(order), batch):
            idx = order[s : s + batch]
            out[idx] = self._run([texts[i] for i in idx])
            if progress:
                progress(min(s + batch, len(order)), len(order))
        return out

    def embed_query(self, q: str) -> np.ndarray:
        return self._run([config.QUERY_PREFIX + q])[0]


def model_fingerprint(model_dir: Path = config.MODEL_DIR) -> str:
    from .compat import model_fingerprint as fp
    return fp(model_dir)
