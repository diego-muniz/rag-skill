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


def test_probe_binary_file_scores_zero(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_bytes(b"\xff\xfe\x00\x01")
    assert OpenAPIAdapter().probe(_src(bad)).score == 0.0


def test_yaml_spec_and_missing_operation_id(tmp_path):
    spec = tmp_path / "spec.yaml"
    spec.write_text(
        "openapi: 3.0.3\n"
        "info: {title: Y, version: '1.0'}\n"
        "paths:\n"
        "  /ping:\n"
        "    get:\n"
        "      summary: Ping\n"
        "      responses: {'200': {description: OK}}\n"
    )
    adapter = OpenAPIAdapter()
    assert adapter.probe(_src(spec)).score == 1.0
    from rag_skill.adapters.base import Workspace
    ws = Workspace(root=tmp_path / ".ragskill")
    ops = [d for d in adapter.ingest(_src(spec), ws) if d.raw_type == "openapi-operation"]
    assert len(ops) == 1
    assert ops[0].source_url.endswith("#GET /ping")


def test_rawdoc_content_is_pydantic_serializable(mini_spec_path, tmp_path):
    from rag_skill.adapters.base import Workspace
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(_src(mini_spec_path), ws)
    for d in docs:
        d.model_dump_json()  # must not raise for any doc, including $ref-heavy ones


def test_ingest_recursive_schema_does_not_crash(tmp_path):
    import json as _json

    spec = {
        "openapi": "3.0.3",
        "info": {"title": "R", "version": "1.0"},
        "components": {"schemas": {"Node": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "children": {"type": "array",
                             "items": {"$ref": "#/components/schemas/Node"}},
            },
        }}},
        "paths": {"/nodes": {"get": {
            "operationId": "listNodes", "summary": "List nodes",
            "responses": {"200": {"description": "OK", "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Node"}}}}},
        }}},
    }
    p = tmp_path / "rec.json"
    p.write_text(_json.dumps(spec))
    from rag_skill.adapters.base import Workspace
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(_src(p), ws)
    assert len(docs) == 2  # facts + 1 op
    for d in docs:
        d.model_dump_json()  # must serialize without circular-reference errors


def test_dangling_ref_does_not_lose_the_spec(tmp_path):
    """A spec with an unresolvable $ref still yields its operations."""
    import json

    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.openapi import OpenAPIAdapter

    spec = {
        "openapi": "3.0.0",
        "info": {"title": "X", "version": "1"},
        "paths": {"/things": {"get": {
            "operationId": "listThings",
            "responses": {"200": {"content": {"application/json": {
                "schema": {"$ref": "../not-published.yaml#/Thing"}}}}},
        }}},
    }
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))
    ws = Workspace(root=tmp_path / "ws")

    docs = OpenAPIAdapter().ingest(Source(id="s1", location=str(path), adapter="openapi"), ws)

    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    assert len(ops) == 1
    assert ops[0].content["operation"]["operationId"] == "listThings"
    assert any("point outside the document" in n for n in ws.report.notes)


def test_local_refs_still_inline_when_another_ref_is_dangling(tmp_path):
    import json

    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.openapi import OpenAPIAdapter

    spec = {
        "openapi": "3.0.0",
        "info": {"title": "X", "version": "1"},
        "components": {"schemas": {"Thing": {"type": "object", "title": "Thing"}}},
        "paths": {"/things": {"post": {
            "operationId": "createThing",
            "requestBody": {"content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Thing"}}}},
            "responses": {"200": {"content": {"application/json": {
                "schema": {"$ref": "https://absent.example/x.yaml#/Y"}}}}},
        }}},
    }
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))
    ws = Workspace(root=tmp_path / "ws")

    docs = OpenAPIAdapter().ingest(Source(id="s1", location=str(path), adapter="openapi"), ws)

    op = [d for d in docs if d.raw_type == "openapi-operation"][0].content["operation"]
    body = op["requestBody"]["content"]["application/json"]["schema"]
    assert body["title"] == "Thing"  # the resolvable ref was inlined


