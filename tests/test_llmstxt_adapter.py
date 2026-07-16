from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.llmstxt import LlmsTxtAdapter
from rag_skill.net import FetchSession


def _source(site_url, **options):
    return Source(id="s2", location=site_url, adapter="llmstxt", options=options)


def test_probe(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        r = LlmsTxtAdapter(s).probe(_source(site_url))
    assert r.score == 0.5 and r.metadata["entries"] == 3   # fixture tem 3 entradas


def test_probe_absent(tmp_path, serve_dir):
    empty = tmp_path / "empty-site"
    empty.mkdir()
    url = serve_dir(empty)
    with FetchSession(delay_ms=0) as s:
        assert LlmsTxtAdapter(s).probe(_source(url)).score == 0.0


def test_ingest_with_dedup(site_url, tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        docs = LlmsTxtAdapter(s).ingest(
            _source(site_url, platform="mintlify", skip_slugs=["listaccounts"]), ws)
    titles = {d.metadata["title"] for d in docs}
    assert titles == {"Guide One", "Guide Two"}            # reference deduplicado
    assert all(d.raw_type == "md-file" for d in docs)
    guide = next(d for d in docs if d.metadata["title"] == "Guide One")
    assert guide.content.startswith("# Guide One")          # veio da variante .md
    assert guide.metadata["section_label"] == "Docs"
