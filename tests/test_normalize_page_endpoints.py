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
