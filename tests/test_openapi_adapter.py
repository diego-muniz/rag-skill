from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter


def _src(p: Path) -> Source:
    return Source(id="s1", location=str(p), adapter="openapi")


def test_probe_valid_spec(mini_spec_path):
    r = OpenAPIAdapter().probe(_src(mini_spec_path))
    assert r.score == 1.0
    assert r.metadata["operations"] == 4
    assert "https://api.example.com/v0" in r.metadata["servers"]


def test_probe_invalid(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_text('{"not": "openapi"}')
    assert OpenAPIAdapter().probe(_src(bad)).score == 0.0


def test_ingest_shapes(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(_src(mini_spec_path), ws)
    facts = [d for d in docs if d.raw_type == "openapi-facts"]
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    assert len(facts) == 1 and len(ops) == 4
    assert facts[0].content["security_schemes"]["bearerAuth"]["scheme"] == "bearer"
    create = next(o for o in ops if o.content["operation"]["operationId"] == "createAccount")
    assert create.content["method"] == "POST"
    # $ref resolvido: o schema do body tem as properties inline
    body_schema = create.content["operation"]["requestBody"]["content"]["application/json"]["schema"]
    assert "account_type" in body_schema["properties"]
    assert create.source_url.endswith("#operation/createAccount")
    assert (ws.raw_dir / "s1-openapi.json").exists()
