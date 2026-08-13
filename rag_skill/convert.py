from __future__ import annotations

import re


def _markitdown_fallback(html: str) -> str:
    try:
        import io

        from markitdown import MarkItDown, StreamInfo

        res = MarkItDown().convert_stream(
            io.BytesIO(html.encode("utf-8")),
            stream_info=StreamInfo(extension=".html", mimetype="text/html"),
        )
        return (res.text_content or "").strip()
    except Exception:
        try:
            from markdownify import markdownify

            return markdownify(html, heading_style="ATX").strip()
        except Exception:
            return ""


def converters_available() -> list[str]:
    """Which HTML→markdown backends can actually be imported right now."""
    available = []
    for name in ("trafilatura", "markitdown", "markdownify"):
        try:
            __import__(name)
            available.append(name)
        except Exception:
            pass
    return available


def html_to_markdown(html: str, url: str = "") -> str:
    md = ""
    try:
        import trafilatura

        md = (trafilatura.extract(html, url=url or None, output_format="markdown",
                                  include_links=True, include_tables=True) or "").strip()
    except Exception:
        md = ""
    if len(md) >= 80:
        return md
    fallback = _markitdown_fallback(html)
    return fallback if len(fallback) > len(md) else md or fallback


def html_to_text(html: str) -> str:
    try:
        import trafilatura

        text = (trafilatura.extract(html) or "").strip()
        if text:
            return text
    except Exception:
        pass
    return re.sub(r"<[^>]+>", " ", html).strip()


def extract_title(content: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", content, re.S | re.I)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"<h1[^>]*>(.*?)</h1>", content, re.S | re.I)
    if m:
        return re.sub(r"<[^>]+>|\s+", " ", m.group(1)).strip()
    m = re.search(r"^#\s+(.+)$", content, re.M)
    if m:
        return m.group(1).strip()
    return ""
