"""Extract the OpenAPI operation that ReadMe.io embeds in every reference page.

A ReadMe `/reference/<slug>.md` page has two parts: the prose (description +
business rules), then a `# OpenAPI definition` heading followed by a fenced JSON
block that is a *complete self-contained OpenAPI spec* for that one operation
(paths + components). We split the two, parse the embedded spec, and render it
through the normal OpenAPIAdapter so the endpoint gets the full structured
treatment (param tables, request body schema, responses, errors, cURL) — with
the prose merged into the operation description so the business rules survive.
"""
from __future__ import annotations

import hashlib
import json
import re

from rag_skill.adapters.base import RawDoc, Source, Workspace

_OAS_HEADING = re.compile(r"^#+[ \t]*OpenAPI definition[ \t]*$", re.M)
_FENCE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.S)


def split_readme_openapi(md: str) -> tuple[str, dict | None]:
    """Return (prose, embedded_spec) — spec is None when the page has no OpenAPI block."""
    m = _OAS_HEADING.search(md)
    if not m:
        return md, None
    prose = md[: m.start()].strip()
    fence = _FENCE.search(md[m.end():])
    if not fence:
        return md, None
    try:
        spec = json.loads(fence.group(1))
    except json.JSONDecodeError:
        return md, None
    if not isinstance(spec, dict) or not isinstance(spec.get("paths"), dict):
        return md, None
    return prose, spec


def readme_page_rawdocs(md: str, url: str, source_id: str, ws: Workspace,
                        emit_facts: bool = True) -> list[RawDoc] | None:
    """If the page embeds an OpenAPI operation, return structured RawDocs for it
    (facts + operations, with prose merged into each operation description).
    Returns None when the page is plain prose (caller should keep it as a guide)."""
    prose, spec = split_readme_openapi(md)
    if spec is None:
        return None

    from rag_skill.adapters.openapi import OpenAPIAdapter

    stem = hashlib.sha1(url.encode()).hexdigest()[:12]
    spec_path = ws.raw_dir / f"{source_id}-readme-{stem}.json"
    spec_path.write_text(json.dumps(spec), encoding="utf-8")
    sub = Source(id=f"{source_id}-{stem}", location=str(spec_path), adapter="openapi")
    try:
        raw = OpenAPIAdapter().ingest(sub, ws)
    except ValueError:
        return None

    out: list[RawDoc] = []
    for d in raw:
        # the sub-source id was only to make the raw-spec dump filename unique; the
        # emitted docs must carry the ORIGINAL source id so all pages of one API group
        # into the same module (not one module per page).
        d.source_id = source_id
        if d.raw_type == "openapi-facts":
            if emit_facts:
                out.append(d)
            continue
        # openapi-operation: point back at the ReadMe page and fold in the prose rules
        op = d.content["operation"]
        op_id = op.get("operationId", "")
        d.source_url = f"{url}#operation/{op_id}" if op_id else url
        if prose:
            existing = op.get("description", "").strip()
            op["description"] = f"{prose}\n\n{existing}".strip() if existing else prose
        out.append(d)
    return out or None
