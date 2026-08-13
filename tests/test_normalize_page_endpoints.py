from pathlib import Path

from rag_skill.adapters.base import RawDoc, Source, Workspace
from rag_skill.normalize import normalize


def _ws(tmp_path: Path) -> Workspace:
    return Workspace(root=tmp_path / "wsroot")


def _page(md: str, url: str, title: str, metadata: dict | None = None) -> RawDoc:
    from rag_skill.apiref import page_metadata

    meta = {"title": title, **page_metadata(md, url, title)}
    meta.update(metadata or {})
    return RawDoc(raw_type="md-file", source_id="s1", source_url=url, content=md, metadata=meta)


def test_reference_page_without_a_spec_becomes_an_endpoint(tmp_path):
    ws = _ws(tmp_path)
    raw = _page("## POST /v3/payments\n\nCreates a payment.\n",
                "https://x.dev/reference/create-payment", "Create a payment")
    src = Source(id="s1", location="https://x.dev", adapter="llmstxt")

    ds = normalize([raw], [src], name="x", ws=ws)

    doc = ds.documents[0]
    assert doc.kind == "endpoint"
    assert (doc.method, doc.path) == ("POST", "/v3/payments")
    assert doc.filename == "POST-v3-payments.md"
    assert ds.facts["counts"]["endpoint"] == 1

    body = (ws.documents_dir / doc.filename).read_text()
    assert "method: POST" in body
    assert 'path: "/v3/payments"' in body
    assert "# POST /v3/payments" in body
    assert "Creates a payment." in body


def test_prose_page_stays_a_guide(tmp_path):
    ws = _ws(tmp_path)
    raw = _page("Authentication uses a bearer token you obtain in the dashboard.\n",
                "https://x.dev/docs/auth", "Authentication")
    src = Source(id="s1", location="https://x.dev", adapter="llmstxt")

    ds = normalize([raw], [src], name="x", ws=ws)

    assert ds.documents[0].kind == "guide"
    assert ds.documents[0].method is None
    assert ds.facts["counts"]["endpoint"] == 0


def test_server_from_curl_is_recorded(tmp_path):
    ws = _ws(tmp_path)
    raw = _page("```\ncurl https://api.x.dev/v1/charges -d amount=1\n```\n",
                "https://x.dev/api/charges/create", "Create a charge")
    src = Source(id="s1", location="https://x.dev", adapter="llmstxt")

    ds = normalize([raw], [src], name="x", ws=ws)

    doc = ds.documents[0]
    assert (doc.method, doc.path) == ("POST", "/v1/charges")
    assert 'server: "https://api.x.dev"' in (ws.documents_dir / doc.filename).read_text()


def test_two_pages_documenting_the_same_route_get_distinct_filenames(tmp_path):
    ws = _ws(tmp_path)
    raws = [
        _page("## GET /v1/things\n\nList things.\n", "https://x.dev/reference/list", "List"),
        _page("## GET /v1/things\n\nAlso list things.\n", "https://x.dev/reference/all", "All"),
    ]
    src = Source(id="s1", location="https://x.dev", adapter="llmstxt")

    ds = normalize(raws, [src], name="x", ws=ws)

    names = [d.filename for d in ds.documents]
    assert len(set(names)) == 2
    for name in names:
        assert (ws.documents_dir / name).exists()


def test_multiline_summary_does_not_break_front_matter(tmp_path):
    """OpenAI's spec has multi-line operation summaries; a raw newline in YAML
    swallows every key written after it, sourceUrl included."""
    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.normalize import normalize

    ws = Workspace(root=tmp_path / "ws")
    raw = RawDoc(raw_type="openapi-operation", source_id="s1",
                 source_url="https://x.dev/spec.json#operation/createChatCompletion",
                 content={"method": "POST", "path": "/chat/completions", "servers": [],
                          "security_schemes": {},
                          "operation": {"operationId": "createChatCompletion",
                                        "summary": "**New project?**\nTry Responses.\n",
                                        "responses": {}}})
    src = Source(id="s1", location="https://x.dev/spec.json", adapter="openapi")

    ds = normalize([raw], [src], name="x", ws=ws)

    body = (ws.documents_dir / ds.documents[0].filename).read_text()
    header = body.split("---")[1]
    assert "sourceUrl:" in header
    assert "\nTry Responses." not in header


def test_root_relative_links_point_at_the_documentation_site(tmp_path):
    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.normalize import normalize

    ws = Workspace(root=tmp_path / "ws")
    raw = _page("See [the guide](/docs/guides/auth) and [x](https://other.dev/a).\n",
                "https://platform.x.dev/docs/api-reference", "Intro")
    src = Source(id="s1", location="https://platform.x.dev/docs/api-reference",
                 adapter="llmstxt")

    ds = normalize([raw], [src], name="x", ws=ws)

    body = (ws.documents_dir / ds.documents[0].filename).read_text()
    assert "](https://platform.x.dev/docs/guides/auth)" in body
    assert "](https://other.dev/a)" in body


def test_links_inside_a_title_are_absolutized(tmp_path):
    """Titles come from spec summaries and are copied into INDEX.md."""
    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.normalize import normalize

    ws = Workspace(root=tmp_path / "ws")
    raw = RawDoc(raw_type="openapi-operation", source_id="s1",
                 source_url="https://x.dev/spec.json#operation/create",
                 content={"method": "POST", "path": "/chat", "servers": [],
                          "security_schemes": {},
                          "operation": {"operationId": "create",
                                        "summary": "Try [Responses](/docs/api-reference/responses).",
                                        "responses": {}}})
    src = Source(id="s1", location="https://platform.x.dev/docs/api-reference",
                 adapter="llmstxt")

    ds = normalize([raw], [src], name="x", ws=ws)

    assert "](https://platform.x.dev/docs/api-reference/responses)" in ds.documents[0].title


def test_parent_relative_links_resolve_against_the_seed_section(tmp_path):
    """OpenAI's spec writes `](../admin-api-keys)` relative to its own docs section."""
    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.normalize import normalize

    ws = Workspace(root=tmp_path / "ws")
    raw = _page("Requires an [admin API key](../admin-api-keys).\n",
                "https://platform.x.dev/docs/api-reference/fine-tuning", "Fine-tuning")
    src = Source(id="s1", location="https://platform.x.dev/docs/api-reference",
                 adapter="llmstxt")

    ds = normalize([raw], [src], name="x", ws=ws)

    body = (ws.documents_dir / ds.documents[0].filename).read_text()
    assert "](https://platform.x.dev/docs/admin-api-keys)" in body
