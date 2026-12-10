"""Small invented knowledge bases. No real product, no model and no network needed."""
from __future__ import annotations

import hashlib
import re

import numpy as np

from knowledge_engine.indexing import references, store
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase

GARDEN = {"roses.pdf": ["Prune roses in winter to keep them healthy.", "Water roses early in the morning.",
                        "Use the ROSE_FOOD_XL mix every spring."],
          "tools.pdf": ["Keep pruning shears sharp and clean.", "Store tools in a dry shed."]}


class FakeEmbedder:
    """Deterministic: texts sharing words get similar vectors."""
    fingerprint = "fake-model"
    dimension = 64

    def embed_question(self, question: str) -> np.ndarray:
        v = np.full(self.dimension, 1e-3, dtype=np.float32)
        for word in re.findall(r"\w+", question.lower()):
            v[hashlib.sha256(word.encode()).digest()[0] % self.dimension] += 1
        return v / np.linalg.norm(v)


def build_index(path, kb, documents: dict[str, list[str]], number=1):
    embedder = FakeEmbedder()
    con = store.create(path)
    con.execute("INSERT INTO sources VALUES ('docs', 'folder', 'Documents', NULL)")
    for name, texts in documents.items():
        key = references.document_key("docs", name)
        doc = con.execute(
            "INSERT INTO documents(key, source_id, title, name, media_type, content_sha256) VALUES (?, 'docs', ?, ?, ?, ?)",
            (key, name.split(".")[0].title(), name, "application/pdf", key)).lastrowid
        con.execute("INSERT INTO document_locations VALUES (?, ?, ?)", (doc, f"shelf/{name}", "Shelf"))
        for i, (text, passage) in enumerate(zip(texts, references.passage_keys(key, texts))):
            pid = con.execute("INSERT INTO passages(key, document_id, ord, title, section, text, page_start, page_end) "
                              "VALUES (?,?,?,?,?,?,?,?)", (passage, doc, i, name, f"Part {i + 1}", text, i + 1, i + 1)).lastrowid
            con.execute("INSERT INTO vectors VALUES (?, ?)", (pid, embedder.embed_question(text).astype(np.float16).tobytes()))
    store.write_meta(con, schema_version=store.SCHEMA_VERSION, kb_id=kb.id, kb_uid=kb.uid, version=number,
                     model_fingerprint=embedder.fingerprint, vector_dimension=embedder.dimension,
                     synced_at="2026-01-02T03:04:05")
    con.commit()
    con.close()


def publish(kb: KnowledgeBase, documents=GARDEN):
    with kb.versions.candidate() as folder:
        build_index(folder / "index.sqlite", kb, documents)
        return kb.versions.publish(folder, {"reason": "test"})


def make_kb(home, kb_id="garden", documents=GARDEN) -> KnowledgeBase:
    kb = KnowledgeBase.create(home, kb_id, kb_id.title())
    publish(kb, documents)
    return kb
