from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.crawl import CrawlAdapter
from rag_skill.net import FetchSession


def _source(site_url, **options):
    return Source(id="s2", location=site_url, adapter="crawl", options=options)


def test_probe_sitemap(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        r = CrawlAdapter(s).probe(_source(site_url))
    assert r.score == 0.7 and r.metadata["via"] == "sitemap" and r.metadata["pages"] == 3


def test_ingest_from_sitemap_with_dedup(site_url, tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        docs = CrawlAdapter(s).ingest(
            _source(site_url, skip_slugs=["listaccounts"], platform="mintlify"), ws)
    urls = {d.source_url for d in docs}
    assert f"{site_url}/docs/guide-one" in urls and f"{site_url}/docs/guide-two" in urls
    assert not any("/reference/" in u for u in urls)
    assert all(d.raw_type == "html-page" for d in docs)


def test_ingest_scope_prefix(site_url, tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        docs = CrawlAdapter(s).ingest(
            _source(f"{site_url}/docs/guide-one", scope_prefix="/docs/"), ws)
    assert {d.source_url for d in docs} == {f"{site_url}/docs/guide-one",
                                            f"{site_url}/docs/guide-two"}


def test_ingest_bfs_without_sitemap(tmp_path, serve_dir):
    site = tmp_path / "nositemap"
    site.mkdir()
    (site / "index.html").write_text(
        '<html><body><p>' + 'Root page with enough text to matter. ' * 10 +
        '</p><a href="/page-b">B</a><a href="https://other.host/x">ext</a></body></html>')
    (site / "page-b").write_text(
        "<html><body><p>" + "Page B body text repeated for length. " * 10 + "</p></body></html>")
    url = serve_dir(site)
    ws = Workspace(root=tmp_path / ".r")
    with FetchSession(delay_ms=0) as s:
        docs = CrawlAdapter(s).ingest(_source(f"{url}/index.html"), ws)
    assert {d.source_url for d in docs} == {f"{url}/index.html", f"{url}/page-b"}


def test_bfs_root_links_and_trailing_slash_dedup(tmp_path, serve_dir):
    site = tmp_path / "rootlink"
    (site / "sub").mkdir(parents=True)
    (site / "index.html").write_text(
        "<html><body><p>" + "Root page long text here. " * 15 +
        '</p><a href="/sub/">sub</a></body></html>')
    (site / "sub" / "index.html").write_text(
        "<html><body><p>" + "Sub page long text here. " * 15 +
        '</p><a href="/sub/">self</a><a href="/">root</a></body></html>')
    url = serve_dir(site)
    ws = Workspace(root=tmp_path / ".r")
    with FetchSession(delay_ms=0) as s:
        docs = CrawlAdapter(s).ingest(_source(f"{url}/"), ws)
    urls = [d.source_url for d in docs]
    assert len(urls) == len(set(urls))      # dedup por URL normalizada
    assert f"{url}/sub" in urls             # link com barra final segue normalizado
    assert f"{url}/" in urls                # raiz presente e nao duplicada
