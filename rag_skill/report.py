from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class BuildReport(BaseModel):
    fetch_failures: list[dict[str, Any]] = Field(default_factory=list)
    dedup_skipped: list[str] = Field(default_factory=list)
    robots_exempt: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    organize: dict[str, Any] = Field(default_factory=lambda: {"provider": "fallback"})
    counts: dict[str, int] = Field(default_factory=dict)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
