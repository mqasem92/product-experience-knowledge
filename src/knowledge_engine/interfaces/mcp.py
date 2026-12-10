"""The MCP server: lets an AI assistant search the knowledge bases. docs/MCP-REFERENCE.md describes it for users.

    python -m knowledge_engine.interfaces.mcp

JSON-RPC 2.0, one message per line on standard input and output. Reads knowledge bases and never changes them.
"""
from __future__ import annotations

import json
import sys
import threading
import traceback

from .. import __version__
from ..errors import KnowledgeError
from ..indexing import store
from ..lifecycle.knowledge_base import KnowledgeBase
from ..retrieval.formatting import format_passages, format_results
from ..retrieval.library import MAX_SEARCHED, Library
from ..retrieval.search import MODES
from .streams import use_utf8

NAME = "product-knowledge"
_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")  # newest first
_MAX_RESULTS = 15
_MAX_NEIGHBORS = 3
_MAX_TOKENS = 20_000
_MAX_LISTED = 200

_INSTRUCTIONS = """Official product documentation, stored on this computer. Use it for questions about the products below \
rather than answering from memory.
- search_knowledge: name the product in knowledge_bases. For a question about several products, name them all.
- Answer only from the passages returned, and cite them (file and page, or URL). If they do not answer the question, say so.
- read_passage gives more text around a passage."""


class InvalidArguments(Exception):
    """The caller can correct this."""


