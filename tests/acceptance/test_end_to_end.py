"""Everything a user and another project do, as they do it: separate programs, the real embedding model, real files."""
import json
import os
import subprocess
import sys

import pytest

from knowledge_engine import settings

pytestmark = pytest.mark.acceptance


class Computer:
    """A folder of knowledge bases, used through commands and the MCP server, started from somewhere else."""

    def __init__(self, folder):
        self.home, self.elsewhere = folder / "knowledge bases", folder / "another project"
        self.elsewhere.mkdir(parents=True)
        self.env = {**os.environ, "KB_HOME": str(self.home), "KB_MODEL": str(settings.model_dir())}

    def _run(self, module, *args, **options):
        return subprocess.run([sys.executable, "-m", f"knowledge_engine.interfaces.{module}", *args], cwd=self.elsewhere,
                              env=self.env, capture_output=True, encoding="utf-8", timeout=120, **options)

    def kb(self, *args, code=0):
        done = self._run("cli", *map(str, args))
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout + done.stderr

    def ask(self, tool, **arguments):
        messages = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}]
        done = self._run("mcp", input="".join(json.dumps(m) + "\n" for m in messages))
        return json.loads(done.stdout.splitlines()[-1])["result"]["content"][0]["text"]

    def write(self, kb, name, text):
        (self.home / kb / "documents" / name).write_text(text, encoding="utf-8")


@pytest.fixture
def author(tmp_path):
    c = Computer(tmp_path / "author")
    for kb, subject in (("garden", "Roses need pruning in late winter. Water them early in the morning."),
                        ("kitchen", "Simmer the soup for an hour. Add café crème – but never let it boil.")):
        c.kb("create", kb)
        c.write(kb, "guide.md", f"# The {kb} guide\n\n{subject}\n")
        c.kb("sync", kb)
    return c


def test_two_products_from_documents_to_another_project(author, tmp_path):
    # searching by meaning, in one and in both
    assert "pruning" in author.kb("search", "when should I cut back my flowers", "--in", "garden", "--mode", "semantic")
    both = author.ask("search_knowledge", query="how long does it take", knowledge_bases=["garden", "kitchen"])
    assert "## Garden" in both and "## Kitchen" in both and "café crème –" in both
    assert "Nothing was searched" in author.ask("search_knowledge", query="how long does it take")

    # packages, in another project
    packages = tmp_path / "packages"
    for kb in ("garden", "kitchen"):
        author.kb("export", kb, "--to", packages)
    other = Computer(tmp_path / "other")
    for kb in ("garden", "kitchen"):
        assert "is valid" in other.kb("verify", packages / f"{kb}-v1.kb.zip")
        other.kb("install", packages / f"{kb}-v1.kb.zip")
    found = json.loads(other.kb("search", "roses", "--in", "garden", "--json"))["results"][0]["passages"][0]
    assert found["reference"] == json.loads(author.kb("search", "roses", "--in", "garden", "--json"))["results"][0]["passages"][0]["reference"]
    assert "pruning" in other.ask("read_passage", reference=found["reference"])
    assert "came in a package" in other.kb("sync", "garden", code=1)

    # an update for one, which leaves the other alone; then back again
    author.write("garden", "tulips.md", "# Tulips\n\nPlant tulips in autumn, before the first frost.\n")
    author.kb("sync", "garden")
    author.kb("export", "garden", "--to", packages)
    result = json.loads(other.kb("install", packages / "garden-v2.kb.zip", "--json"))
    assert (result["version"], result["previous"], result["changed"]) == (2, 1, True)
    assert "tulips.md" in other.ask("search_knowledge", query="tulips", knowledge_bases=["garden"])
    assert [s["version"] for s in json.loads(other.kb("status", "--json"))] == [2, 1]
    other.kb("rollback", "garden")
    assert "tulips.md" not in other.ask("search_knowledge", query="tulips", knowledge_bases=["garden"])
    other.kb("install", packages / "garden-v2.kb.zip")
    assert "older than what you have (version 2)" in other.kb("install", packages / "garden-v1.kb.zip", code=1)
    assert "No problems found" in other.kb("doctor")
