import pytest
from helpers import make_pdf

from knowledge_engine.parsing import ParseError, parse, parser_signature
from knowledge_engine.parsing.document import MAX_CHARACTERS, Block, divide


def markdown(text, name="file.md"):
    return parse(text.encode("utf-8"), name, "text/markdown", {})


def pdf(*args, settings=None, **kw):
    return parse(make_pdf(*args, **kw), "file.pdf", "application/pdf", settings or {})


LONG = "This sentence is here to fill the passage with text. " * 12  # more than MIN_CHARACTERS


# ------------------------------------------------------------------ dividing
def test_passages_are_never_too_long_and_lose_nothing():
    words = " ".join(f"word{i}" for i in range(3000))
    for text in (words, words.replace(" ", ". "), words.replace(" ", "\n"), "x" * 9000):
        for keep_lines in (False, True):
            passages = divide([Block(0, text, keep_lines=keep_lines)], ["S"])
            assert all(len(p.text) <= MAX_CHARACTERS for p in passages)
            assert "".join("".join(p.text for p in passages).split()) == "".join(text.split())


def test_short_sections_are_merged_and_long_ones_are_not():
    assert len(divide([Block(0, "short"), Block(1, "also short")], ["A", "B"])) == 1
    assert [p.section for p in divide([Block(0, LONG), Block(1, LONG)], ["A", "B"])] == ["A", "B"]


# ------------------------------------------------------------------ Markdown
def test_sections_come_from_headings():
    d = markdown(f"# Guide\n\n{LONG}\n\n## Install\n\n{LONG}\n\n### On Windows\n\n{LONG}\n\n## Use\n\n{LONG}\n")
    assert d.title == "Guide"
    assert [p.section for p in d.passages] == ["Guide", "Install", "Install > On Windows", "Use"]


@pytest.mark.parametrize("text, title", [
    ("---\ntitle: From front matter\n---\n# Heading\n\n" + LONG, "From front matter"),
    ('---\ntitle: "Quoted"\nx: 1\n---\n' + LONG, "Quoted"), ("# Heading\n\n" + LONG, "Heading"),
    ("Heading\n=======\n\n" + LONG, "Heading"), (LONG, "file")])
def test_title(text, title):
    d = markdown(text)
    assert d.title == title and "---" not in d.passages[0].text


def test_code_is_kept_exactly():
    code = "<a href='x'>\n    if a < b:   # [not](a-link)\n\n        <br>\n</a>"
    d = markdown(f"# T\n\nText before the code.\n\n```html\n{code}\n```\n\n- item:\n\n  ```\n  <b>in a list</b>\n  ```\n")
    assert code in d.passages[0].text and "<b>in a list</b>" in d.passages[0].text


def test_a_comment_in_code_is_not_a_heading():
    d = markdown(f"# T\n\n{LONG}\n\n```sh\n# not a heading\nrun\n```\n")
    assert {p.section for p in d.passages} == {"T"}


def test_html_and_links_become_text():
    d = markdown('# T\n\nSee [the guide](../guide.md) and [site](https://x.example/a). <b>Bold</b><br>next ![diagram](d.png)\n'
                 '<!-- hidden -->\nUse <your-user-name> and `<b>` here.\n\n'
                 '<table><tr><th>Name</th><th>Value</th></tr><tr><td>Port</td><td>8080</td></tr></table>\n')
    text = d.passages[0].text
    for expected in ("the guide and site (https://x.example/a)", "Bold\nnext diagram", "<your-user-name>", "`<b>`",
                     "Name | Value", "Port | 8080"):
        assert expected in text
    assert "hidden" not in text and "guide.md" not in text


def test_windows_line_ends_and_byte_order_mark_do_not_matter():
    text = f"# T\n\n{LONG}\n\n```\na\nb\n```\n"
    assert markdown(text).passages == markdown("﻿" + text.replace("\n", "\r\n")).passages


# ------------------------------------------------------------------ PDF
def test_pdf_sections_pages_and_title():
    d = pdf([["Cover page"], ["Installing", *[LONG[:80]] * 8], ["Using", *[LONG[:80]] * 8]], "Vendor Guide",
            [("Installing", 1), ("Using", 2)])
    assert (d.title, d.pages) == ("Vendor Guide", 3)
    assert [(p.section, p.page_start, p.page_end) for p in d.passages] == [("Installing", 2, 2), ("Using", 3, 3)]
    assert "Cover" not in d.passages[0].text


def test_pdf_boilerplate_sections_are_left_out():
    d = pdf([["Preface", *["About this book and its conventions."] * 5], ["Real", *["What you came for is here."] * 5]], "",
            [("Preface", 0), ("Real", 1)])
    assert d.title == "file" and {p.section for p in d.passages} == {"Real"}


def test_pdf_without_bookmarks():
    d = pdf([["Some text that is long enough to be used."], ["And more text on the following page."]])
    assert len(d.passages) == 1 and (d.passages[0].page_start, d.passages[0].page_end) == (1, 2)


def test_pdf_title_prefix_is_a_setting():
    pages = [["Some text that is long enough to be used."]]
    assert pdf(pages, "Vendor Guide", settings={"pdf": {"remove_title_prefix": "Vendor"}}).title == "Guide"


@pytest.mark.parametrize("data, reason", [
    (b"", "incomplete"), (b"no PDF", "incomplete"), (b"%PDF-1.4 junk %%EOF", "damaged"),
    (make_pdf([["Text."] * 30])[:-100], "incomplete"), (make_pdf([[]]), "almost no text")])
def test_unusable_pdf_is_explained(data, reason):
    with pytest.raises(ParseError, match=reason):
        parse(data, "x.pdf", "application/pdf", {})


def test_signature_follows_only_the_formats_own_settings():
    plain = parser_signature("application/pdf", {})
    assert plain == parser_signature("application/pdf", {"markdown": {"x": 1}})
    assert plain != parser_signature("application/pdf", {"pdf": {"x": 1}})


def test_lists_of_links_are_left_out():
    links = "- [Proxies](proxy.md)\n- [Ports](https://x.example/ports)\n"
    parsed = markdown(f"# T\n\n{LONG}\n\n## See Also\n\n{links}\n## Steps\n\n{links.replace('Ports', 'Keys')}").passages
    text = "\n".join(p.text for p in parsed)
    assert "Ports" not in text and "See Also" not in text and "Keys" in text
    assert "explained here" in markdown(f"# T\n\n{LONG}\n\n## See Also\n\n- [A](a.md) is explained here\n").passages[-1].text


def test_table_cells_with_paragraphs_stay_on_one_line():
    table = "<table><tr><td><p>Size</p></td><td><p>One</p><p>or two</p></td></tr><tr><td>Age</td><td>3</td></tr></table>"
    text = markdown(f"# T\n\n{LONG}\n\n{table}\n").passages[-1].text
    assert "Size | One or two" in text.replace("  ", " ") and "Age | 3" in text


def test_a_long_list_of_links_is_read_quickly():
    links = "- [A](a.md)\n" * 2000
    assert "the end" in markdown(f"# T\n\n{LONG}\n\n## See Also\n\n{links}- the end\n").passages[-1].text
