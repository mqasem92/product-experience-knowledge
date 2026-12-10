"""The architecture's rules (docs/ARCHITECTURE.md), enforced."""
import ast
import re
from pathlib import Path

import pytest

import knowledge_engine

ENGINE = Path(knowledge_engine.__file__).parent
FILES = sorted(ENGINE.rglob("*.py"))
PRODUCTS = ["informatica", "idmc", "iics", "cdgc", "mulesoft", "anypoint", "dataweave", "salesforce", "data 360", "data360",
            "data cloud", "tableau", "customer 360"]
# package -> packages it may use. Modules at the top level (files, errors, settings) may be used by all.
MAY_USE = {"indexing": set(), "lifecycle": {"indexing"}, "retrieval": {"indexing", "lifecycle"},
           "evaluation": {"indexing", "retrieval"}, "sources": set(), "parsing": set(),
           "syncing": {"indexing", "lifecycle", "retrieval", "evaluation", "sources", "parsing"},
           "interfaces": {"indexing", "lifecycle", "retrieval", "evaluation", "sources", "syncing"}}


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.relative_to(ENGINE).as_posix())
def test_engine_names_no_product(path):
    text = path.read_text(encoding="utf-8").lower()
    assert [p for p in PRODUCTS if re.search(rf"\b{re.escape(p)}\b", text)] == []


def _imports(path):
    """Absolute names imported by a file, with relative imports resolved."""
    package = ("knowledge_engine", *path.relative_to(ENGINE).parent.parts)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ".".join(package[: len(package) - node.level + 1]) if node.level else ""
            module = ".".join(x for x in (base, node.module) if x)
            yield from (f"{module}.{a.name}" for a in node.names)


@pytest.mark.parametrize("package", MAY_USE)
def test_packages_use_only_what_they_may(package):
    for path in (ENGINE / package).rglob("*.py"):
        for name in _imports(path):
            parts = name.split(".")
            if parts[0] == "knowledge_engine" and len(parts) > 1 and parts[1] in MAY_USE:
                assert parts[1] == package or parts[1] in MAY_USE[package], f"{path.name} uses {name}"


def test_every_package_has_a_rule():
    assert {p.parent.name for p in ENGINE.glob("*/__init__.py")} == set(MAY_USE)


USES_THE_NETWORK = {"model_download.py", "web.py"}


def test_nothing_else_uses_the_network():
    for path in FILES:
        if path.name in USES_THE_NETWORK:
            continue
        for name in _imports(path):
            assert name.split(".")[0] not in {"socket", "http", "requests"} and not name.startswith("urllib.request"), path


def test_only_settings_reads_environment_variables():
    for path in FILES:
        if path.name != "settings.py":
            assert "os.environ" not in path.read_text(encoding="utf-8"), path
