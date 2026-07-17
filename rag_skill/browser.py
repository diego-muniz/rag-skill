from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

from rag_skill.convert import html_to_text

_SPA_TEXT_THRESHOLD = 200


class RenderedPage(BaseModel):
    url: str
    html: str
    xhr_json: list[dict] = Field(default_factory=list)
    final_url: str = ""


class Renderer(Protocol):
    def render(self, url: str) -> RenderedPage: ...


def browser_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401

        return True
    except Exception:
        return False


def is_probably_spa(html: str) -> bool:
    return len(html_to_text(html)) < _SPA_TEXT_THRESHOLD


class PlaywrightRenderer:
    def __init__(self, timeout_ms: int = 30000, wait_until: str = "networkidle") -> None:
        self.timeout_ms = timeout_ms
        self.wait_until = wait_until

    def render(self, url: str) -> RenderedPage:
        from playwright.sync_api import sync_playwright

        captured: list[dict] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()

            def _on_response(resp) -> None:
                ctype = resp.headers.get("content-type", "")
                if "application/json" in ctype:
                    try:
                        captured.append(resp.json())
                    except Exception:
                        pass

            page.on("response", _on_response)
            try:
                page.goto(url, wait_until=self.wait_until, timeout=self.timeout_ms)
                html = page.content()
                final_url = page.url
            finally:
                browser.close()
        return RenderedPage(url=url, html=html, xhr_json=captured, final_url=final_url)
