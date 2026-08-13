from __future__ import annotations

import json
from typing import Any

from rag_skill.docset import DocumentMeta
from rag_skill.textutil import front_matter

_FORMAT_EXAMPLES = {
    "uuid": "f81d4fae-7dec-11d0-a765-00a0c91e6bf6",
    "date": "2026-01-01",
    "date-time": "2026-01-01T00:00:00Z",
    "email": "user@example.com",
}


def _dumps(value: Any, indent: int | None = None) -> str:
    """JSON for an example value pulled out of a spec.

    A YAML spec yields Python objects JSON has no notion of — an unquoted
    `default: 2024-01-01` parses as a `date`. Render those as their string form
    rather than failing the whole build over one example.
    """
    return json.dumps(value, indent=indent, ensure_ascii=False, default=str)


def example_from_schema(schema: dict | None, depth: int = 0) -> Any:
    if not isinstance(schema, dict) or depth > 8:
        return None
    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    if schema.get("enum"):
        return schema["enum"][0]
    t = schema.get("type")
    if t == "object" or "properties" in schema:
        return {k: example_from_schema(v, depth + 1)
                for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [example_from_schema(schema.get("items", {}), depth + 1)]
    if t == "integer" or t == "number":
        return 0
    if t == "boolean":
        return True
    return _FORMAT_EXAMPLES.get(schema.get("format", ""), "string")


def _constraints(schema: dict | None) -> str:
    if not isinstance(schema, dict):
        return ""
    parts = []
    for key in ("format", "pattern", "maxLength", "minLength", "minimum", "maximum", "default"):
        if key in schema:
            parts.append(f"{key}: {schema[key]}")
    if schema.get("enum"):
        parts.append("enum: " + ", ".join(map(str, schema["enum"])))
    return "; ".join(parts)


def params_table(params: list[dict]) -> str:
    header = ("| Name | Required | Type | Constraints | Description | Example |\n"
              "|------|----------|------|-------------|-------------|---------|\n")
    rows = []
    for p in params:
        schema = p.get("schema", {})
        example = p.get("example", example_from_schema(schema))
        rows.append(
            f"| `{p.get('name', '')}` | {'yes' if p.get('required') else ''} "
            f"| `{schema.get('type', '')}` | {_constraints(schema)} "
            f"| {str(p.get('description', '')).replace(chr(10), ' ')} | `{example}` |"
        )
    return header + "\n".join(rows) + "\n"


def auth_section(schemes: dict) -> str:
    if not schemes:
        return "No authentication documented.\n"
    lines = []
    for name, s in schemes.items():
        stype, scheme = s.get("type"), s.get("scheme", "")
        if stype == "http" and scheme == "bearer":
            fmt = s.get("bearerFormat", "token")
            lines.append(f"Bearer token — send `Authorization: Bearer <{fmt.upper()}>` (scheme `{name}`).")
        elif stype == "apiKey":
            lines.append(f"API key — send `{s.get('name')}` in {s.get('in')} (scheme `{name}`).")
        elif stype == "oauth2":
            lines.append(f"OAuth 2.0 (scheme `{name}`) — see flows in the source spec.")
        else:
            lines.append(f"Scheme `{name}` ({stype} {scheme}).".strip())
    return "\n".join(lines) + "\n"


def classify_servers(servers: list[dict]) -> tuple[str | None, str | None]:
    sandbox = prod = None
    for s in servers:
        blob = (s.get("url", "") + " " + s.get("description", "")).lower()
        if ("sandbox" in blob or "test" in blob) and sandbox is None:
            sandbox = s.get("url")
        elif prod is None:
            prod = s.get("url")
    return sandbox, prod


def _field_reference(schema: dict, prefix: str = "", depth: int = 0) -> list[str]:
    if not isinstance(schema, dict) or depth > 8:
        return []
    rows = []
    # `required` is a list of property names in OpenAPI 3, but draft-4-era specs put a
    # boolean here, and specs converted from Swagger 2 sometimes keep it.
    declared_required = schema.get("required")
    required = set(declared_required) if isinstance(declared_required, list) else set()
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        return []
    for name, sub in props.items():
        if not isinstance(sub, dict):
            continue
        rows.append(
            f"| `{prefix}{name}` | {'yes' if name in required else ''} "
            f"| `{sub.get('type', 'object')}` | {_constraints(sub)} "
            f"| {str(sub.get('description', '')).replace(chr(10), ' ')} |"
        )
        if sub.get("type") == "object" or "properties" in sub:
            rows.extend(_field_reference(sub, prefix=f"{prefix}{name}.", depth=depth + 1))
    return rows


def _body_sections(op: dict) -> str:
    rb = op.get("requestBody")
    if not rb:
        return ""
    out = ["## Request Body", ""]
    if rb.get("required"):
        out += ["**Required.**", ""]
    for ctype, media in rb.get("content", {}).items():
        schema = media.get("schema", {})
        out += [f"**Content-Type:** `{ctype}`", "",
                "```json", _dumps(example_from_schema(schema), indent=2), "```", ""]
        rows = _field_reference(schema)
        if rows:
            out += ["### Field reference", "",
                    "| Field | Required | Type | Constraints | Description |",
                    "|-------|----------|------|-------------|-------------|",
                    *rows, ""]
        break  # primeiro content-type é o canônico
    return "\n".join(out) + "\n"


def _responses_section(op: dict) -> str:
    out = ["## Responses", ""]
    for status, resp in op.get("responses", {}).items():
        out.append(f"### `{status}` — {resp.get('description', '')}")
        for _, media in resp.get("content", {}).items():
            out += ["", "```json",
                    _dumps(example_from_schema(media.get("schema", {})), indent=2),
                    "```"]
            break
        out.append("")
    return "\n".join(out) + "\n"


def _curl_example(meta: DocumentMeta, op: dict, full_url: str | None, schemes: dict) -> str:
    url = full_url or f"https://<base-url>{meta.path}"
    lines = [f"curl -X {meta.method} \\", f"  '{url}' \\"]
    if schemes:
        lines.append("  -H 'Authorization: Bearer <API_KEY>' \\")
    if op.get("requestBody"):
        media = next(iter(op["requestBody"].get("content", {}).values()), {})
        body = _dumps(example_from_schema(media.get("schema", {})))
        lines += ["  -H 'Content-Type: application/json' \\", f"  -d '{body}'"]
    else:
        lines[-1] = lines[-1].rstrip(" \\")
    return "## cURL Example\n\n```bash\n" + "\n".join(lines) + "\n```\n"


def render_endpoint(meta: DocumentMeta, op_content: dict) -> str:
    op = op_content["operation"]
    sandbox, prod = classify_servers(op_content.get("servers", []))
    meta.sandbox_url = f"{sandbox}{meta.path}" if sandbox else None
    meta.prod_url = f"{prod}{meta.path}" if prod else None

    fm: dict = {}
    if meta.module:
        fm["module"] = meta.module
    fm.update({"tag": meta.tag or "", "method": meta.method, "path": meta.path,
               "operationId": meta.operation_id or "", "summary": meta.title,
               "deprecated": meta.deprecated, "kind": meta.kind, "sourceUrl": meta.source_url})
    if meta.sandbox_url:
        fm["sandboxUrl"] = meta.sandbox_url
    if meta.prod_url:
        fm["prodUrl"] = meta.prod_url
    fm["contentHash"] = meta.content_hash

    parts = [front_matter(fm), f"\n# `{meta.method}` `{meta.path}`\n", f"\n> {meta.title}\n"]
    parts.append(f"\n**Tag:** `{meta.tag}` · **operationId:** `{meta.operation_id}`\n")
    if meta.deprecated:
        parts.append("\n> ⚠️ **DEPRECATED** — prefer the current equivalent.\n")
    if op.get("description"):
        parts.append(f"\n## Description\n\n{op['description']}\n")
    parts.append(f"\n## Source\n\n- **Official documentation:** [{meta.source_url}]({meta.source_url})\n")

    endpoint_lines = []
    if meta.sandbox_url:
        endpoint_lines += ["# Sandbox", f"{meta.method} {meta.sandbox_url}"]
    if meta.prod_url:
        endpoint_lines += ["# Production", f"{meta.method} {meta.prod_url}"]
    if not endpoint_lines:
        endpoint_lines = [f"{meta.method} {meta.path}"]
    parts.append("\n## Endpoint\n\n```http\n" + "\n".join(endpoint_lines) + "\n```\n")

    schemes = op_content.get("security_schemes", {})
    parts.append("\n## Authentication\n\n" + auth_section(schemes))

    params = op.get("parameters", [])
    for section, where in (("Headers", "header"), ("Path Parameters", "path"),
                           ("Query Parameters", "query")):
        group = [p for p in params if p.get("in") == where]
        if group:
            parts.append(f"\n## {section}\n\n" + params_table(group))

    body = _body_sections(op)
    if body:
        parts.append("\n" + body)
    parts.append("\n" + _responses_section(op))
    parts.append("\n" + _curl_example(meta, op, meta.sandbox_url or meta.prod_url, schemes))
    return "".join(parts)
