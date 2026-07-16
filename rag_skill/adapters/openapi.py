from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import jsonref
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


def _strip_refs(obj: Any, _active: set[int] | None = None) -> Any:
    """Deep-convert jsonref proxies to plain dict/list, truncating reference cycles."""
    if _active is None:
        _active = set()
    if isinstance(obj, dict):
        oid = id(obj)
        if oid in _active:
            return {"$recursive": True}
        _active.add(oid)
        try:
            return {k: _strip_refs(v, _active) for k, v in obj.items()}
        finally:
            _active.discard(oid)
    if isinstance(obj, list):
        oid = id(obj)
        if oid in _active:
            return []
        _active.add(oid)
        try:
            return [_strip_refs(v, _active) for v in obj]
        finally:
            _active.discard(oid)
    return obj


class OpenAPIAdapter:
    name = "openapi"
    robots_policy = "honor"

    def __init__(self, session: FetchSession | None = None) -> None:
        self.session = session

    def _load(self, location: str) -> str:
        if self.session is not None and location.startswith(("http://", "https://")):
            resp = self.session.get(location)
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
        text = self._load(source.location)
        (ws.raw_dir / f"{source.id}-openapi.json").write_text(text, encoding="utf-8")
        spec = _parse_spec(text)
        if spec is None:
            raise ValueError(f"not a parseable OpenAPI spec: {source.location}")
        resolved: dict = _strip_refs(jsonref.replace_refs(spec, lazy_load=False))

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
