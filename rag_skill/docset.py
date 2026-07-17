from __future__ import annotations

import hashlib
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from rag_skill.adapters.base import RawDoc
from rag_skill.textutil import slugify

Kind = Literal["endpoint", "guide", "concept"]

_CONCEPT_URL_MARKERS = ("/concepts/", "/overview/")
_CONCEPT_SECTIONS = {"concepts", "core resources"}


class DocumentMeta(BaseModel):
    id: str
    kind: Kind
    title: str
    source_id: str
    source_url: str
    content_hash: str = ""
    method: Optional[str] = None
    path: Optional[str] = None
    operation_id: Optional[str] = None
    tag: Optional[str] = None
    deprecated: bool = False
    sandbox_url: Optional[str] = None
    prod_url: Optional[str] = None
    module: Optional[str] = None
    section: Optional[str] = None
    filename: str = ""


class SourcePin(BaseModel):
    id: str
    kind: str
    location: str
    adapter: str
    version: Optional[str] = None
    etag: Optional[str] = None
    commit: Optional[str] = None
    fetched_at: str = ""
    recipe_version: Optional[str] = None
    include: Optional[list] = None


class DocSet(BaseModel):
    ragskill_version: str = "0.1.0"
    name: str
    created_at: str = ""
    sources: list[SourcePin] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    documents: list[DocumentMeta] = Field(default_factory=list)


def classify_kind(raw: RawDoc) -> Kind:
    if raw.raw_type == "openapi-operation":
        return "endpoint"
    if raw.raw_type == "pdf-section":
        return "concept"
    url = raw.source_url.lower()
    if any(m in url for m in _CONCEPT_URL_MARKERS):
        return "concept"
    if str(raw.metadata.get("section_label", "")).lower() in _CONCEPT_SECTIONS:
        return "concept"
    return "guide"


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _apply_suffix(doc: DocumentMeta, suffix: str) -> None:
    doc.id = f"{doc.id}-{suffix}"
    stem, dot, ext = doc.filename.rpartition(".")
    doc.filename = f"{stem}-{suffix}{dot}{ext}" if stem else f"{doc.filename}-{suffix}"


def ensure_unique(docs: list[DocumentMeta]) -> list[DocumentMeta]:
    seen: set[str] = set()
    for doc in docs:
        if doc.id in seen:
            if doc.tag:
                _apply_suffix(doc, slugify(doc.tag))
            if doc.id in seen:
                _apply_suffix(doc, doc.source_id)
            counter = 2
            while doc.id in seen:
                base_id, base_fn = doc.id, doc.filename
                _apply_suffix(doc, str(counter))
                if doc.id in seen:  # desfaz e tenta próximo contador
                    doc.id, doc.filename = base_id, base_fn
                counter += 1
        seen.add(doc.id)
    return docs
