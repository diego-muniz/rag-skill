from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel

from rag_skill.adapters.openapi import _count_operations, _parse_spec
from rag_skill.known_specs import known_catalog_for, known_specs_for
from rag_skill.net import FetchBlockedError, FetchSession, is_private_url
from rag_skill.specfind import (
    API_CATALOG_PATHS,
    candidate_paths,
    catalog_spec_urls,
    config_urls,
    embedded_specs_from_html,
    is_openapi_blob,
    spec_urls_from_html,
    spec_urls_from_js,
)

_TOKEN_RE = re.compile(r"-v(\d+)\.(?:json|ya?ml)$|-v(\d+)$", re.I)
_SEED_V_RE = re.compile(r"/v(\d+)(?:/|$)")
_SCRIPT_SRC_RE = re.compile(r'<script[^>]+src=["\']([^"\']+\.js)["\']', re.I)

# A JS bundle can be megabytes; only a few are worth reading, and only when nothing
# cheaper worked.
MAX_JS_BUNDLES = 6
MAX_CANDIDATES = 40


class SpecCandidate(BaseModel):
    url: str
    version_token: str | None = None
    info_version: str = ""
    operations: int = 0
    title: str = ""
    origin: str = "probe"
    # Specs found inlined in a page have no URL of their own; carry the document so
    # the build can materialize it to disk instead of re-fetching.
    inline: dict | None = None

    def label(self) -> str:
        return f"{self.title or self.url} [{self.origin}]"


def _token_of(url: str) -> str | None:
    m = _TOKEN_RE.search(urlparse(url).path)
    if not m:
        return None
    return f"v{m.group(1) or m.group(2)}"


def _candidate_from_spec(url: str, spec: dict, origin: str,
                         inline: dict | None = None) -> SpecCandidate:
    info = spec.get("info", {}) if isinstance(spec.get("info"), dict) else {}
    return SpecCandidate(url=url, version_token=_token_of(url),
                         info_version=str(info.get("version", "")),
                         operations=_count_operations(spec),
                         title=str(info.get("title", "")), origin=origin, inline=inline)


class _Probe:
    """Fetch-and-parse helper that never asks for the same URL twice."""

    def __init__(self, session: FetchSession, seed_url: str = "") -> None:
        self.session = session
        # A seed that is itself internal means the operator is documenting an
        # internal API, so private addresses are expected. A public seed naming a
        # private one is a page we do not control redirecting us inward.
        self.allow_private = is_private_url(seed_url) if seed_url else True
        self.blocked_private: list[str] = []
        self.seen: set[str] = set()
        self.out: list[SpecCandidate] = []
        self.unreachable: set[str] = set()
        self._bodies: dict[str, str] = {}

    def body(self, url: str, robots_exempt: bool = False) -> str | None:
        if url in self._bodies:
            return self._bodies[url]
        if not self.allow_private and is_private_url(url):
            self.blocked_private.append(url)
            self._bodies[url] = None  # type: ignore[assignment]
            return None
        try:
            resp = self.session.get(url, robots_exempt=robots_exempt)
        except FetchBlockedError:
            self.unreachable.add(url)
            return None
        text = resp.text if resp.status == 200 else None
        if text is None:
            self.unreachable.add(url)
        self._bodies[url] = text  # type: ignore[assignment]
        return text

    def try_spec(self, url: str, origin: str) -> bool:
        if url in self.seen or len(self.out) >= MAX_CANDIDATES:
            return False
        self.seen.add(url)
        # A registry entry names one public API descriptor on a vendor's API host,
        # whose robots.txt targets web crawlers rather than spec downloads.
        text = self.body(url, robots_exempt=origin in ("known-spec", "catalog"))
        if not text:
            return False
        spec = _parse_spec(text)
        if not spec or _count_operations(spec) == 0:
            return False
        self.out.append(_candidate_from_spec(url, spec, origin))
        return True


def _is_catch_all(probe: _Probe, seed_url: str) -> bool:
    """True when the host answers 200 for paths that cannot exist.

    SPA hosts (Slack, OpenRouter, Docusaurus sites) serve their shell for every
    unknown path, so brute-forcing spec names there is 15 requests of noise.
    """
    parsed = urlparse(seed_url)
    bait = f"{parsed.scheme}://{parsed.netloc}/ragskill-nonexistent-probe-9f3a.json"
    text = probe.body(bait)
    return bool(text and text.lstrip()[:200].lower().startswith(("<!doctype", "<html")))


