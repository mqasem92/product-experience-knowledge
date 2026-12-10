"""PDF discovery, text extraction and section-aware chunking. No LLM involved."""
from __future__ import annotations

import hashlib
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pypdfium2 as pdfium

from . import config


# --------------------------------------------------------------------------- discovery
@dataclass
class SourceFile:
    rel_path: str            # relative to docs dir; zip members: "a/b.zip!/member.pdf"
    collection: str          # top-level folder (product family)
    sig: str                 # cheap change signature (size + mtime, or size + CRC for zip members)
    read: Callable[[], bytes] = field(repr=False)


def scan(docs_dir: Path) -> list[SourceFile]:
    out: list[SourceFile] = []
    for p in sorted(docs_dir.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        rel = p.relative_to(docs_dir).as_posix()
        collection = rel.split("/")[0] if "/" in rel else "(root)"
        low = p.name.lower()
        if low.endswith(".pdf"):
            st = p.stat()
            out.append(SourceFile(rel, collection, f"{st.st_size}:{st.st_mtime_ns}", p.read_bytes))
        elif low.endswith(".zip"):
            with zipfile.ZipFile(p) as zf:
                for info in zf.infolist():
                    if info.is_dir() or not info.filename.lower().endswith(".pdf"):
                        continue
                    if info.filename.startswith("__MACOSX/") or Path(info.filename).name.startswith("."):
                        continue
                    out.append(SourceFile(
                        f"{rel}!/{info.filename}", collection, f"{info.file_size}:{info.CRC:08x}",
                        (lambda zp=p, name=info.filename: zipfile.ZipFile(zp).read(name)),
                    ))
    return out


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------- text helpers
_WS = re.compile(r"\s+")


def norm(s: str) -> str:
    return _WS.sub(" ", unicodedata.normalize("NFKC", s)).strip().lower()


_FOOTER = re.compile(r"^(?:\d{1,4}|[ivxlc]{1,6})(?:\s+\S.{0,110})?$|^.{1,110}\S\s+(?:\d{1,4}|[ivxlc]{1,6})$")
_SPACED_CHAPTER = re.compile(r"^C h a p t e r \d+\s*$|^A p p e n d i x [A-Z]\s*$")
_BULLET = re.compile(r"^(?:[•▪◦●\-–]|\d{1,2}\.|[a-z]\.)\s")


def clean_page(raw: str) -> list[str]:
    """Return page lines. Trailing spaces are KEPT: pdfium emits them on soft-wrapped lines."""
    s = raw.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\x02", "").replace("\xad", "").replace("\ufffe", "").replace("\xa0", " ")
    lines = [ln for ln in s.split("\n") if ln.strip()]
    if lines and _FOOTER.match(lines[-1].strip()):   # footer "Section 41" / "42 Chapter 1: X" / "41"
        lines.pop()
    return [ln for ln in lines if not _SPACED_CHAPTER.match(ln.strip())]


def to_paragraphs(lines: list[str]) -> list[str]:
    """Re-flow soft-wrapped PDF lines into paragraphs; headings / table cells / bullets stay separate."""
    paras: list[str] = []
    cur, prev_raw = "", ""
    for ln in lines:
        t = _WS.sub(" ", ln).strip()
        if cur and prev_raw.endswith(" ") and not cur.endswith((".", ":", "?", "!")) and not _BULLET.match(t):
            cur = f"{cur} {t}"
        else:
            if cur:
                paras.append(cur)
            cur = t
        prev_raw = ln
    if cur:
        paras.append(cur)
    return paras


# --------------------------------------------------------------------------- PDF parsing
@dataclass
class Section:
    path: str      # breadcrumb "Chapter 1: Mappings > Mapping configuration > Defining a mapping"
    skip: bool


@dataclass
class ParsedDoc:
    title: str
    pages: int
    chunks: list[dict]


def _doc_title(pdf: pdfium.PdfDocument, filename: str) -> str:
    t = (pdf.get_metadata_dict().get("Title") or "").strip()
    if not t:
        return Path(filename).stem
    t = re.sub(r"\s*-\s*\((?:English|en)\)\s*$", "", t)
    t = re.sub(r"^Informatica\s+", "", t)
    return unicodedata.normalize("NFKC", t)


def parse_pdf(data: bytes, filename: str) -> ParsedDoc:
    pdf = pdfium.PdfDocument(data)
    try:
        n = len(pdf)
        title = _doc_title(pdf, filename)

        # Outline -> list of (page_idx, level, title)
        toc: list[tuple[int, int, str]] = []
        for b in pdf.get_toc(max_depth=8):
            dest = b.get_dest()
            idx = dest.get_index() if dest is not None else None
            t = unicodedata.normalize("NFKC", b.get_title() or "").strip()
            if idx is not None and t and 0 <= idx < n:
                toc.append((idx, b.level, t))

        sections: list[Section] = []
        by_page: dict[int, list[tuple[int, str, int]]] = {}  # page -> [(level, title, section_idx)]
        stack: list[str] = []
        skip_top = False
        for idx, level, t in toc:
            del stack[level:]
            stack.append(t)
            if level == 0:
                skip_top = norm(t) in config.SKIP_SECTIONS
            sections.append(Section(" > ".join(stack), skip_top))
            by_page.setdefault(idx, []).append((level, t, len(sections) - 1))

        first_content_page = min((i for i, _, _ in toc), default=0)
        cur_sec = -1  # -1 = no outline / front matter
        blocks: list[tuple[int, int, str]] = []  # (section_idx, page_no_1based, paragraph)

        for pg in range(n):
            if pg < first_content_page:
                continue  # cover + copyright pages
            page = pdf[pg]
            tp = page.get_textpage()
            lines = clean_page(tp.get_text_bounded())
            tp.close()
            page.close()

            pending = by_page.get(pg, [])
            # locate each outline heading on the page; unmatched headings start at top of page
            starts: list[tuple[int, int]] = []  # (line_idx, section_idx)
            li = 0
            for _, t, s_idx in pending:
                target = norm(t)
                found = None
                for j in range(li, len(lines)):
                    a = norm(lines[j])
                    if a == target or (j + 1 < len(lines) and norm(lines[j] + " " + lines[j + 1]) == target):
                        found = j
                        break
                if found is None:
                    starts.append((li if starts else 0, s_idx))
                else:
                    starts.append((found, s_idx))
                    li = found + 1
            starts.sort(key=lambda x: x[0])

            # split page lines into section segments
            cuts = [(0, cur_sec)] + starts
            for k, (start, s_idx) in enumerate(cuts):
                end = cuts[k + 1][0] if k + 1 < len(cuts) else len(lines)
                seg = lines[start:end]
                if seg and not (s_idx >= 0 and sections[s_idx].skip):
                    for para in to_paragraphs(seg):
                        blocks.append((s_idx, pg + 1, para))
                cur_sec = s_idx

        return ParsedDoc(title, n, _pack(blocks, sections))
    finally:
        pdf.close()


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.;:!?])\s+", text):
        while len(sent) > limit:  # pathological: no sentence breaks
            cut = sent.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            parts.append((cur + " " + sent[:cut]).strip() if cur else sent[:cut])
            cur, sent = "", sent[cut:].lstrip()
        if cur and len(cur) + 1 + len(sent) > limit:
            parts.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return parts


