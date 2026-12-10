"""The MCP server: as an object, and as a real process the way an assistant runs it."""
import json
import os
import sqlite3
import subprocess
import sys

import pytest
from helpers import FakeEmbedder, make_kb, publish

from knowledge_engine.interfaces.mcp import Server
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.retrieval.library import Library

TOOLS = {"search_knowledge", "read_passage", "list_knowledge_bases"}


@pytest.fixture
def server(home):
    make_kb(home, "garden")
    make_kb(home, "kitchen", {"soup.pdf": ["Simmer the soup gently."]})
    s = Server(Library(FakeEmbedder(), home))
    yield s
    s.library.close()


def call(server, name, **arguments):
    """(text, failed)"""
    r = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    return r["result"]["content"][0]["text"], r["result"]["isError"]


# ------------------------------------------------------------------ tools
def test_tools_tell_what_is_installed(server):
    tools = {t["name"]: t for t in server.handle({"id": 1, "method": "tools/list"})["result"]["tools"]}
    assert set(tools) == TOOLS and all(t["annotations"]["readOnlyHint"] for t in tools.values())
    assert "- garden: Garden" in tools["search_knowledge"]["description"]
    r = server.handle({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})["result"]
    assert r["protocolVersion"] == "2025-06-18" and "- kitchen: Kitchen" in r["instructions"]
    assert server.handle({"id": 1, "method": "initialize", "params": {"protocolVersion": "1999"}})["result"]["protocolVersion"]


def test_search_one(server):
    text, failed = call(server, "search_knowledge", query="soup", knowledge_bases=["kitchen"], mode="keyword")
    assert not failed and "## Kitchen (kitchen, version 1)" in text and "ref=kitchen:" in text and "garden" not in text


def test_search_several(server):
    text, failed = call(server, "search_knowledge", query="soup roses", knowledge_bases=["garden", "kitchen"], mode="keyword")
    assert not failed and "## Garden" in text and "## Kitchen" in text


def test_search_without_a_choice_searches_nothing(server):
    text, failed = call(server, "search_knowledge", query="how do I simmer soup?")
    assert failed and "Nothing was searched" in text and "garden" in text and "kitchen" in text and "Simmer" not in text


def test_read_and_list(server):
    text, _ = call(server, "search_knowledge", query="roses morning", knowledge_bases=["garden"], mode="keyword", k=1)
    ref = text.split("ref=")[1].split()[0]
    assert "Water roses" in call(server, "read_passage", reference=ref, neighbors=0)[0]
    assert call(server, "read_passage", reference=ref)[0].count("ref=") == 3  # one before and one after
    text, _ = call(server, "list_knowledge_bases")
    assert "garden: Garden" in text and "version 1" in text and "kitchen" in text
    text, _ = call(server, "list_knowledge_bases", knowledge_base="garden")
    assert "2 documents" in text and "roses.pdf" in text and "Shelf" in text
    assert "0 documents" in call(server, "list_knowledge_bases", knowledge_base="garden", collection="attic")[0]


def test_many_documents_are_listed_by_collection(server, home, monkeypatch):
    con = sqlite3.connect(next((home / "garden").rglob("index.sqlite")))
    con.execute("UPDATE document_locations SET collection = 'Attic' WHERE document_id = (SELECT max(id) FROM documents)")
    con.commit()
    con.close()
    monkeypatch.setattr("knowledge_engine.interfaces.mcp._MAX_LISTED", 1)
    text, _ = call(server, "list_knowledge_bases", knowledge_base="garden")
    assert "name a collection" in text and "Shelf (1)" in text and "roses.pdf" not in text


@pytest.mark.parametrize("name, arguments, expected", [
    ("search_knowledge", {}, "query is missing"), ("search_knowledge", {"query": " "}, "query is missing"),
    ("search_knowledge", {"query": ["x"]}, "must be text"),
    ("search_knowledge", {"query": "x", "knowledge_bases": ["attic"]}, "available: garden, kitchen"),
    ("search_knowledge", {"query": "x", "knowledge_bases": [1]}, "list of names"),
    ("search_knowledge", {"query": "x", "knowledge_bases": ["garden"], "k": "many"}, "must be a number"),
    ("search_knowledge", {"query": "x", "knowledge_bases": ["garden"], "mode": "magic"}, "must be one of"),
    ("read_passage", {"reference": "garden:nothing"}, "no passage"), ("read_passage", {"reference": "attic:1"}, "no knowledge base"),
    ("list_knowledge_bases", {"knowledge_base": "attic"}, "available"), ("read_passage", {}, "is missing")])