def test_heavily_shared_schemas_resolve_in_reasonable_time(tmp_path):
    """Fallback resolution must expand each pointer once, not once per occurrence.

    Without memoization this doubles at every level and never finishes — the shape
    Square's specification has.
    """
    import json
    import time

    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.openapi import OpenAPIAdapter

    schemas = {"L0": {"type": "string"}}
    for level in range(1, 22):
        prev = f"#/components/schemas/L{level - 1}"
        schemas[f"L{level}"] = {"type": "object", "properties": {
            "a": {"$ref": prev}, "b": {"$ref": prev}}}
    spec = {
        "openapi": "3.0.0", "info": {"title": "X", "version": "1"},
        "components": {"schemas": schemas},
        "paths": {"/things": {"post": {
            "operationId": "createThing",
            "requestBody": {"content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/L21"}}}},
            "responses": {"200": {"content": {"application/json": {
                "schema": {"$ref": "https://absent.example/x.json#/nope"}}}}},
        }}},
    }
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))
    ws = Workspace(root=tmp_path / "ws")

    started = time.monotonic()
    docs = OpenAPIAdapter().ingest(Source(id="s1", location=str(path), adapter="openapi"), ws)
    elapsed = time.monotonic() - started

    assert elapsed < 10
    op = [d for d in docs if d.raw_type == "openapi-operation"][0].content["operation"]
    schema = op["requestBody"]["content"]["application/json"]["schema"]
    assert schema["properties"]["a"]["properties"]["b"]["type"] == "object"


def test_self_referential_schema_terminates(tmp_path):
    import json

    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.openapi import OpenAPIAdapter

    spec = {
        "openapi": "3.0.0", "info": {"title": "X", "version": "1"},
        "components": {"schemas": {"Node": {"type": "object", "properties": {
            "child": {"$ref": "#/components/schemas/Node"}}}}},
        "paths": {"/nodes": {"get": {
            "operationId": "getNode",
            "responses": {"200": {"content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/Node"}}}}},
            "requestBody": {"content": {"application/json": {
                "schema": {"$ref": "https://absent.example/x.json#/nope"}}}},
        }}},
    }
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))
    ws = Workspace(root=tmp_path / "ws")

    docs = OpenAPIAdapter().ingest(Source(id="s1", location=str(path), adapter="openapi"), ws)

    assert len([d for d in docs if d.raw_type == "openapi-operation"]) == 1


def test_mutually_recursive_schemas_do_not_blow_up(tmp_path):
    """Stripe's schemas reference each other in large recursive clusters.

    Truncating only on re-entry is not enough — the clusters must be identified up
    front, or expansion never terminates.
    """
    import json
    import time

    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.openapi import OpenAPIAdapter

    # A ring of 12 schemas, each referencing the next and a shared leaf twice.
    schemas = {"Leaf": {"type": "string"}}
    ring = 12
    for i in range(ring):
        schemas[f"S{i}"] = {"type": "object", "properties": {
            "next": {"$ref": f"#/components/schemas/S{(i + 1) % ring}"},
            "a": {"$ref": "#/components/schemas/Leaf"},
            "b": {"$ref": "#/components/schemas/Leaf"},
        }}
    paths = {f"/r{i}": {"get": {
        "operationId": f"getR{i}",
        "responses": {"200": {"content": {"application/json": {
            "schema": {"$ref": f"#/components/schemas/S{i}"}}}}},
    }} for i in range(ring)}
    spec = {"openapi": "3.0.0", "info": {"title": "X", "version": "1"},
            "components": {"schemas": schemas}, "paths": paths}
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))
    ws = Workspace(root=tmp_path / "ws")

    started = time.monotonic()
    docs = OpenAPIAdapter().ingest(Source(id="s1", location=str(path), adapter="openapi"), ws)
    elapsed = time.monotonic() - started

    assert elapsed < 10
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    assert len(ops) == ring
    schema = ops[0].content["operation"]["responses"]["200"]["content"][
        "application/json"]["schema"]
    # Recursive members stay as pointers; the acyclic leaf is inlined.
    assert schema["properties"]["next"] == {"$ref": "#/components/schemas/S1"}
    assert schema["properties"]["a"] == {"type": "string"}


def test_cyclic_pointer_detection():
    from rag_skill.adapters.openapi import _cyclic_pointers

    spec = {"components": {"schemas": {
        "A": {"properties": {"b": {"$ref": "#/components/schemas/B"}}},
        "B": {"properties": {"a": {"$ref": "#/components/schemas/A"}}},
        "C": {"properties": {"a": {"$ref": "#/components/schemas/A"}}},
        "D": {"type": "string"},
    }}, "paths": {"/x": {"get": {"responses": {"200": {
        "schema": {"$ref": "#/components/schemas/C"}}}}}}}

    cyclic = _cyclic_pointers(spec)

    assert cyclic == {"#/components/schemas/A", "#/components/schemas/B"}
