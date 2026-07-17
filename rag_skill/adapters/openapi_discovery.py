from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel

from rag_skill.adapters.openapi import _count_operations, _parse_spec
from rag_skill.net import FetchBlockedError, FetchSession

_COMMON_PATHS = ["/openapi.json", "/openapi.yaml", "/swagger.json",
                 "/openapi-v1.json", "/openapi-v2.json", "/openapi-v3.json", "/api-docs"]
_HTML_SPEC_RE = re.compile(r'(?:href|src|spec-url)=["\']([^"\']+\.(?:json|ya?ml))["\']', re.I)
_TOKEN_RE = re.compile(r"-v(\d+)\.(?:json|ya?ml)$|-v(\d+)$", re.I)
_SEED_V_RE = re.compile(r"/v(\d+)(?:/|$)")


class SpecCandidate(BaseModel):
    url: str
    version_token: str | None = None
    info_version: str = ""
    operations: int = 0
    title: str = ""


def _token_of(url: str) -> str | None:
    m = _TOKEN_RE.search(urlparse(url).path)
    if not m:
        return None
    return f"v{m.group(1) or m.group(2)}"


def discover_specs(seed_url: str, session: FetchSession, seed_html: str = "", xhr_json=None) -> list[SpecCandidate]:
    origin = "{0.scheme}://{0.netloc}".format(urlparse(seed_url))
    urls = [origin + p for p in _COMMON_PATHS]
    urls += [urljoin(seed_url, u) for u in _HTML_SPEC_RE.findall(seed_html)]
    seen: set[str] = set()
    out: list[SpecCandidate] = []
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        try:
            resp = session.get(url)
        except FetchBlockedError:
            continue
        if resp.status != 200:
            continue
        spec = _parse_spec(resp.text)
        if not spec or _count_operations(spec) == 0:
            continue
        info = spec.get("info", {})
        out.append(SpecCandidate(url=url, version_token=_token_of(url),
                                 info_version=str(info.get("version", "")),
                                 operations=_count_operations(spec),
                                 title=info.get("title", "")))
    for i, blob in enumerate(xhr_json or []):
        if isinstance(blob, dict) and ("openapi" in blob or "swagger" in blob) \
                and isinstance(blob.get("paths"), dict) and blob["paths"]:
            # spec exposto via XHR — registrado, ingestão por XHR é melhoria futura
            out.append(SpecCandidate(url=f"{seed_url}#xhr-{i}",
                                     version_token=None,
                                     info_version=str(blob.get("info", {}).get("version", "")),
                                     operations=len(blob["paths"]),
                                     title=str(blob.get("info", {}).get("title", "XHR spec"))))
    return out


def _numeric_version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)) or (0,)


def select_specs(seed_url: str, candidates: list[SpecCandidate],
                 api_version: str | None) -> list[SpecCandidate]:
    if not candidates:
        return []
    if api_version == "all":
        return list(candidates)
    if api_version in ("legacy", "v0"):
        chosen = [c for c in candidates if c.version_token is None]
        if not chosen:
            raise ValueError("no unversioned/legacy spec found")
        return chosen[:1]
    if api_version:
        chosen = [c for c in candidates if c.version_token == api_version]
        if not chosen:
            raise ValueError(f"no spec with version {api_version}; "
                             f"found: {sorted({c.version_token or 'legacy' for c in candidates})}")
        return chosen[:1]
    seed_v = _SEED_V_RE.search(urlparse(seed_url).path)
    if seed_v:
        wanted = f"v{seed_v.group(1)}"
        hit = [c for c in candidates if c.version_token == wanted]
        if hit:
            return hit[:1]
    tokened = [c for c in candidates if c.version_token]
    if tokened:
        return [max(tokened, key=lambda c: int(c.version_token[1:]))]
    return [max(candidates, key=lambda c: _numeric_version(c.info_version))]
