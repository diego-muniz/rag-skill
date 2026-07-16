from __future__ import annotations

import re
from urllib.parse import urljoin

from pydantic import BaseModel

_ENTRY_RE = re.compile(r"^-\s*\[(?P<title>.+?)\]\((?P<url>\S+?)\)(?::\s*(?P<desc>.*))?$")
_LOC_RE = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.S)
_ENDPOINT_PATH_RE = re.compile(r"^(?:/v\d+)?/reference/([^/]+)/?$")
_SPEC_SUFFIXES = (".json", ".yaml", ".yml", ".txt")


class LlmsEntry(BaseModel):
    title: str
    url: str
    description: str = ""
    section: str = ""


def parse_llms_txt(text: str, base_url: str) -> list[LlmsEntry]:
    entries: list[LlmsEntry] = []
    section = ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        m = _ENTRY_RE.match(line)
        if not m:
            continue
        url = urljoin(base_url.rstrip("/") + "/", m.group("url"))
        if url.lower().endswith(_SPEC_SUFFIXES):
            continue
        entries.append(LlmsEntry(title=m.group("title").strip(), url=url,
                                 description=(m.group("desc") or "").strip(), section=section))
    return entries


def parse_sitemap(xml: str) -> list[str]:
    return [loc.strip() for loc in _LOC_RE.findall(xml)]


def endpoint_slug_from_path(path: str) -> str | None:
    m = _ENDPOINT_PATH_RE.match(path)
    if not m:
        return None
    slug = re.sub(r"[^a-z0-9]", "", m.group(1).lower())
    return slug or None
