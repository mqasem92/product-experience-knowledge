"""The kb command as a user runs it: a separate process with the system's own text encoding."""
import json
import os
import subprocess
import sys

import pytest
from helpers import GARDEN, make_kb


@pytest.fixture
def kb(home):
    def run(*args):
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
        r = subprocess.run([sys.executable, "-m", "knowledge_engine.interfaces.cli", *args], capture_output=True,
                           env={**env, "KB_HOME": str(home), "PYTHONUTF8": "0"})
        return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8")
    return run


def test_search_and_read(kb, home):
    make_kb(home)
    code, out, _ = kb("search", "dry shed", "--mode", "keyword", "--json")
    hit = json.loads(out)["results"][0]["passages"][0]
    assert code == 0 and hit["citation"] == "tools.pdf p.2"
    code, out, _ = kb("read", hit["reference"])
    assert code == 0 and "Store tools in a dry shed." in out


def test_every_character_survives(kb, home):
    text = "Tree ├── └── “quotes” – 日本語 🌹 shed"
    make_kb(home, documents={"a.pdf": [text]})
    assert text in kb("search", "shed", "--mode", "keyword")[1]


def test_never_guesses_between_knowledge_bases(kb, home):
    make_kb(home, "one")
    assert kb("search", "roses", "--mode", "keyword")[0] == 0
    make_kb(home, "two")
    code, _, err = kb("search", "roses", "--mode", "keyword")
    assert code == 1 and "which knowledge base?" in err and "one (One); two (Two)" in err
    code, out, _ = kb("search", "roses", "--mode", "keyword", "--in", "two")
    assert code == 0 and "ref=two:" in out


def test_several_at_once(kb, home):
    make_kb(home, "one")
    make_kb(home, "two", {"fish.pdf": ["Feed the fish."]})
    code, out, _ = kb("search", "fish roses", "--mode", "keyword", "--in", "one", "--in", "two", "--json")
    results = json.loads(out)["results"]
    assert code == 0 and [r["knowledge_base"] for r in results] == ["one", "two"] and all(r["passages"] for r in results)
    assert kb("search", "fish in Two", "--mode", "keyword")[1].startswith("## Two (two, version 1)")


def test_independent_knowledge_bases(kb, home):
    make_kb(home, "one")
    make_kb(home, "two", {"fish.pdf": ["Feed the fish."]})
    assert "No matching" in kb("search", "fish", "--mode", "keyword", "--in", "one")[1]
    assert "fish.pdf" in kb("search", "fish", "--mode", "keyword", "--in", "two")[1]


@pytest.mark.parametrize("args, message", [
    (["search", "x", "--in", "nope"], "no knowledge base 'nope'"), (["read", "garden"], "not a complete passage reference"),
    (["read", "garden:123"], "no passage"), (["status", "nope"], "no knowledge base"), (["test"], "no test questions"),
    (["search", "x", "-k", "0"], "at least 1"), (["read", "other:1"], "no knowledge base 'other'")])
def test_errors_are_one_clear_message(kb, home, args, message):
    make_kb(home)
    code, _, err = kb(*args)
    assert code == 1 and message in err and "Traceback" not in err


def test_status(kb, home):
    make_kb(home)
    code, out, _ = kb("status", "--json")
    s = json.loads(out)[0]
    # this index was built by the tests' stand-in model, so the real one must be reported as a mismatch
    assert s["id"] == "garden" and s["documents"] == len(GARDEN) and code == 1 and not s["healthy"]
    assert "garden" in kb("status")[1]


def test_nothing_there(kb):
    assert kb("status")[0] == 0
    assert "no knowledge bases" in kb("search", "x")[2]


def test_wrong_usage(kb):
    assert kb()[0] == 2 and kb("dance")[0] == 2
