from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import yaml

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.net import FetchBlockedError

if TYPE_CHECKING:
    from rag_skill.net import FetchSession

_HTTP_METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")


def _load_spec_text(location: str) -> str:
    if location.startswith(("http://", "https://")):
        resp = httpx.get(location, timeout=30.0, follow_redirects=True,
                         headers={"User-Agent": "rag-skill/0.1"})
        resp.raise_for_status()
        return resp.text
    return Path(location).read_text(encoding="utf-8")


def _parse_spec(text: str) -> dict[str, Any] | None:
    try:
        spec = json.loads(text)
    except json.JSONDecodeError:
        try:
            spec = yaml.safe_load(text)
        except yaml.YAMLError:
            return None
    if not isinstance(spec, dict) or not ("openapi" in spec or "swagger" in spec):
        return None
    if not isinstance(spec.get("paths"), dict):
        return None
    return spec


def _count_operations(spec: dict) -> int:
    return sum(
        1
        for item in spec["paths"].values()
        if isinstance(item, dict)
        for m in item
        if m in _HTTP_METHODS
    )


# Deeper than any schema a human reads, and a bound on how far a self-referential
# one is followed before it is truncated.
MAX_SCHEMA_DEPTH = 24


def _resolve_refs(spec: dict, location: str, ws: Workspace) -> dict:
    """Inline every `$ref` the spec can resolve, and survive the ones it cannot.

    Same-document refs — nearly all of them — are resolved by the memoized resolver
    below, which expands each pointer once and shares the result. Whole-document
    expansion via jsonref is not viable here: its proxies hand back a fresh object on
    every dereference, so a recursive schema grows without bound and a large spec
    (Stripe's, Square's) never finishes.

    Refs into other documents are left as `$ref` strings and reported. Vendors who
    use them mostly point at files they never published, so fetching would fail
    anyway, and a spec that renders with a few opaque pointers beats no spec at all.
    """
    resolved = _resolve_local_refs(spec)
    external = _external_refs(resolved)
    if external:
        sample = ", ".join(sorted(external)[:3])
        ws.report.notes.append(
            f"{location}: {len(external)} $ref(s) point outside the document and are kept "
            f"as pointers ({sample})")
    return resolved


def _external_refs(node, found: set[str] | None = None, depth: int = 0) -> set[str]:
    found = set() if found is None else found
    if depth > MAX_SCHEMA_DEPTH or len(found) > 50:
        return found
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and not ref.startswith("#/"):
            found.add(ref)
        for value in node.values():
            _external_refs(value, found, depth + 1)
    elif isinstance(node, list):
        for value in node:
            _external_refs(value, found, depth + 1)
    return found


def _pointer(spec: dict, ref: str):
    """Follow a same-document JSON pointer, or None when it dangles."""
    target = spec
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, dict) or part not in target:
            return None
        target = target[part]
    return target


def _direct_refs(node, found: set[str] | None = None) -> set[str]:
    """The same-document pointers written inside one node, not following them."""
    found = set() if found is None else found
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/"):
            found.add(ref)
            return found  # a $ref node carries nothing else worth reading
        for value in node.values():
            _direct_refs(value, found)
    elif isinstance(node, list):
        for value in node:
            _direct_refs(value, found)
    return found


def _cyclic_pointers(spec: dict) -> set[str]:
    """Pointers that can reach themselves, directly or through other pointers.

    Inlining one of those has no fixed point, and specs are full of them: Stripe's
    schemas reference each other in large mutually-recursive clusters. Identifying
    them once, up front, is what lets every other pointer be expanded exactly once
    and cached — the difference between a build that finishes and one that does not.
    """
    edges: dict[str, set[str]] = {}
    stack = list(_direct_refs(spec))
    while stack:
        ref = stack.pop()
        if ref in edges:
            continue
        target = _pointer(spec, ref)
        edges[ref] = _direct_refs(target) if target is not None else set()
        stack.extend(edges[ref] - edges.keys())

    cyclic: set[str] = set()
    # Iterative DFS: a node is cyclic when an edge leads back into the current path.
    WHITE, GREY, BLACK = 0, 1, 2
    color = dict.fromkeys(edges, WHITE)
    for root in edges:
        if color[root] != WHITE:
            continue
        path: list[str] = [root]
        pending = [iter(edges[root])]
        color[root] = GREY
        while path:
            try:
                nxt = next(pending[-1])
            except StopIteration:
                color[path.pop()] = BLACK
                pending.pop()
                continue
            if color.get(nxt) == GREY:
                cyclic.update(path[path.index(nxt):])
            elif color.get(nxt) == WHITE:
                color[nxt] = GREY
                path.append(nxt)
                pending.append(iter(edges[nxt]))
    return cyclic


