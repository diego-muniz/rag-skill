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
    notes: list[str] = Field(default_factory=list)


def detect(seed_url: str, session: FetchSession, api_version: str | None = None,
           renderer=None) -> DetectPlan:
    plan = DetectPlan(seed=seed_url)
    seed_html, seed_headers = "", {}
    seed_status: int | None = None
    try:
        seed = session.get(seed_url)
        seed_status = seed.status
        if seed.status == 200:
            seed_html, seed_headers = seed.text, seed.headers
    except FetchBlockedError as exc:
        plan.notes.append(str(exc))

    if seed_status == 0:
        plan.notes.append(
            "host unreachable (connection failed after retries) — skipping remaining probes; "
            "check the URL/network, or use --adapter with a local source.")
        return plan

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

    plan.specs = discover_specs(seed_url, session, seed_html, xhr_json=xhr_json)
    ingestable = [c for c in plan.specs if "#xhr-" not in c.url]
    xhr_specs = [c for c in plan.specs if "#xhr-" in c.url]
    if xhr_specs:
        plan.notes.append(f"{len(xhr_specs)} spec(s) exposed via XHR are not yet ingestable "
                          "(direct spec URL or --adapter needed)")
    try:
        plan.chosen_specs = select_specs(seed_url, ingestable, api_version)
    except ValueError as exc:
        plan.notes.append(str(exc))
    if plan.specs:
        alts = ", ".join(f"{c.version_token or 'legacy'}({c.operations} ops)" for c in plan.specs)
        plan.notes.append(f"specs found: {alts}")

    probe_src = Source(id="probe", location=seed_url, adapter="probe")
    llms = LlmsTxtAdapter(session).probe(probe_src)
    if llms.score >= 0.5:
        plan.content_adapter = "llmstxt"
        plan.content_pages = llms.metadata.get("entries", 0)
    else:
        crawl = CrawlAdapter(session).probe(probe_src)
        if crawl.score > 0:
            plan.content_adapter = "crawl"
            plan.content_pages = crawl.metadata.get("pages", 0)

    if not plan.chosen_specs and plan.content_adapter is None:
        plan.notes.append(
            "nothing detected: the site may be a JS-rendered SPA. Retry with --browser on "
            "(needs: uv pip install 'rag-skill[browser]' && playwright install chromium), "
            "or use --adapter to force one.")
    return plan
