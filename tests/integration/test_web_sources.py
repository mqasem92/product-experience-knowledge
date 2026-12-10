"""Documentation on the web, against a site on this computer."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from helpers import FakeEmbedder

from knowledge_engine.errors import KnowledgeError
from knowledge_engine.interfaces import cli
from knowledge_engine.lifecycle.knowledge_base import KnowledgeBase
from knowledge_engine.retrieval.search import Searcher
from knowledge_engine.sources import WebSource, web, web_type
from knowledge_engine.sources.html import to_markdown
from knowledge_engine.sources.llms_txt import split_pages
from knowledge_engine.sources.web import Robots, boundary_of
from knowledge_engine.syncing.sync import ConfirmationNeeded, sync


class Site:
    def __init__(self):
        self.pages: dict[str, tuple[bytes, str]] = {}
        self.moved: dict[str, str] = {}
        self.failing: dict[str, int] = {}  # path -> status code
        self.requests: list[tuple[str, int, str]] = []  # path, status, user agent
        site = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                data, media_type = site.pages.get(self.path, (b"", ""))
                etag = f'"{hash(data)}"'
                if self.path in site.failing:
                    status = site.failing[self.path]
                elif self.path in site.moved:
                    status = 302
                elif self.path not in site.pages:
                    status = 404
                else:
                    status = 304 if self.headers.get("If-None-Match") == etag else 200
                site.requests.append((self.path, status, self.headers["User-Agent"]))
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", site.moved[self.path])
                if status == 200:
                    self.send_header("Content-Type", media_type)
                    self.send_header("ETag", etag)
                body = data if status == 200 else b""
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def put(self, path, text, media_type="text/plain; charset=utf-8"):
        self.pages[path] = (text.encode("utf-8"), media_type)

    def asked(self, *statuses):
        return [p for p, status, _ in self.requests if status in statuses and p != "/robots.txt"]


def page(title, words="soil and water"):
    body = f"How to care for {title}: {words}. " * 4
    return f"---\nproduct: Garden\n---\n\n# {title}\n\n> index, see: https://x/llms.txt\n\n{body}\n"


@pytest.fixture
def site(monkeypatch):
    monkeypatch.setattr(web, "PUBLIC_ONLY", False)
    monkeypatch.setattr(web, "PAUSE", 0.0)
    s = Site()
    s.put("/llms.txt", "# Docs\n\n## Guides\n- [Trees](/trees/llms.txt)\n- [Herbs](/herbs/llms.txt)\n- [Shop](https://shop.example.com/a.md)\n")
    for guide, names in {"trees": ["Oak", "Pine"], "herbs": ["Mint", "Sage"]}.items():
        links = "\n".join(f"- [{n}](/{guide}/{n.lower()}.md)" for n in names)
        s.put(f"/{guide}/llms.txt", f"# {guide}\n\n[all](/{guide}/llms-full.txt)\n\n{links}\n")
        s.put(f"/{guide}/llms-full.txt", "# All\n\n" + "".join(page(n) for n in names))
        for n in names:
            s.put(f"/{guide}/{n.lower()}.md", page(n, "from its own address"), "text/markdown")
    yield s
    s.server.shutdown()
    s.server.server_close()


class Garden:
    def __init__(self, home, site, **more):
        source = {"id": "docs", "type": "llms-txt", "url": f"{site.url}/llms.txt", "label": "Docs", **more}
        self.kb = KnowledgeBase.create(home, "garden", "Garden", sources=[source])
        self.embedder = FakeEmbedder()

    def sync(self, **options):
        self.embedder.embedded.clear()
        return sync(self.kb, self.embedder, **options)

    def found(self, question, k=20):
        s = Searcher(self.kb, self.embedder)
        try:
            return s.search(question, k, "keyword")
        finally:
            s.close()


@pytest.fixture
def garden(home, site):
    return Garden(home, site)


# ---------------------------------------------------------------- what is indexed
def test_pages_are_taken_from_one_file_per_guide(garden, site):
    garden.sync()
    passages = garden.found("care")
    assert {p.citation for p in passages} == {f"{site.url}/{x}" for x in ("trees/oak", "trees/pine", "herbs/mint", "herbs/sage")}
    assert all("soil and water" in p.text and "llms.txt" not in p.text for p in passages)
    assert not [p for p in site.asked(200) if p.endswith(".md")]
    assert {agent for _, _, agent in site.requests} == {"knowledge-engine/1.0"}


def test_without_certainty_pages_are_fetched_one_by_one(garden, site):
    site.put("/trees/llms-full.txt", "# All\n\n" + page("Oak") + page("Something else"))
    garden.sync()
    assert "from its own address" in [p for p in garden.found("oak") if "/trees/oak" in p.url][0].text
    assert {p for p in site.asked(200) if p.endswith(".md")} == {"/trees/oak.md", "/trees/pine.md"}


def test_exclude(home, site):
    garden = Garden(home, site, exclude=["herbs"])
    garden.sync()
    assert {p.url.rsplit("/", 2)[1] for p in garden.found("care")} == {"trees"}
    assert not [p for p in site.asked(200, 304) if "herbs" in p]


def test_a_page_excluded_from_the_middle_of_a_guide(home, site):
    site.put("/herbs/llms.txt", "[all](/herbs/llms-full.txt)\n- [Mint](/herbs/old/mint.md)\n- [Sage](/herbs/sage.md)\n")
    garden = Garden(home, site, exclude=["old"])
    garden.sync()
    assert not [p for p in garden.found("mint") if "mint" in p.url] and [p for p in garden.found("sage") if "sage" in p.url]


def test_collection_is_the_guide(garden):
    garden.sync()
    s = Searcher(garden.kb, garden.embedder)
    try:
        assert {p.document for p in s.search("care", 9, "keyword", collection="Trees")} == {"trees/oak", "trees/pine"}
        assert {p.document for p in s.search("care", 9, "keyword", document="oak")} == {"trees/oak"}
    finally:
        s.close()


# ---------------------------------------------------------------- later syncs
def test_second_sync_downloads_nothing(garden, site):
    garden.sync()
    site.requests.clear()
    garden.sync()
    assert site.asked(200) == [] and len(site.asked(304)) == 5 and not garden.embedder.embedded


def test_only_changed_pages_are_indexed(garden, site):
    garden.sync()
    before = {p.url: p.reference for p in garden.found("care")}
    site.put("/trees/llms-full.txt", "# All\n\n" + page("Oak") + page("Pine", "needles and cones"))
    site.put("/herbs/llms-full.txt", "# All \n\n" + page("Mint") + page("Sage"))  # new file, same pages
    garden.sync()
    assert len(garden.embedder.embedded) == 1 and "cones" in garden.embedder.embedded[0]
    after = {p.url: p.reference for p in garden.found("care")}
    assert after[f"{site.url}/trees/oak"] == before[f"{site.url}/trees/oak"]


def test_new_and_removed_pages(garden, site):
    garden.sync()
    site.put("/trees/llms.txt", "[all](/trees/llms-full.txt)\n- [Oak](/trees/oak.md)\n- [Elm](/trees/elm.md)\n")
    site.put("/trees/llms-full.txt", page("Oak") + page("Elm"))
    try:
        garden.sync()
    except ConfirmationNeeded:
        garden.sync(accept_removals=True)
    urls = {p.url for p in garden.found("care")}
    assert f"{site.url}/trees/elm" in urls and f"{site.url}/trees/pine" not in urls


def test_unreachable_guide_removes_nothing(garden, site):
    garden.sync()
    site.failing["/trees/llms.txt"] = 500
    garden.sync()
    assert len({p.url for p in garden.found("care")}) == 4


def test_unreachable_site_changes_nothing(garden, site):
    garden.sync()
    site.failing["/llms.txt"] = 503
    garden.sync()
    assert len(garden.found("care")) == 4


def test_more_pages_than_approved(home, site):
    garden = Garden(home, site, max_pages=3)
    report = garden.sync()
    assert any("approved up to 3" in w for w in report.warnings)
    assert site.asked(200) and not [p for p in site.asked(200) if "full" in p]


def test_downloads_are_cleaned_up(garden, site):
    garden.sync()
    folder = garden.kb.folder / "downloads" / "docs"
    assert len([p for p in folder.iterdir() if p.name != "index.json"]) == 5
    site.put("/llms.txt", "- [Trees](/trees/llms.txt)\n")
    garden.sync(accept_removals=True)
    assert len([p for p in folder.iterdir() if p.name != "index.json"]) == 3
    garden.kb.sources[0]["id"] = "renamed"
    garden.kb.save()
    garden.sync(accept_removals=True)
    assert not folder.exists()


def test_a_damaged_download_is_fetched_again(garden, site):
    garden.sync()
    for path in (garden.kb.folder / "downloads" / "docs").iterdir():
        if path.name != "index.json":
            path.write_bytes(b"broken")
    site.requests.clear()
    garden.sync()
    assert len(site.asked(200)) == 5 and len(garden.found("care")) == 4


# ---------------------------------------------------------------- limits
def test_robots_txt_is_obeyed(garden, site):
    site.put("/robots.txt", "User-agent: *\nAllow: /\nDisallow: /*.md$\n")
    site.put("/trees/llms-full.txt", "unreadable")
    report = garden.sync()
    assert not [p for p in site.asked(200) if p.endswith(".md")]
    assert any("robots.txt does not allow" in w for w in report.warnings)
    assert {p.url.rsplit("/", 2)[1] for p in garden.found("care")} == {"herbs"}


def test_a_site_that_does_not_want_ai(site, tmp_path):
    site.put("/robots.txt", "User-agent: *\nContent-Signal: ai-input=no\n")
    with pytest.raises(KnowledgeError, match="not to be used by AI"):
        WebSource({"id": "d", "type": "llms-txt", "url": f"{site.url}/llms.txt"}, tmp_path, lambda *a: None).survey()


def test_unreadable_robots_txt_stops(site, tmp_path):
    site.failing["/robots.txt"] = 403
    with pytest.raises(KnowledgeError, match="403"):
        WebSource({"id": "d", "type": "llms-txt", "url": f"{site.url}/llms.txt"}, tmp_path, lambda *a: None).survey()


@pytest.mark.parametrize("target", ["https://elsewhere.example.com/x", "/outside"])
def test_redirects_stay_inside(site, tmp_path, target):
    site.put("/outside", "x")
    site.moved["/docs/a"] = target if "://" in target else site.url + target
    w = web.Web(tmp_path, f"{site.url}/docs/llms.txt")
    with pytest.raises(KnowledgeError, match="outside the approved"):
        w.get(f"{site.url}/docs/a")


@pytest.mark.parametrize("url", ["https://docs.example.com/product-b/x", "https://other.example.com/product/x", "ftp://docs.example.com/product/x",
                                 "https://docs.example.com/product/../x", "https://me@docs.example.com/product/x",
                                 "https://docs.example.com.evil.com/product/x"])
def test_outside_the_boundary(tmp_path, url):
    w = web.Web(tmp_path, "https://docs.example.com/product/llms.txt")
    assert w.inside("https://docs.example.com/product/a/b") and not w.inside(url)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "192.168.1.1", "10.0.0.1", "169.254.169.254", "[::1]"])
def test_addresses_on_this_network_are_refused(tmp_path, host):
    with pytest.raises(KnowledgeError, match="not a public address"):
        web.Web(tmp_path, f"http://{host}/llms.txt").get(f"http://{host}/llms.txt")


def test_too_large(site, tmp_path, monkeypatch):
    monkeypatch.setattr(web, "_LARGEST", 10)
    with pytest.raises(KnowledgeError, match="larger than"):
        web.Web(tmp_path, f"{site.url}/llms.txt").get(f"{site.url}/llms.txt")


def test_temporary_failures_are_retried(site, tmp_path):
    site.failing["/llms.txt"] = 503
    w = web.Web(tmp_path, f"{site.url}/llms.txt")
    with pytest.raises(KnowledgeError, match="503"):
        w.get(f"{site.url}/llms.txt")
    assert len(site.asked(503)) == 3


def test_robots_rules():
    r = Robots("User-agent: other\nDisallow: /\n\nUser-agent: *\nDisallow: /private/\nAllow: /private/open\nDisallow: /*.md$\nCrawl-delay: 2\n")
    assert r.allows("https://x/a") and r.allows("https://x/private/open/1") and r.allows("https://x/a.md?x=1") and r.delay == 2
    assert not r.allows("https://x/private/a") and not r.allows("https://x/b/a.md")
    assert not Robots("User-agent: knowledge-engine\nDisallow: /\n\nUser-agent: *\nAllow: /").allows("https://x/a")


# ---------------------------------------------------------------- other types
HTML = ("<html><head><title>Roses - Docs</title><style>x{}</style></head><body><nav>Menu</nav><main><ul><li><a>Home</a></li></ul>"
        "<h1>Roses</h1><p>Prune <b>roses</b> in <code>winter</code>.</p><ul><li><p>First</p></li><li>Second</li></ul>"
        "<table><tr><th>Name</th><th>Use</th></tr><tr><td><p>Red</p></td><td>Love</td></tr></table><pre>a = 1\n  b</pre>"
        + "<p>Roses need care in every season of the year.</p>" * 8 + "<button>Vote</button></main><footer>Legal</footer></body></html>")


def test_web_pages_as_markdown():
    text = to_markdown(HTML)
    assert text.startswith("# Roses\n") and "Prune roses in `winter`." in text
    assert "- First" in text and "Name | Use\nRed | Love" in text and "```\na = 1\n  b\n```" in text
    assert not [x for x in ("Menu", "Legal", "Vote", "Home", "x{}") if x in text]


def test_sitemap_of_web_pages(home, site):
    site.put("/sitemap.xml", f"<sitemapindex xmlns='http://s'><sitemap><loc>{site.url}/s1.xml</loc></sitemap></sitemapindex>", "text/xml")
    site.put("/s1.xml", f"<urlset xmlns='http://s'><url><loc>{site.url}/flowers/roses</loc></url><url><loc>{site.url}/gone</loc></url></urlset>")
    site.put("/flowers/roses", HTML, "text/html")
    garden = Garden(home, site, type="sitemap", url=f"{site.url}/sitemap.xml")
    garden.sync()
    assert {p.url for p in garden.found("prune roses")} == {f"{site.url}/flowers/roses"}


def test_one_page(home, site):
    site.put("/roses", HTML, "text/html")
    garden = Garden(home, site, type="web-page", url=f"{site.url}/roses")
    garden.sync()
    assert {p.url for p in garden.found("prune roses")} == {f"{site.url}/roses"}


def test_types_and_boundary():
    assert [web_type(f"https://x/{p}") for p in ("a/llms.txt", "sitemap.xml", "pages.txt", "guide")] == \
        ["llms-txt", "sitemap", "sitemap", "web-page"]
    assert boundary_of("https://X.com/a/llms.txt") == "x.com/a/" and boundary_of("https://x.com/llms.txt") == "x.com/"


@pytest.mark.parametrize("titles, ok", [(["A & `b`", "C"], True), (["C", "A & `b`"], False), (["A & `b`"], False)])
def test_split_pages(titles, ok):
    text = "---\np: x\n---\n# A &amp; <code>b</code>\n\n---\nother: example\n---\n\n---\np: x\n---\n# C\n"
    assert (split_pages(text, titles) is not None) == ok


# ---------------------------------------------------------------- the command
def test_add_shows_and_waits_for_approval(site, home, monkeypatch, capsys):
    monkeypatch.setenv("KB_HOME", str(home))
    cli.main(["create", "garden"])
    url = f"{site.url}/llms.txt"
    capsys.readouterr()
    assert cli.main(["add", "garden", url, "--exclude", "herbs"]) == 0
    out = capsys.readouterr().out
    assert "2 pages" in out and "Nothing was added" in out and "1 links outside" in out
    assert len(KnowledgeBase.load(home / "garden").sources) == 1 and not list((home / "garden" / "downloads").glob("preview/*"))
    assert cli.main(["add", "garden", url, "--exclude", "herbs", "--yes"]) == 0
    assert cli.main(["add", "garden", url, "--yes"]) == 0  # again: changes it
    sources = KnowledgeBase.load(home / "garden").sources
    assert len(sources) == 2 and sources[1]["url"] == url and sources[1]["exclude"] == [] and sources[1]["max_pages"] == 54
