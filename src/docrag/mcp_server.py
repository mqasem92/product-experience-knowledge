"""Minimal, dependency-free MCP server (JSON-RPC 2.0 over stdio) exposing the retrieval engine to Claude Code.

Tools:  search_docs, read_chunk, list_documents
Run:    uv run --project <repo> rag-mcp      (registered in .mcp.json)
"""
from __future__ import annotations

import json
import sys
import threading
import time
import traceback

from . import __version__
from .search import MODES, Engine, est_tokens, format_hits
from .stdio import force_utf8

SERVER_INFO = {"name": "informatica-docs", "version": __version__}
DEFAULT_PROTOCOL = "2025-06-18"

TOOLS = [
    {
        "name": "search_docs",
        "description": (
            "Search the local Informatica product documentation (IDMC: Data Integration, Data Ingestion and "
            "Replication, Data Governance and Catalog, Data Marketplace, MDM/360 apps, Administrator, Monitor). "
            "Returns the most relevant passages with file name, PDF page numbers, section path and chunk id. "
            "Cite as 'file p.N'. Use specific product terms in the query."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Natural-language question or keywords"},
                "k": {"type": "integer", "description": "Number of passages (default 5, max 15)", "default": 5},
                "mode": {"type": "string", "enum": list(MODES), "default": "hybrid",
                         "description": "hybrid (default, best), keyword (exact terms/identifiers) or semantic"},
                "collection": {"type": "string",
                               "description": "Optional product-family filter (substring of top folder), "
                                              "e.g. 'Integration Cloud', 'Master Data', 'Governance'"},
                "document": {"type": "string",
                             "description": "Optional file-name/title substring filter, e.g. 'Mappings' or 'C360'"},
                "max_tokens": {"type": "integer", "description": "Output budget (default 2500)", "default": 2500},
            },
            "required": ["query"],
        },
    },
    {
        "name": "read_chunk",
        "description": "Read a passage by chunk id (from search_docs) together with its neighbouring passages "
                       "in the same document, to get more surrounding context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chunk_id": {"type": "integer"},
                "neighbors": {"type": "integer", "description": "Passages before/after (0-3, default 1)", "default": 1},
            },
            "required": ["chunk_id"],
        },
    },
    {
        "name": "list_documents",
        "description": "List the indexed documents (file, pages, chunks). Optional collection filter.",
        "inputSchema": {"type": "object", "properties": {"collection": {"type": "string"}}},
    },
]


class Server:
    def __init__(self):
        self._engine: Engine | None = None
        self._ready = threading.Event()
        self._err: Exception | None = None

    def _load(self):
        try:
            self._engine = Engine()
            self._engine.warmup()
        except Exception as e:  # surfaced on first tool call
            self._err = e
        finally:
            self._ready.set()

    @property
    def engine(self) -> Engine:
        self._ready.wait()
        if self._engine is None:  # startup failed (e.g. incompatible index): retry so a fix needs no restart
            try:
                self._engine, self._err = Engine(), None
            except Exception as e:
                self._err = e
                raise
        return self._engine

    # ------------------------------------------------------------------ tools
    def call(self, name: str, args: dict) -> str:
        if name == "search_docs":
            t = time.perf_counter()
            k = max(1, min(int(args.get("k", 5)), 15))
            hits = self.engine.search(args["query"], k=k, mode=args.get("mode", "hybrid"),
                                      collection=args.get("collection"), document=args.get("document"))
            txt = format_hits(hits, int(args.get("max_tokens", 2500)))
            ms = (time.perf_counter() - t) * 1000
            return f"{txt}\n\n({args.get('mode', 'hybrid')}, {len(hits)} hits, {ms:.0f} ms, ~{est_tokens(txt)} tokens)"
        if name == "read_chunk":
            n = max(0, min(int(args.get("neighbors", 1)), 3))
            hits = self.engine.read(int(args["chunk_id"]), n)
            return format_hits(hits, max_tokens=10**6) if hits else f"chunk {args['chunk_id']} not found"
        if name == "list_documents":
            docs = self.engine.documents(args.get("collection"))
            return "\n".join(f"{d['filename']} ({d['pages']}p, {d['n_chunks']} chunks): {d['title']}" for d in docs)
        raise KeyError(f"unknown tool {name}")

    # ------------------------------------------------------------------ JSON-RPC
    def handle(self, msg: dict) -> dict | None:
        method, mid = msg.get("method"), msg.get("id")
        if mid is None:  # notification (e.g. notifications/initialized) -> no response
            return None
        try:
            if method == "initialize":
                threading.Thread(target=self._load, daemon=True).start()
                proto = (msg.get("params") or {}).get("protocolVersion") or DEFAULT_PROTOCOL
                result = {"protocolVersion": proto, "capabilities": {"tools": {"listChanged": False}},
                          "serverInfo": SERVER_INFO}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                p = msg.get("params") or {}
                try:
                    text, is_err = self.call(p.get("name"), p.get("arguments") or {}), False
                except Exception as e:
                    traceback.print_exc(file=sys.stderr)
                    text, is_err = f"Error: {e}", True
                result = {"content": [{"type": "text", "text": text}], "isError": is_err}
            else:
                return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
            return {"jsonrpc": "2.0", "id": mid, "result": result}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}


def main():
    force_utf8(protocol=True)
    srv = Server()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            out.flush()
            continue
        msgs = msg if isinstance(msg, list) else [msg]
        for m in msgs:
            resp = srv.handle(m)
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()


if __name__ == "__main__":
    main()