class Server:
    def __init__(self, library: Library | None = None):
        self.library = library or Library()
        self._tools = {"search_knowledge": self._search, "read_passage": self._read,
                       "list_knowledge_bases": self._list}

    # ------------------------------------------------------------ tools
    def _installed(self) -> str:
        lines = [f"- {kb.id}: {kb.description or kb.title}" + (f" Also called: {', '.join(kb.aliases)}." if kb.aliases else "")
                 for kb in self.library.all()]
        return "Knowledge bases:\n" + ("\n".join(lines) or "- none yet")

    def tools(self) -> list[dict]:
        def tool(name, title, description, properties, required=()):
            return {"name": name, "title": title, "description": description,
                    "inputSchema": {"type": "object", "properties": properties, "required": list(required)},
                    "annotations": {"readOnlyHint": True, "openWorldHint": False}}

        return [
            tool("search_knowledge", "Search product documentation",
                 "Search official product documentation. Returns passages with their source and a reference (ref).\n"
                 + self._installed(), {
                     "query": {"type": "string", "description": "A question or keywords, in English. Use the product's own terms."},
                     "knowledge_bases": {
                         "type": "array", "items": {"type": "string"}, "maxItems": MAX_SEARCHED,
                         "description": f"Which to search, for example [\"{next(iter(self.library.ids()), 'name')}\"]. Several "
                                        "only if the question is about several products. If left out and it is not clear "
                                        "which is meant, nothing is searched."},
                     "k": {"type": "integer", "minimum": 1, "maximum": _MAX_RESULTS, "default": 5,
                           "description": "Passages per knowledge base"},
                     "mode": {"type": "string", "enum": list(MODES), "default": "hybrid",
                              "description": "keyword for exact names and error codes; otherwise leave it"},
                     "collection": {"type": "string", "description": "Only collections whose name contains this"},
                     "document": {"type": "string", "description": "Only documents whose name or title contains this"},
                     "max_tokens": {"type": "integer", "minimum": 200, "maximum": _MAX_TOKENS,
                                    "description": "Limit for the answer. Default: 2500, and 1500 for each further knowledge base"},
                 }, ["query"]),
            tool("read_passage", "Read a passage",
                 "Read a passage found by search_knowledge, with the passages before and after it.", {
                     "reference": {"type": "string", "description": "The ref of a search result"},
                     "neighbors": {"type": "integer", "minimum": 0, "maximum": _MAX_NEIGHBORS, "default": 1,
                                   "description": "How many passages before and after"},
                 }, ["reference"]),
            tool("list_knowledge_bases", "List knowledge bases",
                 "List the knowledge bases, or the documents of one.", {
                     "knowledge_base": {"type": "string", "description": "List the documents of this one"},
                     "collection": {"type": "string", "description": "Only collections whose name contains this"}}),
        ]

    def _search(self, a: _Arguments) -> str:
        question = a.text("query", required=True)
        chosen = self.library.choose(question, a.texts("knowledge_bases"))
        results = self.library.search(
            chosen, question, k=a.number("k", 5, 1, _MAX_RESULTS), mode=a.choice("mode", MODES, "hybrid"),
            collection=a.text("collection"), document=a.text("document"))
        return format_results(results, a.number("max_tokens", 0, 200, _MAX_TOKENS))

    def _read(self, a: _Arguments) -> str:
        passages = self.library.read(a.text("reference", required=True), a.number("neighbors", 1, 0, _MAX_NEIGHBORS))
        return format_passages(passages, max_tokens=_MAX_TOKENS)

    def _list(self, a: _Arguments) -> str:
        name = a.text("knowledge_base")
        if name:
            return "\n\n".join(self._documents(kb, a.text("collection")) for kb in self.library.choose("", [name]))
        if not self.library.ids():
            return "There are no knowledge bases yet. Create one with: kb create <name>"
        parts = []
        for kb in self.library.all():
            version = kb.versions.current()
            parts.append(f"{kb.id}: {kb.title}" + (f" (also: {', '.join(kb.aliases)})" if kb.aliases else "")
                         + (f"\n  {kb.description}" if kb.description else "")
                         + f"\n  {_summary(version.info()) if version else 'nothing indexed yet'}")
        return "\n".join(parts)

    @staticmethod
    def _documents(kb: KnowledgeBase, collection: str | None) -> str:
        version = kb.versions.current()
        if version is None:
            return f"{kb.id}: nothing indexed yet"
        con = store.open_readonly(version.index)
        try:
            rows = con.execute(
                "SELECT d.name, d.title, d.pages, d.url, min(l.collection) AS collection FROM documents d "
                "JOIN document_locations l ON l.document_id = d.id WHERE ? IS NULL OR instr(lower(l.collection), lower(?)) > 0 "
                "GROUP BY d.id ORDER BY collection, d.name", (collection, collection)).fetchall()
        finally:
            con.close()
        sizes: dict[str, int] = {}
        for r in rows:
            sizes[r["collection"] or "No collection"] = sizes.get(r["collection"] or "No collection", 0) + 1
        if len(rows) > _MAX_LISTED and len(sizes) > 1:
            names = "; ".join(f"{name} ({n})" for name, n in sizes.items())
            return f"{kb.id}: {len(rows)} documents. To list them, name a collection. Documents in each:\n{names}"
        lines, current = [f"{kb.id}: {len(rows)} documents"], object()
        for r in rows[:_MAX_LISTED]:
            if r["collection"] != current:
                current = r["collection"]
                lines.append(f"\n{current or 'No collection'}")
            pages = f", {r['pages']} pages" if r["pages"] else ""
            lines.append(f"- {r['url'] or r['name']}: {r['title']}{pages}")
        if len(rows) > _MAX_LISTED:
            lines.append(f"... and {len(rows) - _MAX_LISTED} more; use collection to see them")
        return "\n".join(lines)

    # ------------------------------------------------------------ protocol
    def call(self, name: str, arguments: dict) -> dict:
        """A tool's result. Problems are told to the assistant, so that it can correct them."""
        try:
            text, failed = self._tools[name](_Arguments(arguments)), False
        except KnowledgeError as e:
            text, failed = f"{e}\n{e.hint}".strip(), True
        except InvalidArguments as e:
            text, failed = str(e), True
        except Exception as e:
            traceback.print_exc(file=sys.stderr)
            text, failed = f"Something went wrong: {e}", True
        return {"content": [{"type": "text", "text": text}], "isError": failed}

    def handle(self, message: object) -> dict | None:
        """The answer to a message; None if it needs none."""
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            if isinstance(message, dict) and ("result" in message or "error" in message):
                return None  # an answer to something we never asked
            return _error(None, -32600, "Invalid request")
        if "id" not in message:
            return None  # a notification
        method, params = message["method"], message.get("params") or {}
        if not isinstance(params, dict):
            return _error(message["id"], -32602, "params must be an object")
        if method == "initialize":
            asked = params.get("protocolVersion")
            result = {"protocolVersion": asked if asked in _PROTOCOLS else _PROTOCOLS[0],
                      "capabilities": {"tools": {}}, "serverInfo": {"name": NAME, "version": __version__},
                      "instructions": f"{_INSTRUCTIONS}\n{self._installed()}"}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": self.tools()}
        elif method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments") or {}
            if name not in self._tools:
                return _error(message["id"], -32602, f"Unknown tool: {name}")
            result = self.call(name, arguments)
        else:
            return _error(message["id"], -32601, f"Method not found: {method}")
        return {"jsonrpc": "2.0", "id": message["id"], "result": result}


