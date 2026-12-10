"""Downloads from a documentation site, politely and only within what was approved.

- Only public http(s) addresses inside the boundary: the folder of the approved address. Redirects too.
- robots.txt is obeyed, always.
- What was downloaded is kept, and only fetched again if the site says it changed.
"""
from __future__ import annotations

import hashlib
import ipaddress
import re
import shutil
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from urllib.parse import quote, urlsplit

from ..errors import KnowledgeError
from ..files import read_json, remove_folder, replace, write_json

AGENT = "knowledge-engine"
PUBLIC_ONLY = True  # tests use a site on this computer
PAUSE = 0.15        # seconds between requests
_TRIES = 3
_TIMEOUT = 60
_LARGEST = 30_000_000
_FOLDER = "downloads"


class Missing(KnowledgeError):
    """The site says that the page does not exist."""


class Forbidden(KnowledgeError):
    """robots.txt, or the approved boundary, does not allow it."""


@dataclass(frozen=True)
class Downloaded:
    data: bytes
    media_type: str


@dataclass(frozen=True)
class _Answer(Downloaded):
    etag: str | None
    modified: str | None


def downloads_folder(kb_folder: Path, source_id: str) -> Path:
    return kb_folder / _FOLDER / source_id


def remove_other_downloads(kb_folder: Path, source_ids: list[str]) -> None:
    """Those of sources that have been removed."""
    folder = kb_folder / _FOLDER
    for path in list(folder.iterdir()) if folder.is_dir() else ():
        if path.is_dir() and path.name not in source_ids:
            remove_folder(path, path.with_name(f".{path.name}.removed"))


def boundary_of(url: str) -> str:
    """'https://docs.example.com/product/llms.txt' -> 'docs.example.com/product/'"""
    parts = urlsplit(url)
    return f"{parts.netloc.lower()}{parts.path.rpartition('/')[0]}/"


class Robots:
    """The rules of one site for us. The longest matching rule counts; if two are equal, the one that allows."""

    def __init__(self, text: str):
        self.delay = 0.0
        self.signals: dict[str, str] = {}  # what the site says about use by AI, such as {"ai-input": "yes"}
        groups: dict[str, list[tuple[str, str]]] = {}
        agents: list[str] = []
        in_rules = False
        for line in text.splitlines():
            name, _, value = (part.strip() for part in line.partition("#")[0].partition(":"))
            name = name.lower()
            if name == "user-agent":
                if in_rules:
                    agents, in_rules = [], False
                agents.append(value.lower())
                groups.setdefault(value.lower(), [])
            elif name == "content-signal":
                self.signals |= {k.strip().lower(): v.strip().lower() for k, _, v in
                                 (pair.partition("=") for pair in value.split(",")) if v}
            elif name in ("allow", "disallow", "crawl-delay"):
                in_rules = True
                for agent in agents:
                    groups[agent].append((name, value))
        self._rules = []
        for name, value in groups.get(AGENT, groups.get("*", [])):
            if name == "crawl-delay":
                self.delay = min(float(value), 10.0) if re.fullmatch(r"\d+(\.\d+)?", value) else 0.0
            elif value:
                pattern = re.escape(value.removesuffix("$")).replace(r"\*", ".*") + ("$" if value.endswith("$") else "")
                self._rules.append((len(value), name == "allow", re.compile(pattern)))

    def allows(self, url: str) -> bool:
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        return max(((length, allow) for length, allow, p in self._rules if p.match(path)), default=(0, True))[1]


