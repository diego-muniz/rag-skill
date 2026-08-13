from __future__ import annotations

from urllib.parse import urlparse

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.platform import fetch_page_markdown
from rag_skill.apiref import page_metadata
from rag_skill.net import FetchBlockedError, FetchSession
from rag_skill.webindex import (
    LlmsEntry,
    endpoint_slug_from_path,
    looks_like_llms_txt,
    parse_llms_index,
    same_site,
)

# Cloudflare's root llms.txt fans out to ~250 product indexes; PayPal's to 6. Cap the
# expansion so one seed URL can't turn into an unbounded crawl of a whole vendor site.
MAX_NESTED_INDEXES = 60
MAX_ENTRIES = 4000
# Below this, narrowing to the seed's own section would throw away more than it saves.
MIN_SCOPED_ENTRIES = 5


def scope_to_seed(entries: list[LlmsEntry], seed_url: str) -> list[LlmsEntry]:
    """Keep the entries under the seed URL's own section, when there are enough.

    An llms.txt is usually site-wide: Twilio's lists the whole marketing site, PayPal's
    every product. Someone who asks for `twilio.com/docs/messaging/api` wants the
    messaging docs, not 4000 pages. Narrowing to the deepest ancestor path that still
    holds a useful number of entries respects that without guessing.

    A shallow seed is left alone. `docs.stripe.com/api` names the whole API rather
    than a corner of it, and scoping there would throw away every guide on the site.
    Its entries are still *ordered* so the seed's own section comes first, which is
    what makes `--max-pages` cut the least relevant pages rather than arbitrary ones.
    """
    segments = [s for s in urlparse(seed_url).path.split("/") if s]
    if not segments:
        return entries
    for depth in range(len(segments), 0, -1):
        prefix = ("/" + "/".join(segments[:depth])).rstrip("/")
        scoped = [e for e in entries if urlparse(e.url).path.rstrip("/").startswith(prefix)]
        if len(scoped) < MIN_SCOPED_ENTRIES:
            continue
        if len(segments) >= 2:
            return scoped
        rest = [e for e in entries if e not in scoped]
        return scoped + rest
    return entries


class LlmsTxtAdapter:
    name = "llmstxt"
    robots_policy = "honor"

    def __init__(self, session: FetchSession, renderer=None) -> None:
        self.session = session
        self.renderer = renderer

    def _fetch_index(self, url: str):
        try:
            resp = self.session.get(url)
        except FetchBlockedError:
            return None
        if resp.status != 200 or not looks_like_llms_txt(resp.text):
            return None
        origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
        return parse_llms_index(resp.text, origin)

    def _index_urls(self, source: Source) -> list[str]:
        origin = "{0.scheme}://{0.netloc}".format(urlparse(source.location))
        explicit = source.options.get("llms_url")
        return [explicit] if explicit else [f"{origin}/llms.txt"]

    def collect(self, source: Source) -> tuple[list[LlmsEntry], list[str]]:
        """Return (content entries, spec URLs), expanding nested llms.txt indexes."""
        entries: list[LlmsEntry] = []
        specs: list[str] = []
        seen_index: set[str] = set()
        queue = list(self._index_urls(source))
        expanded = 0
        while queue and len(entries) < MAX_ENTRIES:
            url = queue.pop(0)
            if url in seen_index:
                continue
            seen_index.add(url)
            index = self._fetch_index(url)
            if index is None:
                continue
            entries.extend(index.entries)
            specs.extend(index.specs)
            for nested in index.nested:
                if expanded >= MAX_NESTED_INDEXES:
                    break
                if nested.url in seen_index or not same_site(nested.url, source.location):
                    continue
                expanded += 1
                queue.append(nested.url)
        # Dedupe by URL, keeping the first (richest section label) occurrence.
        by_url: dict[str, LlmsEntry] = {}
        for e in entries:
            by_url.setdefault(e.url, e)
        kept = scope_to_seed(list(by_url.values()), source.location)
        limit = int(source.options.get("max_pages") or MAX_ENTRIES)
        return kept[:limit], list(dict.fromkeys(specs))

    def _entries(self, source: Source) -> list[LlmsEntry]:
        return self.collect(source)[0]

    def probe(self, source: Source) -> ProbeResult:
        entries, specs = self.collect(source)
        n = len(entries)
        score = 0.9 if n >= 5 else (0.5 if n else 0.0)
        return ProbeResult(adapter=self.name, score=score,
                           metadata={"entries": n, "specs": specs})

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        skip = {s.lower() for s in source.options.get("skip_slugs", [])}
        platform = source.options.get("platform")
        # Single pass: filter and build kept list, record dedup
        kept, docs = [], []
        for entry in self._entries(source):
            slug = endpoint_slug_from_path(urlparse(entry.url).path)
            if slug and slug in skip:
                ws.report.dedup_skipped.append(entry.url)
                continue
            kept.append(entry)
        # Prefetch URLs (+ md variants for platforms that serve them) before fetching
        from rag_skill.adapters.platform import MD_VARIANT_PLATFORMS

        urls = [e.url for e in kept]
        if platform in MD_VARIANT_PLATFORMS:
            urls += [u.rstrip("/") + ".md" for u in urls]
        self.session.prefetch(urls)
        # Fetch each kept entry
        from rag_skill.readme_ref import readme_page_rawdocs

        emitted_facts = False
        for entry in kept:
            try:
                md, title, status = fetch_page_markdown(self.session, entry.url, platform,
                                                        renderer=self.renderer)
            except FetchBlockedError as exc:
                ws.report.notes.append(str(exc))
                continue
            if not md:
                ws.report.fetch_failures.append({"url": entry.url, "status": status,
                                                 "stage": self.name})
                continue
            structured = readme_page_rawdocs(md, entry.url, source.id, ws,
                                             emit_facts=not emitted_facts)
            if structured:
                emitted_facts = emitted_facts or any(d.raw_type == "openapi-facts"
                                                     for d in structured)
                docs.extend(structured)
                continue
            page_title = entry.title or title
            docs.append(RawDoc(raw_type="md-file", source_id=source.id, source_url=entry.url,
                               content=md,
                               metadata={"title": page_title,
                                         "section_label": entry.section,
                                         **page_metadata(md, entry.url, page_title)}))
        return docs
