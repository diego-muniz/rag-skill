from __future__ import annotations

import re

from rag_skill.browser import is_probably_spa
from rag_skill.convert import extract_title, html_to_markdown, html_to_text
from rag_skill.net import FetchSession

_GENERATOR_RE = re.compile(r'<meta\s+name=["\']generator["\']\s+content=["\']([^"\']+)', re.I)

# platforms that serve a clean markdown twin when you append ".md" to any page URL
MD_VARIANT_PLATFORMS = {"mintlify", "readme"}


def fingerprint(headers: dict[str, str], html: str) -> tuple[str | None, float]:
    if "x-mintlify-client-version" in headers:
        return "mintlify", 0.9
    if "/mintlify-assets/" in html:
        return "mintlify", 0.6
    m = _GENERATOR_RE.search(html)
    generator = m.group(1) if m else ""
    if "docusaurus" in generator.lower():
        return "docusaurus", 0.8
    if "gitbook" in generator.lower():
        return "gitbook", 0.7
    if "readme.com" in html or "readmeio" in html:
        return "readme", 0.7
    return None, 0.0


def md_variant_valid(md_text: str, html: str) -> bool:
    body = md_text.lstrip().lower()
    if not body or body.startswith(("<!doctype", "<html")):
        return False
    reference = html_to_text(html)
    if not reference:
        return True
    return len(md_text) >= 0.7 * len(reference)


def fetch_page_markdown(session: FetchSession, url: str, platform: str | None,
                        renderer=None) -> tuple[str, str, int]:
    page = session.get(url)
    body = page.text if page.status == 200 else ""
    # The URL already points at a markdown twin (e.g. llms.txt entries that end in
    # ".md"). The body IS markdown — use it directly, never run html_to_markdown over
    # it (that would mangle embedded fenced blocks like ReadMe's OpenAPI definition).
    if page.status == 200 and url.rstrip("/").lower().endswith(".md") \
            and not body.lstrip().lower().startswith(("<!doctype", "<html")):
        md = body.strip()
        return md, extract_title(md), page.status
    html = body
    if platform in MD_VARIANT_PLATFORMS:
        variant = session.get(url.rstrip("/") + ".md")
        if variant.status == 200 and md_variant_valid(variant.text, html):
            md = variant.text.strip()
            return md, extract_title(md) or extract_title(html), page.status
    md = html_to_markdown(html, url=url)
    if renderer is not None and (not md or is_probably_spa(html)):
        try:
            rendered = renderer.render(url)
        except Exception:
            rendered = None
        if rendered is not None:
            rendered_md = html_to_markdown(rendered.html, url=url)
            if len(rendered_md) > len(md):
                md = rendered_md
                html = rendered.html
    if is_probably_spa(html) and len(md.strip()) < 50:
        return "", extract_title(html) or extract_title(md), page.status
    return md, extract_title(html) or extract_title(md), page.status