def _pack(blocks: list[tuple[int, int, str]], sections: list[Section]) -> list[dict]:
    """Greedy packing of paragraphs into chunks that respect section boundaries.

    A new chunk starts at every section boundary unless the running chunk is still tiny (< MIN chars),
    in which case short sibling sections are merged. A merged chunk is labelled with the section that
    contributes the most text.
    """
    chunks: list[dict] = []
    cur: list[str] = []
    weight: dict[int, int] = {}
    cur_len = 0
    last_sec = None
    p0 = p1 = 0

    def flush():
        nonlocal cur, cur_len, weight
        if cur:
            best = max(weight, key=lambda k: weight[k])
            sec = sections[best].path if best >= 0 else ""
            chunks.append({"section": sec, "page_start": p0, "page_end": p1, "text": "\n".join(cur)})
        cur, cur_len, weight = [], 0, {}

    for s_idx, page, para in blocks:
        for piece in _split_long(para, config.CHUNK_MAX_CHARS):
            new_section = bool(cur) and s_idx != last_sec
            if cur and (cur_len + len(piece) + 1 > config.CHUNK_MAX_CHARS
                        or (new_section and cur_len >= config.CHUNK_MIN_CHARS)):
                flush()
            if not cur:
                p0 = page
            cur.append(piece)
            cur_len += len(piece) + 1
            weight[s_idx] = weight.get(s_idx, 0) + len(piece)
            p1 = page
            last_sec = s_idx
    flush()
    return chunks
