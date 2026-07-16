from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


def _new_report():
    from rag_skill.report import BuildReport

    return BuildReport()

RawType = Literal["openapi-operation", "openapi-facts", "html-page", "pdf-section", "md-file"]


class Source(BaseModel):
    id: str
    location: str
    adapter: str
    options: dict[str, Any] = Field(default_factory=dict)


class RawDoc(BaseModel):
    raw_type: RawType
    source_id: str
    source_url: str
    content: dict[str, Any] | str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProbeResult(BaseModel):
    adapter: str
    score: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


@dataclass
class Workspace:
    root: Path
    report: "BuildReport" = field(default_factory=lambda: _new_report())

    def _dir(self, name: str) -> Path:
        d = self.root / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def raw_dir(self) -> Path:
        return self._dir("raw")

    @property
    def documents_dir(self) -> Path:
        return self._dir("documents")

    @property
    def cache_dir(self) -> Path:
        return self._dir("cache")


class SourceAdapter(Protocol):
    name: str
    robots_policy: str

    def probe(self, source: Source) -> ProbeResult: ...

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]: ...