def discover_specs(seed_url: str, session: FetchSession, seed_html: str = "",
                   xhr_json=None, extra_urls: list[str] | None = None,
                   deep: bool = True,
                   notes: list[str] | None = None) -> list[SpecCandidate]:
    """Locate every OpenAPI spec reachable from a documentation seed URL.

    Sources are tried cheapest-first and all of them contribute, so a site that
    publishes several specs (one per product) yields several candidates.
    """
    probe = _Probe(session, seed_url)
    notes = notes if notes is not None else []

    # 1. Explicit user/caller input (--spec, llms.txt spec links) — highest trust.
    for url in extra_urls or []:
        probe.try_spec(urljoin(seed_url, url), "explicit")

    # 2. Advertised by the page: Redoc/Scalar/Swagger-UI attributes, spec links.
    for url in spec_urls_from_html(seed_html, seed_url):
        if not probe.try_spec(url, "page") and url in probe.unreachable:
            # The page names a spec we could not retrieve. Staying silent here reads
            # as "this API has no spec", which is a different and wrong conclusion.
            notes.append(f"the page links a spec that could not be fetched: {url}")

    # 3. Docs-platform config (Mintlify docs.json / mint.json) names its spec.
    for cfg_url in config_urls(seed_url):
        text = probe.body(cfg_url)
        if not text:
            continue
        try:
            config = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(config, dict) or is_openapi_blob(config):
            continue
        from rag_skill.specfind import spec_urls_from_docs_config

        for url in spec_urls_from_docs_config(config, cfg_url):
            probe.try_spec(url, "docs-config")

    # 4. Conventional paths, at the origin and under the seed's own path.
    if not _is_catch_all(probe, seed_url):
        for url in candidate_paths(seed_url, deep=deep):
            probe.try_spec(url, "well-known-path")

    # 5. Whole spec inlined in the page (Next.js props, JSON script blocks).
    for i, spec in enumerate(embedded_specs_from_html(seed_html)):
        if _count_operations(spec) == 0:
            continue
        probe.out.append(_candidate_from_spec(f"{seed_url}#embedded-{i}", spec,
                                              "embedded", inline=spec))

    # 6a. The standard catalog location (RFC 9727), when the host publishes one.
    parsed_seed = urlparse(seed_url)
    for path in API_CATALOG_PATHS:
        text = probe.body(f"{parsed_seed.scheme}://{parsed_seed.netloc}{path}")
        if not text:
            continue
        for url in catalog_spec_urls(text, f"{parsed_seed.scheme}://{parsed_seed.netloc}{path}"):
            probe.try_spec(url, "api-catalog")

    # 6b. A published catalog of specs (HubSpot lists ~150 this way).
    catalog = known_catalog_for(seed_url)
    if catalog:
        text = probe.body(catalog, robots_exempt=True)
        for url in catalog_spec_urls(text or "", catalog):
            probe.try_spec(url, "catalog")

    # 7. Recorded location for APIs that publish the spec away from the docs site.
    if not probe.out:
        for url in known_specs_for(seed_url):
            probe.try_spec(url, "known-spec")

    # 8. Last resort: read the page's own JS bundles for a spec path.
    if not probe.out and seed_html:
        for src in _SCRIPT_SRC_RE.findall(seed_html)[:MAX_JS_BUNDLES]:
            js_url = urljoin(seed_url, src)
            js = probe.body(js_url)
            if not js:
                continue
            for url in spec_urls_from_js(js, js_url):
                probe.try_spec(url, "js-bundle")
            if probe.out:
                break

    for url in dict.fromkeys(probe.blocked_private):
        notes.append(f"refused to follow a spec URL pointing at a private address: {url}")

    # 9. Specs seen flying past as XHR while the browser rendered the page.
    for i, blob in enumerate(xhr_json or []):
        if is_openapi_blob(blob):
            probe.out.append(_candidate_from_spec(f"{seed_url}#xhr-{i}", blob,
                                                  "xhr", inline=blob))
    return probe.out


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
    # A vendor that ships one spec per product (Pinecone, PayPal, Twilio, HubSpot)
    # needs all of them to describe its API; a vendor that serves one spec in several
    # formats or versions needs only the newest. The spec's own title separates the
    # two cases: same title => the same thing twice, distinct titles => distinct APIs.
    groups: dict[str, list[SpecCandidate]] = {}
    for c in candidates:
        groups.setdefault(_group_key(c), []).append(c)
    if len(groups) > 1:
        return [_newest(seed_url, g) for g in groups.values()]
    return [_newest(seed_url, candidates)]


def _group_key(candidate: SpecCandidate) -> str:
    """What API this spec describes: its title, or its filename when untitled."""
    title = candidate.title.strip().lower()
    if title:
        # "Payments API v2" and "Payments API v3" are the same API, two versions.
        return re.sub(r"\s*v?\d+(\.\d+)*\s*$", "", title).strip() or title
    stem = urlparse(candidate.url).path.rsplit("/", 1)[-1]
    return re.sub(r"[-_.]?v?\d+(\.\d+)*|\.(json|ya?ml)$", "", stem, flags=re.I) or candidate.url


def _newest(seed_url: str, candidates: list[SpecCandidate]) -> SpecCandidate:
    if len(candidates) == 1:
        return candidates[0]
    seed_v = _SEED_V_RE.search(urlparse(seed_url).path)
    if seed_v:
        wanted = f"v{seed_v.group(1)}"
        hit = [c for c in candidates if c.version_token == wanted]
        if hit:
            return hit[0]
    tokened = [c for c in candidates if c.version_token]
    if tokened:
        return max(tokened, key=lambda c: int(c.version_token[1:]))
    return max(candidates, key=lambda c: (_numeric_version(c.info_version), c.operations))
