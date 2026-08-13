"""Find the machine-readable API spec behind a documentation site.

Brute-forcing `/openapi.json` finds a spec on roughly one site in six. The rest
*do* publish one — they just point at it from somewhere else: a Mintlify
`docs.json`, a Redoc/Scalar/Swagger-UI element attribute, a JS bundle constant, a
JSON blob inlined in the page, or a catalog endpoint listing many specs. This
module knows those hiding places. Everything here is deterministic parsing — no
model in the loop.
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

# Attributes/keys that documentation renderers use to point at their spec:
#   Redoc/RapiDoc  <redoc spec-url="...">        Scalar    <script data-url="...">
#   Swagger UI     SwaggerUIBundle({url: "..."}) Stoplight apiDescriptionUrl="..."
_ATTR_SPEC_RE = re.compile(
    r"""(?:spec-?url|data-url|apiDescriptionUrl|specUrl|swaggerUrl|definitionUrl|"""
    r"""apiDescriptionDocument|specPath|openapi(?:Url|Path|Spec)?)"""
    # The key may be a JSON string ("openapi": "...") or a bare attribute (spec-url=...).
    # No closing quote is required: Coinbase's value continues past the filename
    # ("…/cde-spec.json get /private/accept_block_rfq"), and the capture already stops
    # at the first quote or space.
    r"""["']?\s*[=:]\s*["']([^"'\s]+)""",
    re.I,
)
# Any quoted path that both ends in a spec extension and *looks* like a spec. The
# second half matters: without it every JSON asset on the page becomes a candidate.
_PATHY_SPEC_RE = re.compile(
    r"""["'(]((?:https?://|/)[^"'\s()]*"""
    r"""(?:openapi|swagger|api-?docs?|api-?spec|/spec)[^"'\s()]*\.(?:json|ya?ml))["')]""",
    re.I,
)
_ANY_SPEC_RE = re.compile(r"""["'(]([^"'\s()]+\.(?:json|ya?ml))["')]""", re.I)
_SPEC_HINT_RE = re.compile(r"(openapi|swagger|api-?docs?|api-?spec|/spec[./-])", re.I)

_SCRIPT_JSON_RE = re.compile(
    r"<script[^>]+type=[\"'](?:application/json|application/ld\+json)[\"'][^>]*>(.*?)</script>",
    re.S | re.I,
)
_NEXT_DATA_RE = re.compile(r"<script[^>]+id=[\"']__NEXT_DATA__[\"'][^>]*>(.*?)</script>", re.S | re.I)

# Keys a "here are all my APIs" catalog uses for each spec (HubSpot: openApi).
_CATALOG_KEYS = ("openapi", "openapiurl", "openapispec", "specurl", "swaggerurl",
                 "definitionurl", "spec", "url")
# RFC 9727 publishes an API catalog as a linkset whose entries carry `service-desc`
# links pointing at each API's description document.
_LINKSET_DESC_KEYS = ("service-desc", "service-doc", "describedby")

# RFC 9727 well-known location, plus the extension some publishers add.
API_CATALOG_PATHS = ("/.well-known/api-catalog", "/.well-known/api-catalog.json")

MAX_CATALOG_SPECS = 60


def _abs(base: str, ref: str) -> str | None:
    ref = ref.strip()
    if not ref or ref.startswith(("data:", "mailto:", "#")):
        return None
    if ref.startswith("//"):
        ref = "https:" + ref
    url = urljoin(base, ref)
    return url if url.startswith(("http://", "https://")) else None


