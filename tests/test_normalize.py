import json

from rag_skill.adapters.base import RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.normalize import normalize


def _ingest(mini_spec_path, ws):
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    return OpenAPIAdapter().ingest(src, ws), src


def test_normalize_openapi(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    raw, src = _ingest(mini_spec_path, ws)
    ds = normalize(raw, [src], name="mini-docs", ws=ws)

    assert ds.name == "mini-docs"
    assert ds.facts["counts"] == {"endpoint": 4, "guide": 0, "concept": 0}
    assert ds.facts["authSchemes"][0]["type"] == "http"
    assert len(ds.documents) == 4
    ids = {d.id for d in ds.documents}
    assert "POST-accounts" in ids and "DELETE-cards-card-id" in ids

    f = ws.documents_dir / "POST-accounts.md"
    text = f.read_text()
    assert "contentHash: sha256:" in text
    assert "## Source" in text

    manifest = json.loads((ws.root / "docset.json").read_text())
    assert len(manifest["documents"]) == 4


def test_normalize_injects_source_section_in_guides(tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    raw = [RawDoc(raw_type="md-file", source_id="s1",
                  source_url="https://x.com/guide", content="# My Guide\n\nBody.\n",
                  metadata={"title": "My Guide"})]
    src = Source(id="s1", location="local", adapter="localfiles")
    ds = normalize(raw, [src], name="g", ws=ws)
    text = (ws.documents_dir / f"{ds.documents[0].id}.md").read_text()
    assert "## Source" in text and "https://x.com/guide" in text
    assert ds.documents[0].kind == "guide"


def test_normalize_deduplicates_ids(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    raw, src = _ingest(mini_spec_path, ws)
    dupes = raw + [r for r in raw if r.raw_type == "openapi-operation"][:1]
    ds = normalize(dupes, [src], name="d", ws=ws)
    ids = [d.id for d in ds.documents]
    assert len(ids) == len(set(ids)) == 5
