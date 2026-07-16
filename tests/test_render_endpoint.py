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
