from __future__ import annotations

import statistics
from pathlib import Path


def docling_available() -> bool:
    try:
        import docling  # noqa: F401

        return True
    except Exception:
        return False


def docling_to_markdown(path: Path) -> tuple[str, dict]:
    from docling.document_converter import DocumentConverter

    result = DocumentConverter().convert(str(path))
    md = result.document.export_to_markdown()
    meta = {"pages": getattr(result.document, "num_pages", 0) or 0,
            "title": path.stem, "moddate": ""}
    return md, meta


def plumber_to_markdown(path: Path) -> tuple[str, dict]:
    import pdfplumber

    lines: list[dict] = []
    with pdfplumber.open(path) as pdf:
        pdf_meta = pdf.metadata or {}
        meta = {"pages": len(pdf.pages),
                "title": str(pdf_meta.get("Title") or path.stem),
                "moddate": str(pdf_meta.get("ModDate") or pdf_meta.get("CreationDate") or "")}
        for pno, page in enumerate(pdf.pages, 1):
            has_images = bool(page.images)
            first_on_page = True
            for raw in page.extract_text_lines():
                chars = raw.get("chars") or []
                text = (raw.get("text") or "").strip()
                if not chars or not text:
                    continue
                size = statistics.median(c["size"] for c in chars)
                bold_chars = sum(1 for c in chars if "bold" in str(c.get("fontname", "")).lower())
                lines.append({"text": text, "size": size, "page": pno,
                              "bold": bold_chars > len(chars) / 2,
                              "first_on_page": first_on_page,
                              "page_has_images": has_images and first_on_page})
                first_on_page = False

    if not lines:
        return "", meta
    body_size = statistics.mode(round(ln["size"], 1) for ln in lines)

    out: list[str] = []
    prev_level: int | None = None
    prev_page = 0
    for ln in lines:
        if ln["page"] != prev_page:
            out.append(f"<!-- page:{ln['page']} -->")
            prev_page = ln["page"]
            if ln["page_has_images"]:
                out.append(f"> [figure omitted — see source PDF p.{ln['page']}]")
        if ln["size"] < body_size * 0.7:
            prev_level = None
            continue  # footnotes / fine print
        level = None
        if ln["bold"] and ln["size"] >= body_size * 1.3:
            level = 1
        elif ln["bold"] and ln["size"] >= body_size * 1.1:
            level = 2
        if level:
            if level == prev_level and out and out[-1].startswith("#" * level + " "):
                out[-1] += " " + ln["text"]          # heading quebrado em 2 linhas
            else:
                out.append("#" * level + " " + ln["text"])
        else:
            out.append(ln["text"])
        prev_level = level
    return "\n\n".join(out) + "\n", meta
