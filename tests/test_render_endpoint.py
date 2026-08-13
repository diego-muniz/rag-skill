import json

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.docset import DocumentMeta
from rag_skill.render.openapi_md import (
    classify_servers,
    example_from_schema,
    render_endpoint,
)


def test_example_from_schema_precedence():
    assert example_from_schema({"type": "string", "example": "abc"}) == "abc"
    assert example_from_schema({"type": "integer", "default": 100}) == 100
    assert example_from_schema({"type": "string", "enum": ["A", "B"]}) == "A"
    obj = example_from_schema({"type": "object", "properties": {"n": {"type": "integer"}}})
    assert obj == {"n": 0}


def test_classify_servers():
    sandbox, prod = classify_servers([
        {"url": "https://api-sandbox.example.com/v0", "description": "Sandbox"},
        {"url": "https://api.example.com/v0", "description": "Production"},
    ])
    assert "sandbox" in sandbox and prod == "https://api.example.com/v0"


def _create_account_op(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(
        Source(id="s1", location=str(mini_spec_path), adapter="openapi"), ws)
    return next(d for d in docs
                if d.raw_type == "openapi-operation"
                and d.content["operation"].get("operationId") == "createAccount")


def test_render_endpoint_sections(mini_spec_path, tmp_path):
    raw = _create_account_op(mini_spec_path, tmp_path)
    meta = DocumentMeta(
        id="POST-accounts", kind="endpoint", title="Create an account",
        source_id="s1", source_url=raw.source_url, method="POST", path="/accounts",
        operation_id="createAccount", tag="Accounts", filename="POST-accounts.md",
    )
    text = render_endpoint(meta, raw.content)
    assert text.startswith("---\n")
    for field in ("method: POST", 'path: "/accounts"', "operationId: createAccount",
                  "kind: endpoint", "sourceUrl:", "sandboxUrl:", "prodUrl:"):
        assert field in text, field
    for section in ("# `POST` `/accounts`", "## Description", "## Source", "## Endpoint",
                    "## Authentication", "## Headers", "## Request Body",
                    "## Responses", "## cURL Example"):
        assert section in text, section
    assert "Bearer" in text                      # auth derivada do scheme
    assert "`account_type`" in text              # field reference do body
    assert "CHECKING" in text                    # enum no exemplo/constraints
    assert "curl -X POST" in text
    assert "https://api-sandbox.example.com/v0/accounts" in text


def test_render_query_params(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(
        Source(id="s1", location=str(mini_spec_path), adapter="openapi"), ws)
    raw = next(d for d in docs if d.raw_type == "openapi-operation"
               and d.content["operation"].get("operationId") == "listAccounts")
    meta = DocumentMeta(id="GET-accounts", kind="endpoint", title="List accounts",
                        source_id="s1", source_url=raw.source_url, method="GET",
                        path="/accounts", operation_id="listAccounts", tag="Accounts",
                        filename="GET-accounts.md")
    text = render_endpoint(meta, raw.content)
    assert "## Query Parameters" in text
    assert "`limit`" in text and "default: 100" in text


def test_curl_uses_prod_url_when_no_sandbox():
    from rag_skill.docset import DocumentMeta
    meta = DocumentMeta(id="GET-widgets", kind="endpoint", title="List widgets",
                        source_id="s1", source_url="https://x#GET /widgets",
                        method="GET", path="/widgets", tag="W", filename="GET-widgets.md")
    op_content = {"operation": {"summary": "List widgets", "responses": {"200": {"description": "OK"}}},
                  "servers": [{"url": "https://api.example.com/v0", "description": "Production"}],
                  "security_schemes": {}}
    text = render_endpoint(meta, op_content)
    assert "'https://api.example.com/v0/widgets'" in text
    assert "<base-url>" not in text


def test_render_mutually_recursive_schema(tmp_path):
    import json as _json

    spec = {"openapi": "3.0.3", "info": {"title": "R", "version": "1"},
            "components": {"schemas": {
                "A": {"type": "object", "properties": {
                    "b": {"$ref": "#/components/schemas/B"},
                    "self": {"$ref": "#/components/schemas/A"}}},
                "B": {"type": "object", "properties": {
                    "a": {"$ref": "#/components/schemas/A"}}}}},
            "paths": {"/x": {"post": {
                "operationId": "mk", "summary": "s",
                "requestBody": {"content": {"application/json": {
                    "schema": {"$ref": "#/components/schemas/A"}}}},
                "responses": {"200": {"description": "OK"}}}}}}
    p = tmp_path / "s.json"
    p.write_text(_json.dumps(spec))
    ws = Workspace(root=tmp_path / ".r")
    docs = OpenAPIAdapter().ingest(Source(id="s1", location=str(p), adapter="openapi"), ws)
    op = next(d for d in docs if d.raw_type == "openapi-operation")
    meta = DocumentMeta(id="POST-x", kind="endpoint", title="s", source_id="s1",
                        source_url=op.source_url, method="POST", path="/x",
                        tag="T", filename="POST-x.md")
    text = render_endpoint(meta, op.content)  # must not raise
    assert "## Request Body" in text


def test_yaml_date_example_does_not_break_rendering():
    """An unquoted date in a YAML spec parses as datetime.date, which JSON cannot encode."""
    import datetime as dt

    from rag_skill.docset import DocumentMeta
    from rag_skill.render.openapi_md import render_endpoint

    meta = DocumentMeta(id="GET-reports", kind="endpoint", title="Get report",
                        source_id="s1", source_url="https://x.dev/spec.yaml",
                        method="GET", path="/reports", filename="GET-reports.md")
    content = {
        "method": "GET", "path": "/reports", "servers": [], "security_schemes": {},
        "operation": {
            "operationId": "getReport",
            "parameters": [{"name": "since", "in": "query",
                            "schema": {"type": "string", "example": dt.date(2024, 1, 1)}}],
            "responses": {"200": {"content": {"application/json": {
                "schema": {"type": "object",
                           "properties": {"day": {"type": "string",
                                                  "example": dt.date(2024, 1, 1)}}}}}}},
        },
    }

    text = render_endpoint(meta, content)

    assert "2024-01-01" in text


def test_boolean_required_from_draft4_specs_is_tolerated():
    """Swagger-2-era specs write `required: true` on a schema, not a list of names."""
    from rag_skill.docset import DocumentMeta
    from rag_skill.render.openapi_md import render_endpoint

    meta = DocumentMeta(id="POST-tracks", kind="endpoint", title="Add track",
                        source_id="s1", source_url="https://x.dev/spec.yaml",
                        method="POST", path="/tracks", filename="POST-tracks.md")
    content = {
        "method": "POST", "path": "/tracks", "servers": [], "security_schemes": {},
        "operation": {
            "operationId": "addTrack",
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object", "required": True,
                "properties": {"uri": {"type": "string", "description": "Track URI"}}}}}},
            "responses": {},
        },
    }

    text = render_endpoint(meta, content)

    assert "`uri`" in text
