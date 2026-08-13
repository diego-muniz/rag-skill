from __future__ import annotations

from pydantic import BaseModel, Field

from rag_skill.adapters.base import Source
from rag_skill.adapters.crawl import CrawlAdapter
from rag_skill.adapters.llmstxt import LlmsTxtAdapter
from rag_skill.adapters.openapi_discovery import SpecCandidate, discover_specs, select_specs
from rag_skill.adapters.platform import fingerprint
from rag_skill.net import FetchBlockedError, FetchSession


class DetectPlan(BaseModel):
    seed: str
    platform: str | None = None
    platform_score: float = 0.0
    specs: list[SpecCandidate] = Field(default_factory=list)
    chosen_specs: list[SpecCandidate] = Field(default_factory=list)
    content_adapter: str | None = None
    content_pages: int = 0
    # The other content adapter, when both look usable — tried if the first ingests
    # nothing. Netlify's sitemap lists 417 pages that are all empty JS shells, while
    # its llms.txt, small as it is, serves real markdown.
    fallback_adapter: str | None = None
    notes: list[str] = Field(default_factory=list)


# An llms.txt this much smaller than the sitemap is an index of a few landing pages,
# not of the documentation.
STUB_RATIO = 5
STUB_MIN_SITEMAP = 20


def _llms_is_a_stub(entries: int, sitemap_pages: int) -> bool:
    """True when llms.txt indexes a token few pages of a much larger site.

    llms.txt is the better source when it covers the docs — clean markdown, no
    scraping. Netlify's indexes 5 pages of 417, and Intercom's 6 of 6737; taking
    them at face value means never reaching a single reference page.
    """
    return sitemap_pages >= STUB_MIN_SITEMAP and sitemap_pages > STUB_RATIO * max(entries, 1)


def detect(seed_url: str, session: FetchSession, api_version: str | None = None,
           renderer=None, extra_specs: list[str] | None = None) -> DetectPlan:
    plan = DetectPlan(seed=seed_url)
    seed_html, seed_headers = "", {}
    seed_status: int | None = None
    seed_error = ""
    try:
        seed = session.get(seed_url)
        seed_status, seed_error = seed.status, seed.error
        if seed.status == 200:
            seed_html, seed_headers = seed.text, seed.headers
    except FetchBlockedError as exc:
        plan.notes.append(str(exc))

    if seed_status == 0:
        plan.notes.append(
            f"could not reach {seed_url}: {seed_error or 'connection failed'} — skipping "
            "remaining probes; fix the URL, or use --adapter with a local source.")
        return plan
    if seed_status is not None and seed_status != 200:
        plan.notes.append(
            f"the seed URL answered HTTP {seed_status}"
            + (" — the host is rate-limiting; retry later or lower the concurrency"
               if seed_status in (429, 503) else
               " — check the URL, it may have moved"))

    xhr_json: list[dict] = []
    from rag_skill.browser import is_probably_spa

    if renderer is not None and seed_html and is_probably_spa(seed_html):
        try:
            rendered = renderer.render(seed_url)
        except Exception as exc:
            plan.notes.append(f"browser render failed: {exc}")
            rendered = None
        if rendered is not None and rendered.html:
            seed_html = rendered.html
            xhr_json = rendered.xhr_json
            plan.notes.append("seed was a JS shell — rendered with browser before probing")

    plan.platform, plan.platform_score = fingerprint(seed_headers, seed_html)

    # Content index first: an llms.txt often links the spec, which makes spec
    # discovery a single confirmed fetch instead of a guess.
    probe_src = Source(id="probe", location=seed_url, adapter="probe")
    llms = LlmsTxtAdapter(session).probe(probe_src)
    llms_specs = list(llms.metadata.get("specs", []))
    crawl = CrawlAdapter(session).probe(probe_src)
    llms_entries = llms.metadata.get("entries", 0)
    crawl_pages = crawl.metadata.get("pages", 0)

    if llms.score >= 0.5 and not _llms_is_a_stub(llms_entries, crawl_pages):
        plan.content_adapter = "llmstxt"
        plan.content_pages = llms_entries
        if crawl.score > 0:
            plan.fallback_adapter = "crawl"
    elif crawl.score > 0:
        plan.content_adapter = "crawl"
        plan.content_pages = crawl_pages
        if llms.score >= 0.5:
            plan.fallback_adapter = "llmstxt"
            plan.notes.append(
                f"llms.txt indexes only {llms_entries} page(s) but the sitemap lists "
                f"{crawl_pages} — crawling instead, to reach the reference pages")
    elif llms.score > 0:
        plan.content_adapter = "llmstxt"
        plan.content_pages = llms_entries

    plan.specs = discover_specs(seed_url, session, seed_html, xhr_json=xhr_json,
                                extra_urls=list(extra_specs or []) + llms_specs,
                                notes=plan.notes)
    try:
        plan.chosen_specs = select_specs(seed_url, plan.specs, api_version)
    except ValueError as exc:
        plan.notes.append(str(exc))
    if plan.specs:
        by_origin: dict[str, int] = {}
        for c in plan.specs:
            by_origin[c.origin] = by_origin.get(c.origin, 0) + 1
        plan.notes.append(
            f"{len(plan.specs)} spec(s) found via "
            + ", ".join(f"{k} x{v}" for k, v in sorted(by_origin.items()))
        )

    if not plan.chosen_specs:
        plan.notes.append(
            "no OpenAPI spec found — endpoints will be extracted from the reference "
            "pages themselves. If the API publishes a spec, pass it with "
            "--spec <url> for full request/response schemas.")
    if not plan.chosen_specs and plan.content_adapter is None:
        plan.notes.append(
            "nothing detected: the site may be a JS-rendered SPA. Retry with --browser on "
            "(needs: uv sync --extra browser && uv run playwright install chromium), "
            "or use --adapter to force one.")
    return plan