def spec_urls_from_html(html: str, base_url: str) -> list[str]:
    """Spec URLs advertised by the page itself (attributes, JS constants, links)."""
    found: list[str] = []
    # Next.js and friends inline their props as an escaped JSON string, so the
    # interesting keys read `\"specUrl\":\"...\"` in the raw markup — and when the
    # payload is JSON inside a JS string inside JSON, twice over.
    haystacks = [html]
    unescaped = html
    for _ in range(2):
        if '\\"' not in unescaped:
            break
        unescaped = unescaped.replace('\\"', '"')
        haystacks.append(unescaped)
    for regex in (_ATTR_SPEC_RE, _PATHY_SPEC_RE):
        for ref in {r for h in haystacks for r in regex.findall(h)}:
            if not re.search(r"\.(json|ya?ml)($|[?#])", ref, re.I):
                continue
            url = _abs(base_url, ref)
            if url:
                found.append(url)
    # Anchors offering the spec as a download ("Download the OpenAPI spec").
    for m in re.finditer(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>(.{0,120}?)</a>", html, re.S | re.I):
        href, label = m.group(1), re.sub(r"<[^>]+>", " ", m.group(2))
        if re.search(r"\.(json|ya?ml)($|[?#])", href, re.I) and _SPEC_HINT_RE.search(
                href + " " + label):
            url = _abs(base_url, href)
            if url:
                found.append(url)
    return list(dict.fromkeys(found))


def spec_urls_from_js(js: str, base_url: str) -> list[str]:
    """Spec URLs baked into a bundled JS chunk (Next.js docs shells do this)."""
    found = []
    for ref in _ANY_SPEC_RE.findall(js):
        if _SPEC_HINT_RE.search(ref):
            url = _abs(base_url, ref)
            if url:
                found.append(url)
    return list(dict.fromkeys(found))


def _walk(obj, fn) -> None:
    if isinstance(obj, dict):
        fn(obj)
        for v in obj.values():
            _walk(v, fn)
    elif isinstance(obj, list):
        for v in obj:
            _walk(v, fn)


def spec_urls_from_docs_config(config: dict, base_url: str) -> list[str]:
    """Mintlify `docs.json`/`mint.json` (and lookalikes) name their spec explicitly.

    The `openapi` key appears at the root and again inside individual navigation
    groups, as a string, a list of strings, or `{"source": "..."}`.
    """
    found: list[str] = []

    def visit(node: dict) -> None:
        for key in ("openapi", "openApi", "asyncapi", "spec"):
            val = node.get(key)
            for ref in _flatten_refs(val):
                if re.search(r"\.(json|ya?ml)($|[?#])", ref, re.I) or ref.startswith("http"):
                    url = _abs(base_url, ref)
                    if url:
                        found.append(url)

    _walk(config, visit)
    return list(dict.fromkeys(found))


def _flatten_hrefs(val) -> list[str]:
    """The `href` values under an RFC 9727 link relation, which may be a list."""
    if isinstance(val, str):
        return [val]
    if isinstance(val, list):
        return [h for v in val for h in _flatten_hrefs(v)]
    if isinstance(val, dict):
        href = val.get("href")
        return [href] if isinstance(href, str) else []
    return []


def _flatten_refs(val) -> list[str]:
    if isinstance(val, str):
        return [val]
    if isinstance(val, list):
        return [r for v in val for r in _flatten_refs(v)]
    if isinstance(val, dict):
        return [r for k in ("source", "url", "openapi", "file") for r in _flatten_refs(val.get(k))]
    return []


def is_openapi_blob(obj) -> bool:
    return (isinstance(obj, dict) and ("openapi" in obj or "swagger" in obj)
            and isinstance(obj.get("paths"), dict) and bool(obj["paths"]))


def embedded_specs_from_html(html: str) -> list[dict]:
    """Whole specs inlined into the page (script blobs, __NEXT_DATA__ props)."""
    out: list[dict] = []
    for blob in _NEXT_DATA_RE.findall(html) + _SCRIPT_JSON_RE.findall(html):
        try:
            data = json.loads(blob)
        except (json.JSONDecodeError, ValueError):
            continue
        _walk(data, lambda node: out.append(node) if is_openapi_blob(node) else None)
    # Dedupe by (title, path count) — the same spec often appears in several props.
    seen, uniq = set(), []
    for spec in out:
        key = (str(spec.get("info", {}).get("title", "")), len(spec.get("paths", {})))
        if key not in seen:
            seen.add(key)
            uniq.append(spec)
    return uniq


def catalog_spec_urls(text: str, base_url: str) -> list[str]:
    """Spec URLs listed by an API *catalog* document.

    HubSpot serves one at /public/api/spec/v1/specs: a JSON list where every API
    version carries an `openApi` URL. One request there replaces guessing.
    """
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return []
    if is_openapi_blob(data):
        return []
    found: list[str] = []

    def visit(node: dict) -> None:
        for key, val in node.items():
            lowered = key.lower()
            if lowered in _LINKSET_DESC_KEYS:
                for link in _flatten_hrefs(val):
                    url = _abs(base_url, link)
                    if url:
                        found.append(url)
                continue
            if lowered not in _CATALOG_KEYS or not isinstance(val, str):
                continue
            if not val.startswith(("http://", "https://", "/")):
                continue
            url = _abs(base_url, val)
            if url:
                found.append(url)

    _walk(data, visit)
    # A catalog may list documentation pages alongside description documents — Zoom's
    # service-desc links point at HTML guides. Keep only what could be a spec, or the
    # probe spends dozens of requests learning that each page is HTML.
    plausible = [u for u in dict.fromkeys(found)
                 if re.search(r"\.(json|ya?ml)($|[?#])", u, re.I) or _SPEC_HINT_RE.search(u)]
    return plausible[:MAX_CATALOG_SPECS]


def config_urls(seed_url: str) -> list[str]:
    """Where a docs-platform config file might live for this seed."""
    names = ("docs.json", "mint.json", "docusaurus.config.json")
    out = []
    for root in _path_roots(seed_url):
        out += [root.rstrip("/") + "/" + n for n in names]
    return list(dict.fromkeys(out))


def _path_roots(seed_url: str) -> list[str]:
    """Origin plus each ancestor directory of the seed path, shortest first.

    HubSpot's docs live under /docs, so its config and spec sit at /docs/... — the
    origin alone would never find them.
    """
    parsed = urlparse(seed_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    roots = [origin]
    segments = [s for s in parsed.path.split("/") if s]
    for i in range(1, min(len(segments), 3) + 1):
        candidate = origin + "/" + "/".join(segments[:i])
        if not re.search(r"\.\w{2,5}$", segments[i - 1]):
            roots.append(candidate)
    return list(dict.fromkeys(roots))


COMMON_SPEC_NAMES = (
    "openapi.json", "openapi.yaml", "openapi.yml", "swagger.json", "swagger.yaml",
    "spec.json", "api-docs", "api-docs.json", "openapi-v2.json", "openapi-v3.json",
    "openapi/spec.json", "swagger/v1/swagger.json", ".well-known/openapi.json",
)


def candidate_paths(seed_url: str, deep: bool = True) -> list[str]:
    """Brute-force candidates, rooted at the origin *and* the seed's own path."""
    roots = _path_roots(seed_url) if deep else _path_roots(seed_url)[:1]
    names = COMMON_SPEC_NAMES if deep else COMMON_SPEC_NAMES[:6]
    return list(dict.fromkeys(
        root.rstrip("/") + "/" + name for root in roots for name in names))