def _resolve_local_refs(spec: dict) -> dict:
    """Best-effort inlining of same-document refs, leaving unresolvable ones as-is.

    Each pointer is expanded once and the result shared. Re-expanding at every
    occurrence is combinatorial — Stripe's and Square's specs never finish that way.

    Caching has one subtlety. When a pointer's expansion had to be truncated because
    an *enclosing* pointer was already being expanded, the result is specific to that
    context and must not be reused elsewhere. Truncation caused by the pointer's own
    recursion is context-independent, so those results are cached like any other.
    Each expansion therefore reports which active pointers it had to cut.
    """
    cyclic = _cyclic_pointers(spec)
    # Two context-independent caches: one for expansions that may unfold a recursive
    # schema once, one for expansions nested inside such an unfolding.
    cache: dict[bool, dict[str, object]] = {False: {}, True: {}}

    def walk(node, terminal: bool):
        if isinstance(node, dict):
            ref = node.get("$ref")
            if isinstance(ref, str) and ref.startswith("#/"):
                recursive = ref in cyclic
                if recursive and terminal:
                    # Already inside an unfolded recursive schema — stop here.
                    return node
                if ref in cache[recursive or terminal]:
                    return cache[recursive or terminal][ref]
                target = _pointer(spec, ref)
                if target is None:
                    return node  # dangling: keep as documentation
                # Unfolding a recursive schema switches to terminal mode, so its own
                # members stay pointers and the expansion stays finite.
                resolved = walk(target, terminal or recursive)
                cache[recursive or terminal][ref] = resolved
                return resolved
            return {k: walk(v, terminal) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, terminal) for v in node]
        return node

    return walk(spec, False)


class OpenAPIAdapter:
    name = "openapi"
    robots_policy = "honor"

    def __init__(self, session: FetchSession | None = None) -> None:
        self.session = session

    def _load(self, location: str, robots_exempt: bool = False) -> str:
        if self.session is not None and location.startswith(("http://", "https://")):
            resp = self.session.get(location, robots_exempt=robots_exempt)
            if resp.status != 200:
                raise OSError(f"HTTP {resp.status} fetching {location}")
            return resp.text
        return _load_spec_text(location)

    def probe(self, source: Source) -> ProbeResult:
        try:
            spec = _parse_spec(self._load(source.location))
        except (OSError, ValueError, httpx.HTTPError, httpx.InvalidURL, FetchBlockedError):
            spec = None
        if spec is None or _count_operations(spec) == 0:
            return ProbeResult(adapter=self.name, score=0.0)
        info = spec.get("info", {})
        return ProbeResult(
            adapter=self.name,
            score=1.0,
            metadata={
                "title": info.get("title", ""),
                "version": str(info.get("version", "")),
                "operations": _count_operations(spec),
                "servers": [s.get("url", "") for s in spec.get("servers", [])],
            },
        )

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        text = self._load(source.location, bool(source.options.get("robots_exempt")))
        (ws.raw_dir / f"{source.id}-openapi.json").write_text(text, encoding="utf-8")
        spec = _parse_spec(text)
        if spec is None:
            raise ValueError(f"not a parseable OpenAPI spec: {source.location}")
        resolved = _resolve_refs(spec, source.location, ws)

        servers = resolved.get("servers", [])
        schemes = resolved.get("components", {}).get("securitySchemes", {})
        docs: list[RawDoc] = [
            RawDoc(
                raw_type="openapi-facts",
                source_id=source.id,
                source_url=source.location,
                content={
                    "info": resolved.get("info", {}),
                    "version": str(resolved.get("info", {}).get("version", "")),
                    "servers": servers,
                    "security_schemes": schemes,
                    "tags": resolved.get("tags", []),
                },
            )
        ]
        for path, item in resolved["paths"].items():
            if not isinstance(item, dict):
                continue
            for method, op in item.items():
                if method not in _HTTP_METHODS or not isinstance(op, dict):
                    continue
                op_id = op.get("operationId")
                anchor = f"#operation/{op_id}" if op_id else f"#{method.upper()} {path}"
                docs.append(
                    RawDoc(
                        raw_type="openapi-operation",
                        source_id=source.id,
                        source_url=f"{source.location}{anchor}",
                        content={
                            "method": method.upper(),
                            "path": path,
                            "operation": op,
                            "servers": servers,
                            "security_schemes": schemes,
                        },
                    )
                )
        return docs
