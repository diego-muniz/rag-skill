from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.platform import fetch_page_markdown
from rag_skill.apiref import page_metadata
from rag_skill.convert import html_to_text
from rag_skill.net import FetchBlockedError, FetchSession
from rag_skill.webindex import endpoint_slug_from_path, parse_sitemap

# Capture the whole href, fragment included: _normalize strips it. Excluding hrefs
# that contain "#" discarded every link on sites that address sections by anchor —
# the Kubernetes API reference links its resources that way, so link discovery found
# exactly one page.
_HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.I)
_BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".css", ".js", ".svg", ".ico", ".pdf", ".zip")


def _origin(url: str) -> str:
    return "{0.scheme}://{0.netloc}".format(urlparse(url))


def _default_prefix(seed: str) -> str:
    path = urlparse(seed).path
    segments = [s for s in path.split("/") if s]
    return f"/{segments[0]}/" if len(segments) > 1 else "/"


def _normalize(url: str) -> str:
    url = url.split("#")[0]
    parsed = urlparse(url)
    path = parsed.path.rstrip("/") or "/"
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme}://{parsed.netloc}{path}{query}"


class CrawlAdapter:
    name = "crawl"
    robots_policy = "honor"

    def __init__(self, session: FetchSession, renderer=None) -> None:
        self.session = session
        self.renderer = renderer

    def _sitemap_paths(self, source: Source) -> list[str]:
        try:
            resp = self.session.get(f"{_origin(source.location)}/sitemap.xml")
        except FetchBlockedError:
            return []
        if resp.status != 200:
            return []
        return [urlparse(loc).path for loc in parse_sitemap(resp.text)]

    def probe(self, source: Source) -> ProbeResult:
        paths = self._sitemap_paths(source)
        if paths:
            return ProbeResult(adapter=self.name, score=0.7,
                               metadata={"pages": len(paths), "via": "sitemap"})
        try:
            seed = self.session.get(source.location)
        except FetchBlockedError:
            return ProbeResult(adapter=self.name, score=0.0)
        if seed.status == 200 and len(html_to_text(seed.text)) >= 200:
            return ProbeResult(adapter=self.name, score=0.5, metadata={"via": "links"})
        return ProbeResult(adapter=self.name, score=0.0)

    def _bfs_urls(self, seed: str, prefix: str, max_depth: int, max_pages: int) -> list[str]:
        origin = _origin(seed)
        queue: list[tuple[str, int]] = [(_normalize(seed), 0)]
        seen: set[str] = set()
        out: list[str] = []
        while queue and len(out) < max_pages:
            url, depth = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                resp = self.session.get(url)
            except FetchBlockedError:
                continue
            if resp.status != 200:
                continue
            out.append(url)
            if depth >= max_depth:
                continue
            for href in _HREF_RE.findall(resp.text):
                nxt = _normalize(urljoin(url, href))
                parsed = urlparse(nxt)
                if (f"{parsed.scheme}://{parsed.netloc}" == origin
                        and parsed.path.startswith(prefix)
                        and not parsed.path.lower().endswith(_BINARY_SUFFIXES)
                        and nxt not in seen):
                    queue.append((nxt, depth + 1))
        return out

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        prefix = source.options.get("scope_prefix") or _default_prefix(source.location)
        skip = {s.lower() for s in source.options.get("skip_slugs", [])}
        platform = source.options.get("platform")
        origin = _origin(source.location)

        max_pages = int(source.options.get("max_pages") or 0)
        paths = self._sitemap_paths(source)
        if paths:
            urls = list(dict.fromkeys(
                origin + p for p in paths if p.startswith(prefix) or prefix == "/"))
            if max_pages:
                urls = urls[:max_pages]
            # Prefetch URLs (+ md variants for platforms that serve them)
            from rag_skill.adapters.platform import MD_VARIANT_PLATFORMS

            prefetch_urls = list(urls)
            if platform in MD_VARIANT_PLATFORMS:
                prefetch_urls += [u.rstrip("/") + ".md" for u in urls]
            self.session.prefetch(prefetch_urls)
        else:
            # BFS link discovery is inherently sequential; no prefetch here.
            urls = self._bfs_urls(source.location, prefix,
                                  max_depth=int(source.options.get("max_depth", 4)),
                                  max_pages=max_pages or 200)

        from rag_skill.readme_ref import readme_page_rawdocs

        docs: list[RawDoc] = []
        emitted_facts = False
        for url in urls:
            slug = endpoint_slug_from_path(urlparse(url).path)
            if slug and slug in skip:
                ws.report.dedup_skipped.append(url)
                continue
            try:
                md, title, status = fetch_page_markdown(self.session, url, platform, renderer=self.renderer)
            except FetchBlockedError as exc:
                ws.report.notes.append(str(exc))
                continue
            if not md:
                ws.report.fetch_failures.append({"url": url, "status": status, "stage": self.name})
                continue
            structured = readme_page_rawdocs(md, url, source.id, ws, emit_facts=not emitted_facts)
            if structured:
                emitted_facts = emitted_facts or any(d.raw_type == "openapi-facts"
                                                     for d in structured)
                docs.extend(structured)
                continue
            docs.append(RawDoc(raw_type="html-page", source_id=source.id, source_url=url,
                               content=md,
                               metadata={"title": title, **page_metadata(md, url, title)}))
        return docs
