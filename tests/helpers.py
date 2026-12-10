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
    name = "fake"
    fingerprint = "fake-model"
    dimension = 64

    def __init__(self):
        self.embedded: list[str] = []  # the passages it was asked for

    def embed_passage(self, title: str, section: str, text: str) -> np.ndarray:
        self.embedded.append(text)
        return self.embed_question(text)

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
        con.execute("INSERT INTO document_locations VALUES (?, ?, ?, ?)", (doc, "docs", f"shelf/{name}", "Shelf"))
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
        build_index(folder / "index.sqlite", kb, documents, kb.versions.next_number())
        return kb.versions.publish(folder, {"reason": "test"})


def make_kb(home, kb_id="garden", documents=GARDEN) -> KnowledgeBase:
    kb = KnowledgeBase.create(home, kb_id, kb_id.title())
    publish(kb, documents)
    return kb


def make_pdf(pages: list[list[str]], title: str = "", headings: list[tuple[str, int]] = ()) -> bytes:
    """A small real PDF. `pages`: lines of text. `headings`: bookmarks, as (heading, page counted from 0)."""
    objects = {1: "<< /Type /Catalog /Pages 2 0 R /Outlines 4 0 R >>",
               3: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>", 5: f"<< /Title ({title}) >>"}
    page_ids = [10 + 2 * i for i in range(len(pages))]
    for n, lines in zip(page_ids, pages):
        text = "BT /F1 12 Tf 50 750 Td 16 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
        objects[n] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {n + 1} 0 R "
                      "/Resources << /Font << /F1 3 0 R >> >> >>")
        objects[n + 1] = f"<< /Length {len(text)} >>\nstream\n{text}\nendstream"
    kids = " ".join(f"{n} 0 R" for n in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>"
    marks = [10 + 2 * len(pages) + i for i in range(len(headings))]
    objects[4] = f"<< /First {marks[0]} 0 R /Last {marks[-1]} 0 R /Count {len(marks)} >>" if marks else "<< >>"
    for i, (heading, page) in enumerate(headings):
        following = f"/Next {marks[i + 1]} 0 R " if i + 1 < len(marks) else ""
        objects[marks[i]] = f"<< /Title ({heading}) /Parent 4 0 R {following}/Dest [{page_ids[page]} 0 R /Fit] >>"
    out, table = b"%PDF-1.4\n", ""
    for n in sorted(objects):
        table += f"{n} 1\n{len(out):010d} 00000 n \n"
        out += f"{n} 0 obj\n{objects[n]}\nendobj\n".encode("latin-1")
    end = (f"xref\n0 1\n0000000000 65535 f \n{table}trailer\n<< /Size {max(objects) + 1} /Root 1 0 R /Info 5 0 R >>\n"
           f"startxref\n{len(out)}\n%%EOF\n")
    return out + end.encode("latin-1")
