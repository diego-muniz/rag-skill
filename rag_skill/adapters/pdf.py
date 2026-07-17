from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.pdf_engine import docling_available, docling_to_markdown, plumber_to_markdown
from rag_skill.sections import split_markdown_sections

if TYPE_CHECKING:
    from rag_skill.net import FetchSession


class PdfAdapter:
    name = "pdf"
    robots_policy = "honor"

    def __init__(self, session: "FetchSession | None" = None, engine: str = "auto") -> None:
        self.session = session
        self.engine = engine

    def _local_path(self, source: Source, ws: Workspace) -> Path:
        dest = ws.raw_dir / f"{source.id}.pdf"
        loc = source.location
        if loc.startswith(("http://", "https://")):
            # PDFs are binary: fetched directly (text cache in FetchSession is text-only)
            with httpx.stream("GET", loc, timeout=60.0, follow_redirects=True,
                              headers={"User-Agent": "rag-skill/0.1"}) as resp:
                resp.raise_for_status()
                with dest.open("wb") as fh:
                    for chunk in resp.iter_bytes():
                        fh.write(chunk)
        else:
            dest.write_bytes(Path(loc).read_bytes())
        return dest

    def probe(self, source: Source) -> ProbeResult:
        loc = source.location
        looks_pdf = loc.lower().endswith(".pdf")
        if not looks_pdf and Path(loc).is_file():
            looks_pdf = Path(loc).read_bytes()[:5] == b"%PDF-"
        if not looks_pdf:
            return ProbeResult(adapter=self.name, score=0.0)
        if Path(loc).is_file():
            try:
                import pdfplumber

                with pdfplumber.open(loc) as pdf:
                    return ProbeResult(adapter=self.name, score=1.0,
                                       metadata={"pages": len(pdf.pages),
                                                 "title": str((pdf.metadata or {}).get("Title") or "")})
            except Exception:
                return ProbeResult(adapter=self.name, score=0.0)
        return ProbeResult(adapter=self.name, score=1.0, metadata={"pages": 0, "title": ""})

    def _to_markdown(self, path: Path, ws: Workspace) -> tuple[str, dict]:
        engine = self.engine
        if engine == "auto":
            engine = "docling" if docling_available() else "poppler"
        if engine == "docling":
            if not docling_available():
                raise ValueError("docling not installed — run: rag-skill setup pdf "
                                 "(or: uv pip install 'rag-skill[pdf]')")
            ws.report.notes.append("pdf engine: docling")
            return docling_to_markdown(path)
        ws.report.notes.append("pdf engine: poppler (pdfplumber fallback)")
        return plumber_to_markdown(path)

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        path = self._local_path(source, ws)
        md, meta = self._to_markdown(path, ws)
        source.options["pin_version"] = meta.get("moddate", "")
        docs: list[RawDoc] = []
        for section in split_markdown_sections(md):
            docs.append(RawDoc(
                raw_type="pdf-section",
                source_id=source.id,
                source_url=(f"{source.location}#page={section.page_start}"
                            if section.page_start else source.location),
                content=section.content,
                metadata={"title": section.title, "section": section.section},
            ))
        if not docs:
            raise ValueError(f"no extractable sections in PDF {source.location}")
        return docs