def test_mistakes_are_explained_to_the_assistant(server, name, arguments, expected):
    text, failed = call(server, name, **arguments)
    assert failed and expected in text


def test_forgiving_about_form(server):
    text, failed = call(server, "search_knowledge", query="soup", knowledge_bases="kitchen", k="999", mode=None, max_tokens=1)
    assert not failed and "Simmer" in text


@pytest.mark.parametrize("message, code", [
    ({"id": 1, "method": "nope"}, -32601), ({"id": 1, "method": "tools/call", "params": {"name": "nope"}}, -32602),
    ({"id": 1, "method": "tools/call", "params": {"name": []}}, None), ({"id": 1}, -32600), ("text", -32600), (None, -32600),
    ({"id": 1, "method": "tools/list", "params": [1]}, -32602)])
def test_invalid_messages(server, message, code):
    if code is None:
        with pytest.raises(TypeError):  # the process turns it into an error; see below
            server.handle(message)
    else:
        assert server.handle(message)["error"]["code"] == code


def test_notifications_and_stray_answers_get_no_answer(server):
    assert server.handle({"method": "notifications/initialized"}) is None
    assert server.handle({"id": 5, "result": {}}) is None
    assert server.handle({"id": 5, "method": "ping"})["result"] == {}


def test_arguments_that_are_not_an_object(server):
    r = server.handle({"id": 1, "method": "tools/call", "params": {"name": "read_passage", "arguments": [1]}})
    assert r["result"]["isError"]


def test_no_knowledge_bases(home):
    s = Server(Library(FakeEmbedder(), home))
    assert "none yet" in s.handle({"id": 1, "method": "tools/list"})["result"]["tools"][0]["description"]
    assert call(s, "search_knowledge", query="x")[1] and "no knowledge bases yet" in call(s, "list_knowledge_bases")[0]


# ------------------------------------------------------------------ the process
class Process:
    def __init__(self, home):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        self.p = subprocess.Popen([sys.executable, "-m", "knowledge_engine.interfaces.mcp"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  env={**env, "KB_HOME": str(home), "PYTHONUTF8": "0"})

    def send(self, data: bytes) -> dict:
        self.p.stdin.write(data + b"\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        assert line.endswith(b"\n") and not line.endswith(b"\r\n")
        return json.loads(line.decode("utf-8"))

    def search(self, query, **arguments):
        r = self.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "search_knowledge", "arguments": {"query": query, "mode": "keyword", **arguments}}}).encode())
        return r["result"]["content"][0]["text"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=20)
        self.p.stdout.close()


@pytest.fixture
def process(home):
    p = Process(home)
    yield p
    p.close()
    assert p.p.returncode == 0


def test_every_character_survives(home, process):
    text = "Tree ├── “quotes” – 日本語 🌹 ﬁne   end"
    make_kb(home, documents={"a.pdf": [text]})
    assert text in process.search("日本語 tree")


def test_survives_anything(home, process):
    make_kb(home)
    for junk in (b"not json", b"[", b"5", b"null", b'"x"', b'{"id": 1, "method": "tools/call", "params": {"name": []}}',
                 b'\xff\xfe{"id"', b"[" * 5000, b'{"id": 1, "method": "ping", "params": "x"}'):
        assert "error" in process.send(junk)
    assert "roses" in process.search("roses")


def test_updates_reach_a_running_server(home, process):
    """Also on Windows, where files in use cannot be replaced. No restart is needed."""
    garden = make_kb(home, "garden")
    assert "No matching" in process.search("tulips")
    publish(garden, {"tulips.pdf": ["Plant tulips in autumn."]})
    assert "version 2" in (answer := process.search("tulips")) and "Plant tulips" in answer
    make_kb(home, "kitchen", {"soup.pdf": ["Simmer the soup."]})
    assert "Simmer" in process.search("soup", knowledge_bases=["kitchen"])
    garden.versions.switch_to(1)
    assert "No matching" in process.search("tulips", knowledge_bases=["garden"])
    for n in range(4):  # old versions are cleaned up underneath it
        publish(garden, {"tulips.pdf": [f"Plant {n} tulips in autumn."]})
        KnowledgeBase.load(garden.folder).versions.clean_up(3)
        assert f"Plant {n} tulips" in process.search("tulips", knowledge_bases=["garden"])
