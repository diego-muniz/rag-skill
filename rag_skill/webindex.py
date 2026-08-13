from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel

# An llms.txt entry is a markdown link on its own line. Publishers are wildly
# inconsistent about the bullet: Stripe/Anthropic use "- [x](u)", Twilio/GitHub use
# "* [x](u)", Mistral/GitLab use a bare "[x](u)". All three are the same thing.
_ENTRY_RE = re.compile(r"^(?:[-*+]\s*)?\[(?P<title>.+?)\]\((?P<url>\S+?)\)(?::\s*(?P<desc>.*))?$")
_HEADING_RE = re.compile(r"^(#{2,6})\s+(?P<title>.+?)\s*#*$")
_LOC_RE = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.S)
_ENDPOINT_PATH_RE = re.compile(r"^(?:/v\d+)?/reference/([^/]+)/?$")
_SPEC_SUFFIXES = (".json", ".yaml", ".yml")
_INDEX_SUFFIXES = (".txt",)


class LlmsEntry(BaseModel):
    title: str
    url: str
    description: str = ""
    section: str = ""


class LlmsIndex(BaseModel):
    """A parsed llms.txt: content pages, nested indexes, and machine-readable specs."""

    entries: list[LlmsEntry] = []
    nested: list[LlmsEntry] = []
    specs: list[str] = []


def _strip_markdown(title: str) -> str:
    """llms.txt titles are sometimes themselves links (Twilio writes `## [Foo]`)."""
    title = re.sub(r"^\[(.*)\]$", r"\1", title.strip())
    return title.strip()


def parse_llms_index(text: str, base_url: str) -> LlmsIndex:
    """Parse an llms.txt into pages, nested llms.txt indexes and spec files.

    Nested indexes matter: Cloudflare and PayPal publish a top-level llms.txt whose
    every entry is *another* llms.txt (one per product). Treating those as content
    pages yields nothing; expanding them yields the whole documentation set.
    """
    index = LlmsIndex()
    # heads[level] = title, so "## Use GitLab" + "### Tutorials" reads "Use GitLab / Tutorials"
    heads: dict[int, str] = {}
    section = ""
    for line in text.splitlines():
        line = line.strip()
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            heads = {lv: t for lv, t in heads.items() if lv < level}
            heads[level] = _strip_markdown(heading.group("title"))
            section = " / ".join(heads[lv] for lv in sorted(heads))
            continue
        m = _ENTRY_RE.match(line)
        if not m:
            continue
        url = urljoin(base_url.rstrip("/") + "/", m.group("url"))
        entry = LlmsEntry(title=_strip_markdown(m.group("title")), url=url,
                          description=(m.group("desc") or "").strip(), section=section)
        low = url.lower().split("?")[0]
        if low.endswith(_SPEC_SUFFIXES):
            index.specs.append(url)
        elif low.endswith(_INDEX_SUFFIXES):
            (index.nested if low.rsplit("/", 1)[-1].startswith("llms")
             else index.entries).append(entry)
        else:
            index.entries.append(entry)
    return index


def parse_llms_txt(text: str, base_url: str) -> list[LlmsEntry]:
    """Backwards-compatible view: content pages only."""
    return parse_llms_index(text, base_url).entries


def parse_sitemap(xml: str) -> list[str]:
    return [loc.strip() for loc in _LOC_RE.findall(xml)]


def endpoint_slug_from_path(path: str) -> str | None:
    m = _ENDPOINT_PATH_RE.match(path)
    if not m:
        return None
    slug = re.sub(r"[^a-z0-9]", "", m.group(1).lower())
    return slug or None


def looks_like_llms_txt(text: str) -> bool:
    """Guard against SPA catch-all routes that answer 200 HTML for /llms.txt."""
    head = text.lstrip()[:200].lower()
    if head.startswith(("<!doctype", "<html", "<?xml")):
        return False
    return bool(_ENTRY_RE.search(text) or text.lstrip().startswith("#"))


def same_site(a: str, b: str) -> bool:
    """True when two URLs share a registrable-ish host (host or parent domain match)."""
    ha, hb = urlparse(a).netloc.lower(), urlparse(b).netloc.lower()
    if ha == hb:
        return True
    pa, pb = ha.split("."), hb.split(".")
    return pa[-2:] == pb[-2:] and len(pa) > 1 and len(pb) > 1
