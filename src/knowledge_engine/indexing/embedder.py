"""Turns text into vectors with a local model. CPU only, no network."""
from __future__ import annotations

from functools import cached_property
from pathlib import Path

import numpy as np

from .. import settings
from ..errors import KnowledgeError
from ..files import sha256_file

MODEL_NAME = "BAAI/bge-small-en-v1.5 (int8 ONNX)"
DIMENSION = 384
_MODEL_FILE = "model_quantized.onnx"
_MAX_TOKENS = 512
# The model's authors recommend this prefix for questions, and none for passages.
_QUESTION_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder:
    """Cheap to create: the model loads on first use, so keyword search never needs it."""

    def __init__(self, model_dir: Path | None = None):
        self.model_dir = model_dir or settings.model_dir()

    @property
    def _model_path(self) -> Path:
        path = self.model_dir / _MODEL_FILE
        if not path.is_file():
            raise KnowledgeError(f"the embedding model is not installed ({path})", "run: uv run rag fetch-model")
        return path

    @cached_property
    def fingerprint(self) -> str:
        return sha256_file(self._model_path)[:16]

    @cached_property
    def _tokenizer(self):
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(self.model_dir / "tokenizer.json"))
        tokenizer.enable_truncation(_MAX_TOKENS)
        tokenizer.no_padding()
        return tokenizer

    @cached_property
    def _session(self):
        import onnxruntime as ort

        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = settings.embedding_threads()
        return ort.InferenceSession(str(self._model_path), options, providers=["CPUExecutionProvider"])

    def embed_question(self, question: str) -> np.ndarray:
        return self._embed([_QUESTION_PREFIX + question])[0]

    def _embed(self, texts: list[str]) -> np.ndarray:
        encoded = self._tokenizer.encode_batch(texts)
        ids = np.zeros((len(encoded), max(len(e.ids) for e in encoded)), dtype=np.int64)
        mask = np.zeros_like(ids)
        for i, e in enumerate(encoded):
            ids[i, : len(e.ids)] = e.ids
            mask[i, : len(e.ids)] = 1
        output = self._session.run(
            None, {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)})[0]
        vectors = output[:, 0, :]  # this model's sentence vector is its first token
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)