class _Arguments:
    """Checked arguments of a tool. Forgiving about form ("5" for 5, one name for a list), strict about meaning."""

    def __init__(self, values: object):
        if not isinstance(values, dict):
            raise InvalidArguments("arguments must be an object")
        self._values = values

    def text(self, name: str, required: bool = False) -> str | None:
        value = self._values.get(name)
        if isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if value is not None and not isinstance(value, str):
            raise InvalidArguments(f"{name} must be text")
        value = (value or "").strip()
        if required and not value:
            raise InvalidArguments(f"{name} is missing")
        return value or None

    def texts(self, name: str) -> list[str]:
        value = self._values.get(name) or []
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise InvalidArguments(f"{name} must be a list of names")
        return [v.strip() for v in value if v.strip()]

    def number(self, name: str, default: int, lowest: int, highest: int) -> int:
        value = self._values.get(name)
        if value is None:
            return default
        try:
            if isinstance(value, bool):
                raise ValueError
            return max(lowest, min(int(value), highest))
        except (TypeError, ValueError, OverflowError):
            raise InvalidArguments(f"{name} must be a number") from None

    def choice(self, name: str, choices: tuple[str, ...], default: str) -> str:
        value = self._values.get(name) or default
        if value not in choices:
            raise InvalidArguments(f"{name} must be one of: {', '.join(choices)}")
        return value


def _summary(info: dict) -> str:
    return (f"version {info.get('version')}, {info.get('documents', '?')} documents, "
            f"published {str(info.get('published_at', ''))[:10]}")


def _error(message_id, code: int, text: str) -> dict:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": code, "message": text}}


def _warm_up(library: Library) -> None:
    """Load the model now, so that the first search does not wait for it."""
    try:
        library.embedder.embed_question("warm up")
    except Exception as e:
        print(f"{NAME}: {e}", file=sys.stderr)


def main() -> int:
    use_utf8()
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    out, sys.stdout = sys.stdout, sys.stderr  # nothing but messages may reach standard output
    server = Server()

    def send(answer: dict) -> None:
        out.write(json.dumps(answer, ensure_ascii=False) + "\n")
        out.flush()

    threading.Thread(target=_warm_up, args=(server.library,), daemon=True).start()
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except (json.JSONDecodeError, RecursionError):
            send(_error(None, -32700, "Parse error"))
            continue
        for part in message if isinstance(message, list) else [message]:
            try:
                answer = server.handle(part)
            except Exception as e:  # keep serving, whatever happens
                traceback.print_exc(file=sys.stderr)
                answer = _error(part.get("id") if isinstance(part, dict) else None, -32603, f"Internal error: {e}")
            if answer is not None:
                send(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
