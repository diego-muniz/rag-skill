from __future__ import annotations

import datetime as dt
import re
from urllib.parse import urljoin, urlparse

from rag_skill.adapters.base import RawDoc, Source, Workspace
from rag_skill.docset import (
    DocSet,
    DocumentMeta,
    SourcePin,
    classify_kind,
    ensure_unique,
    sha256_text,
)
from rag_skill.render.openapi_md import render_endpoint
from rag_skill.textutil import clamp_stem, endpoint_filename, slugify


def _endpoint_meta(raw: RawDoc) -> DocumentMeta:
    op = raw.content["operation"]
    method, path = raw.content["method"], raw.content["path"]
    fname = endpoint_filename(method, path)
    return DocumentMeta(
        id=fname.removesuffix(".md"),
        kind="endpoint",
        title=op.get("summary") or f"{method} {path}",
        source_id=raw.source_id,
        source_url=raw.source_url,
        method=method,
        path=path,
        operation_id=op.get("operationId"),
        tag=(op.get("tags") or [None])[0],
        deprecated=bool(op.get("deprecated")),
        section=raw.metadata.get("section"),
        filename=fname,
    )


def _guide_meta(raw: RawDoc) -> DocumentMeta:
    title = raw.metadata.get("title") or raw.source_url.rstrip("/").rsplit("/", 1)[-1]
    slug = clamp_stem(slugify(title)) or "untitled"
    meta = DocumentMeta(
        id=slug, kind=classify_kind(raw), title=title,
        source_id=raw.source_id, source_url=raw.source_url,
        section=raw.metadata.get("section") or raw.metadata.get("section_label"),
        filename=f"{slug}.md",
    )
    # A reference page with no spec behind it still documents an operation; recover
    # the method and path so it is indexed as an endpoint rather than as prose.
    op = raw.metadata.get("operation")
    if op:
        meta.kind = "endpoint"
        meta.method, meta.path = op["method"], op["path"]
        fname = endpoint_filename(op["method"], op["path"])
        meta.id, meta.filename = fname.removesuffix(".md"), fname
    return meta


def _guide_body(raw: RawDoc, meta: DocumentMeta) -> str:
    from rag_skill.textutil import front_matter

    body = raw.content if isinstance(raw.content, str) else str(raw.content)
    if "## Source" not in body:
        body += f"\n\n## Source\n\n- [{meta.source_url}]({meta.source_url})\n"
    fields = {"title": meta.title, "kind": meta.kind}
    if meta.method:
        fields |= {"method": meta.method, "path": meta.path}
        server = raw.metadata.get("server")
        if server:
            fields["server"] = server
    fields |= {"sourceUrl": meta.source_url, "contentHash": ""}
    fm = front_matter(fields)
    heading = f"# {meta.method} {meta.path}\n\n" if meta.method else ""
    return fm + "\n" + heading + body


def _set_content_hash_unquoted(text: str, content_hash: str) -> str:
    """Set contentHash field without quoting the value (for sha256: format)."""
    m = re.match(r"^---\n(.*?)\n---(\n|$)", text, re.S)
    if not m:
        return text
    block = m.group(1)
    line = f"contentHash: {content_hash}"
    pattern = re.compile(r"^contentHash:.*$", re.M)
    block = pattern.sub(line, block) if pattern.search(block) else block + "\n" + line
    return f"---\n{block}\n---\n" + text[m.end():]


_RELATIVE_LINK_RE = re.compile(r"(\]\()((?:/(?!/)|\.{1,2}/)[^)\s]*)(\))")


def _link_base(sources: list[Source]) -> str:
    """The documentation location these sources describe, as a base for its links.

    Treated as a directory: the seed names a section of the docs, which is what the
    `../` in a vendor's own links is written relative to.
    """
    for src in sources:
        if src.location.startswith(("http://", "https://")):
            parsed = urlparse(src.location)
            if parsed.netloc and "githubusercontent" not in parsed.netloc:
                return src.location.split("?")[0].rstrip("/") + "/"
    return ""


def _absolutize_links(text: str, base: str) -> str:
    """Point a vendor's links at the site they were written for.

    Specs and pages link to their own docs with `](/docs/guides/...)` or
    `](../admin-api-keys)`. Copied into a skill those resolve nowhere, which is
    exactly the invented-link failure the generated skill promises to avoid.
    """
    if not base:
        return text
    return _RELATIVE_LINK_RE.sub(
        lambda m: f"{m.group(1)}{urljoin(base, m.group(2))}{m.group(3)}", text)


def normalize(raw_docs: list[RawDoc], sources: list[Source], name: str, ws: Workspace) -> DocSet:
    facts: dict = {"authSchemes": [], "servers": [], "apiVersions": [], "counts": {}}
    metas: list[DocumentMeta] = []
    bodies: dict[int, RawDoc] = {}

    for raw in raw_docs:
        if raw.raw_type == "openapi-facts":
            for sname, scheme in raw.content.get("security_schemes", {}).items():
                facts["authSchemes"].append({**scheme, "name": sname, "sourceId": raw.source_id})
            for server in raw.content.get("servers", []):
                facts["servers"].append({**server, "sourceId": raw.source_id})
            if raw.content.get("version"):
                facts["apiVersions"].append(raw.content["version"])
            continue
        meta = _endpoint_meta(raw) if raw.raw_type == "openapi-operation" else _guide_meta(raw)
        bodies[len(metas)] = raw
        metas.append(meta)

    ensure_unique(metas)
    link_base = _link_base(sources)

    for i, meta in enumerate(metas):
        raw = bodies[i]
        # Titles come from spec summaries, which may themselves contain links; they
        # are copied into INDEX.md and the module READMEs.
        meta.title = _absolutize_links(meta.title, link_base)
        # An endpoint recovered from prose has no operation object to render from —
        # its body is the page itself, with the method and path in the front matter.
        if raw.raw_type == "openapi-operation":
            text = render_endpoint(meta, raw.content)
        else:
            text = _guide_body(raw, meta)
        text = _absolutize_links(text, link_base)
        meta.content_hash = sha256_text(text)
        text = _set_content_hash_unquoted(text, meta.content_hash)
        (ws.documents_dir / meta.filename).write_text(text, encoding="utf-8")

    counts = {"endpoint": 0, "guide": 0, "concept": 0}
    for m in metas:
        counts[m.kind] += 1
    facts["counts"] = counts

    now = dt.datetime.now(dt.timezone.utc).isoformat()
    ds = DocSet(
        name=name,
        created_at=now,
        sources=[SourcePin(id=s.id, kind=s.adapter, location=s.location,
                           adapter=s.adapter, fetched_at=now,
                           version=s.options.get("pin_version"),
                           commit=s.options.get("pin_commit"),
                           recipe_version=s.options.get("recipe_version"),
                           include=s.options.get("include")) for s in sources],
        facts=facts,
        documents=metas,
    )
    (ws.root / "docset.json").write_text(ds.model_dump_json(indent=2), encoding="utf-8")
    return ds
