import unicodedata

from knowledge_engine.indexing.references import document_key, document_of, passage_keys, split


def test_same_text_same_reference_wherever_it_moves():
    before = passage_keys("a" * 10, ["one", "two", "three"])
    after = passage_keys("a" * 10, ["new", "three", "two", "one"])
    assert set(before) < set(after)


def test_layout_changes_do_not_matter_but_wording_does():
    a, b, c = (passage_keys("a" * 10, [t])[0] for t in ("Press  Save\nnow", "Press Save now", "Press Save later"))
    assert a == b != c


def test_repeated_text_is_distinct_and_repeatable():
    keys = passage_keys("a" * 10, ["same", "same", "other", "same"])
    assert len(set(keys)) == 4
    assert keys == passage_keys("a" * 10, ["same", "same", "other", "same"])


def test_document_key_is_the_same_on_windows_and_macos():
    assert document_key("s", "a\\b.pdf") == document_key("s", "a/b.pdf")
    name = "Résumé.pdf"
    assert document_key("s", unicodedata.normalize("NFD", name)) == document_key("s", unicodedata.normalize("NFC", name))


def test_document_key_depends_on_source_and_exact_url():
    assert document_key("s", "a.pdf") != document_key("t", "a.pdf")
    assert document_key("s", "https://x.example/A") != document_key("s", "https://x.example/a")


def test_known_values():
    """Other projects store references. If this fails, existing references would break."""
    key = document_key("guides", "folder/file.pdf")
    assert (key, passage_keys(key, ["Some text."])) == ("e5441b18e8", ["e5441b18e8-13b4c5aecd1b"])


def test_parts():
    key = passage_keys("0123456789", ["x"])[0]
    assert split(f"kb:{key}") == ("kb", key)
    assert document_of(key) == "0123456789"
    assert document_of("1926") is None
