from __future__ import annotations

from urllib.parse import urlparse

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.platform import fetch_page_markdown
from rag_skill.net import FetchBlockedError, FetchSession
from rag_skill.webindex import endpoint_slug_from_path, parse_llms_txt


class LlmsTxtAdapter:
    name = "llmstxt"
    robots_policy = "honor"

    def __init__(self, session: FetchSession, renderer=None) -> None:
        self.session = session
        self.renderer = renderer

    def _entries(self, source: Source):
        origin = "{0.scheme}://{0.netloc}".format(urlparse(source.location))
        try:
            resp = self.session.get(f"{origin}/llms.txt")
        except FetchBlockedError:
            return []
        if resp.status != 200:
            return []
        return parse_llms_txt(resp.text, origin)

    def probe(self, source: Source) -> ProbeResult:
        n = len(self._entries(source))
        score = 0.9 if n >= 5 else (0.5 if n else 0.0)
        return ProbeResult(adapter=self.name, score=score, metadata={"entries": n})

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
                md, title, status = fetch_page_markdown(self.session, entry.url, platform, renderer=self.renderer)
            except FetchBlockedError as exc:
                ws.report.notes.append(str(exc))
                continue
            if not md:
                ws.report.fetch_failures.append({"url": entry.url, "status": status, "stage": self.name})
                continue
            structured = readme_page_rawdocs(md, entry.url, source.id, ws,
                                             emit_facts=not emitted_facts)
            if structured:
                emitted_facts = emitted_facts or any(d.raw_type == "openapi-facts"
                                                     for d in structured)
                docs.extend(structured)
                continue
            docs.append(RawDoc(raw_type="md-file", source_id=source.id, source_url=entry.url,
                               content=md,
                               metadata={"title": entry.title or title,
                                         "section_label": entry.section}))
        return docs
