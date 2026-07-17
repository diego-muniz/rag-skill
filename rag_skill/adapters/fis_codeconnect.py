from __future__ import annotations

import base64
import json
import re
from urllib.parse import unquote, urlparse

import httpx

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter, _count_operations, _parse_spec

RECIPE_VERSION = "fis-anon-v2"
_APIGROUP_RE = re.compile(r"/app/apigroup/([^/:]+)")


def anon_token(now_ms: int) -> str:
    payload = {"id": f"anon-{now_ms}", "accessLevel": "Guest",
               "apiString": "CC-MARKETPLACE-UI", "isAnonymous": True, "iat": now_ms}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def parse_tag(url: str) -> str | None:
    m = _APIGROUP_RE.search(urlparse(url).path)
    return unquote(m.group(1)) if m else None


def catalog_body(tag: str) -> dict:
    """Templated POST body for /fisccp/apisbytag/multiplegroups, derived from the tag.

    The real FIS portal keys the lookup on tagName (`<TAG>-group`) and name (`<TAG>`);
    the remaining product fields are descriptive and validated only structurally.
    """
    product = tag.split("-")[0].title() if "-" in tag else tag
    return {"selectedCatalogProductsModel": {"products": [{
        "productName": "Core Banking", "productType": "API",
        "tagName": f"{tag}-group", "status": "Public", "underlyingProduct": product.upper(),
        "shortDescription": "", "longDescription": "", "metaData": "", "segment": "Core Banking",
        "client": "", "eventTypeProducts": [], "name": tag, "isContractedProduct": False,
        "hasGuide": False, "guidePath": "", "solutionId": "", "hasOnlyWebhookProduct": False,
    }]}}


def _catalog_entries(catalog: dict) -> list[dict]:
    """Flatten the real multiplegroups response into {name, version, guid, context} rows,
    including each API's older availableVersions (same version-less context, different guid)."""
    rows: list[dict] = []
    for product in catalog.get("productApiModelList", []):
        for api in product.get("apiList", {}).get("list", []):
            context = api.get("context", "")
            rows.append({"name": api["name"], "version": api["version"],
                         "guid": api["id"], "context": context})
            for alt in api.get("availableVersions", []):
                rows.append({"name": api["name"], "version": alt["version"],
                             "guid": alt["id"], "context": context})
    return rows


class FisCodeConnectAdapter:
    name = "fis-codeconnect"
    robots_policy = "exempt-api-recipe"

    def __init__(self, base_url: str = "https://codeconnect.fisglobal.com") -> None:
        self.base_url = base_url.rstrip("/")

    def probe(self, source: Source) -> ProbeResult:
        parsed = urlparse(source.location)
        if "codeconnect.fisglobal.com" in parsed.netloc and "/app/apigroup/" in parsed.path:
            return ProbeResult(adapter=self.name, score=0.9)
        return ProbeResult(adapter=self.name, score=0.0)

    def _headers(self, now_ms: int) -> dict[str, str]:
        return {"x-anonymous-authorization": f"Bearer {anon_token(now_ms)}",
                "referer": f"{self.base_url}/app/apicatalog",
                "content-type": "application/json"}

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        now_ms = int(source.options.get("now_ms", 1))
        tag = parse_tag(source.location)
        if not tag:
            raise ValueError(f"cannot parse API group tag from {source.location}")
        client = httpx.Client(timeout=60.0, headers=self._headers(now_ms))
        try:
            resp = client.post(f"{self.base_url}/fisccp/apisbytag/multiplegroups",
                               params={"tagName": "apiGroupName"},
                               json=source.options.get("catalog_body") or catalog_body(tag))
            if resp.status_code == 401:
                raise ValueError("FIS Code Connect recipe outdated — the anonymous-token "
                                 "mechanism may have changed (401). See adapter docs.")
            try:
                entries = _catalog_entries(resp.json())
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError("FIS Code Connect recipe outdated — unexpected catalog shape. "
                                 "See adapter docs.") from exc
            if not entries:
                raise ValueError(f"FIS Code Connect: no APIs found for tag {tag!r} "
                                 "(recipe may be outdated or the tag is wrong).")

            openapi = OpenAPIAdapter()
            docs: list[RawDoc] = []
            for entry in entries:
                guid, version, context = entry["guid"], entry["version"], entry["context"]
                slug = context.rstrip("/").rsplit("/", 1)[-1] or "api"
                sw = client.get(f"{self.base_url}/fisccp/api/swagger/{guid}",
                                params={"apicontext": context})
                if sw.status_code != 200:
                    ws.report.fetch_failures.append({"url": str(sw.url), "status": sw.status_code,
                                                     "stage": self.name})
                    continue
                spec = _parse_spec(sw.text)
                if not spec or _count_operations(spec) == 0:
                    ws.report.notes.append(f"no operations in swagger {guid}")
                    continue
                swagger_path = ws.raw_dir / f"{source.id}-{slug}-{version}.json"
                swagger_path.write_text(sw.text, encoding="utf-8")
                sub = Source(id=f"{source.id}-{slug}-{version}", location=str(swagger_path),
                             adapter="openapi")
                page = f"{self.base_url}/app/apigroup/{tag}:API%20Catalog/{guid}"
                for d in openapi.ingest(sub, ws):
                    if d.raw_type == "openapi-operation":
                        op_id = d.content["operation"].get("operationId", "")
                        d.source_url = f"{page}#operation/{op_id}" if op_id else page
                    docs.append(d)
            if not docs:
                raise ValueError("FIS Code Connect: catalog listed APIs but none had "
                                 f"ingestable swaggers for tag {tag!r} (recipe may be outdated).")
            source.options["recipe_version"] = RECIPE_VERSION
            ws.report.robots_exempt.append(source.location)
            return docs
        finally:
            client.close()
