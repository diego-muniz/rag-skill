from pathlib import Path

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace


def test_source_defaults():
    s = Source(id="s1", location="spec.json", adapter="openapi")
    assert s.options == {}


def test_rawdoc_roundtrip():
    r = RawDoc(
        raw_type="openapi-operation",
        source_id="s1",
        source_url="https://example.com/spec.json#operation/listAccounts",
        content={"method": "GET", "path": "/accounts"},
    )
    assert r.model_dump()["raw_type"] == "openapi-operation"


def test_probe_score_bounds():
    import pytest

    with pytest.raises(Exception):
        ProbeResult(adapter="openapi", score=1.5)


def test_workspace_creates_dirs(tmp_path: Path):
    ws = Workspace(root=tmp_path / ".ragskill")
    assert ws.raw_dir.is_dir()
    assert ws.documents_dir.is_dir()
    assert ws.cache_dir.is_dir()