class Web:
    """One approved source's view of a site, with its downloads kept in `folder`."""

    def __init__(self, folder: Path, approved_url: str):
        self.folder = folder
        self.boundary = boundary_of(approved_url)
        self._robots: dict[str, Robots] = {}
        self._used: set[str] = set()
        self._last_request = 0.0
        self._opener = urllib.request.build_opener(_Redirects(self))
        try:
            self._known: dict[str, dict] = read_json(folder / "index.json")["pages"]
        except (KnowledgeError, KeyError):
            self._known = {}

    def inside(self, url: str) -> bool:
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https") and not parts.username and ".." not in parts.path.split("/")
                and f"{parts.netloc.lower()}{parts.path or '/'}".startswith(self.boundary))

    def robots(self, url: str) -> Robots:
        parts = urlsplit(url)
        site = f"{parts.scheme}://{parts.netloc}"
        if site not in self._robots:
            try:
                text = self._request(f"{site}/robots.txt", {}).data.decode("utf-8", "replace")
            except Missing:
                text = ""  # no rules
            self._robots[site] = Robots(text)
        return self._robots[site]

    def get(self, url: str, accept: str = "*/*") -> Downloaded:
        """From the site, or from the last download if the site says it has not changed."""
        if not self.inside(url):
            raise Forbidden(f"{url} is outside the approved {self.boundary}")
        robots = self.robots(url)
        if not robots.allows(url):
            raise Forbidden(f"the site's robots.txt does not allow {url}")
        known = self._known.get(url, {})
        kept = self._read_kept(known)
        headers = {"Accept": accept}
        if kept is not None:
            headers |= {h: known[k] for h, k in (("If-None-Match", "etag"), ("If-Modified-Since", "modified")) if known.get(k)}
        answer = self._request(url, headers, robots.delay)
        self._used.add(url)
        if answer is None:
            return Downloaded(kept, known["media_type"])
        self._keep(url, answer)
        return Downloaded(answer.data, answer.media_type)

    def _read_kept(self, known: dict) -> bytes | None:
        try:
            data = (self.folder / known["file"]).read_bytes()
        except (KeyError, OSError):
            return None
        return data if hashlib.sha256(data).hexdigest() == known["sha256"] else None

    def _keep(self, url: str, answer: _Answer) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        name = hashlib.sha256(url.encode()).hexdigest()[:24]
        temporary = self.folder / f".{name}.partial"
        temporary.write_bytes(answer.data)
        replace(temporary, self.folder / name)
        self._known[url] = {"file": name, "sha256": hashlib.sha256(answer.data).hexdigest(), "media_type": answer.media_type,
                            "etag": answer.etag, "modified": answer.modified,
                            "downloaded_at": time.strftime("%Y-%m-%dT%H:%M:%S")}

    def finish(self, complete: bool) -> None:
        """Remember what was downloaded. After a complete round, delete what is no longer used."""
        if complete:
            for url in set(self._known) - self._used:
                (self.folder / self._known.pop(url)["file"]).unlink(missing_ok=True)
        if self.folder.is_dir():
            write_json(self.folder / "index.json", {"pages": self._known})

    def discard(self) -> None:
        """Forget everything that was downloaded."""
        shutil.rmtree(self.folder, ignore_errors=True)

    # ------------------------------------------------------------ requests
    def _request(self, url: str, headers: dict[str, str], delay: float = 0.0) -> _Answer | None:
        """None: not changed."""
        _check_public(url)
        request = urllib.request.Request(quote(url, safe=":/?&=#%+,;@!~*'()[]$"),
                                         headers={"User-Agent": f"{AGENT}/1.0", **headers})
        problem: object = ""
        for attempt in range(_TRIES):
            time.sleep(max(0.0, self._last_request + max(PAUSE, delay) - time.monotonic()))
            wait = PAUSE * 10 * 2 ** attempt
            try:
                with self._opener.open(request, timeout=_TIMEOUT) as r:
                    data = r.read(_LARGEST + 1)
                    if len(data) > _LARGEST:
                        raise KnowledgeError(f"{url} is larger than {_LARGEST // 1_000_000} MB")
                    return _Answer(data, r.headers.get_content_type(), r.headers.get("ETag"), r.headers.get("Last-Modified"))
            except urllib.error.HTTPError as e:
                if e.code == 304:
                    return None
                if e.code in (404, 410):
                    raise Missing(f"{url} does not exist") from None
                problem = f"the site answered {e.code}"
                if e.code != 429 and e.code < 500:
                    break
                after = e.headers.get("Retry-After", "")
                wait = min(float(after), 60.0) if after.isdigit() else wait
            except (OSError, HTTPException) as e:
                problem = getattr(e, "reason", None) or e
            finally:
                self._last_request = time.monotonic()
            if attempt + 1 < _TRIES:
                time.sleep(wait)
        raise KnowledgeError(f"{url} could not be downloaded: {problem}", "check the internet connection, and try again later")


class _Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self, web: Web):
        self._web = web

    def redirect_request(self, request, fp, code, msg, headers, new_url):
        old, new = urlsplit(request.full_url), urlsplit(new_url)
        if old.path == "/robots.txt":
            if (new.netloc, new.path) != (old.netloc, old.path):
                raise Forbidden(f"{request.full_url} leads elsewhere, to {new_url}")
        elif not self._web.inside(new_url):
            raise Forbidden(f"{request.full_url} leads to {new_url}, outside the approved {self._web.boundary}")
        elif not self._web.robots(new_url).allows(new_url):
            raise Forbidden(f"the site's robots.txt does not allow {new_url}")
        _check_public(new_url)
        return super().redirect_request(request, fp, code, msg, headers, new_url)


def _check_public(url: str) -> None:
    """Not this computer, nor others on the local network."""
    if not PUBLIC_ONLY:
        return
    host = urlsplit(url).hostname or ""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError) as e:
        raise KnowledgeError(f"{host!r} cannot be found: {e}", "check the address and the internet connection") from e
    if not all(ipaddress.ip_address(a.partition("%")[0]).is_global for a in addresses):
        raise Forbidden(f"{host} is not a public address")
