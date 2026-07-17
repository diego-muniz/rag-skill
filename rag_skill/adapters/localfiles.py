from __future__ import annotations

import re
from pathlib import Path

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.convert import extract_title, html_to_markdown

_SPEC_SUFFIXES = {".json", ".yaml", ".yml"}


def _visible_files(root: Path) -> list[Path]:
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts)
    )


def _md_title(text: str, fallback: str) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else fallback


class LocalFilesAdapter:
    name = "localfiles"
    robots_policy = "honor"

    def probe(self, source: Source) -> ProbeResult:
        root = Path(source.location)
        if not root.is_dir():
            return ProbeResult(adapter=self.name, score=0.0)
        files = _visible_files(root)
        return ProbeResult(adapter=self.name, score=1.0, metadata={
            "specs": sum(1 for f in files if f.suffix in _SPEC_SUFFIXES),
            "html": sum(1 for f in files if f.suffix in {".html", ".htm"}),
            "md": sum(1 for f in files if f.suffix == ".md"),
        })

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        root = Path(source.location)
        openapi = OpenAPIAdapter()
        docs: list[RawDoc] = []
        for f in _visible_files(root):
            if f.suffix in _SPEC_SUFFIXES:
                sub = Source(id=source.id, location=str(f), adapter="openapi")
                try:
                    docs.extend(openapi.ingest(sub, ws))
                except ValueError:
                    ws.report.notes.append(f"skipped non-OpenAPI file: {f.name}")
            elif f.suffix in {".html", ".htm"}:
                html = f.read_text(encoding="utf-8", errors="replace")
                docs.append(RawDoc(raw_type="html-page", source_id=source.id,
                                   source_url=str(f), content=html_to_markdown(html),
                                   metadata={"title": extract_title(html) or f.stem}))
            elif f.suffix == ".md":
                text = f.read_text(encoding="utf-8", errors="replace")
                docs.append(RawDoc(raw_type="md-file", source_id=source.id,
                                   source_url=str(f), content=text,
                                   metadata={"title": _md_title(text, f.stem)}))
        return docs
