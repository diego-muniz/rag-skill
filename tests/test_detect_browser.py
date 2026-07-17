from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.crawl import CrawlAdapter
from rag_skill.browser import RenderedPage
from rag_skill.detect import detect
from rag_skill.net import FetchSession


def test_detect_renders_spa_seed(tmp_path, serve_dir, fake_renderer):
    site = tmp_path / "spa-site"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "index.html").write_text("<html><body><div id='app'></div></body></html>")  # casca
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f'<url><loc>http://h/docs/a</loc></url></urlset>')
    url = serve_dir(site)
    # a home renderizada revela plataforma e conteúdo
    rendered = RenderedPage(url=f"{url}/index.html",
                            html='<html><head><meta name="generator" content="Docusaurus 3">'
                                 '</head><body><article><p>' + "Rendered docs. " * 30 +
                                 '</p></article></body></html>')
    renderer = fake_renderer({f"{url}/index.html": rendered})
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        plan = detect(f"{url}/index.html", s, renderer=renderer)
    assert plan.platform == "docusaurus"           # fingerprint veio do DOM renderizado
    assert plan.content_adapter == "crawl"          # sitemap achado
    assert any("rendered" in n.lower() for n in plan.notes)


def test_crawl_renders_shell_pages(tmp_path, serve_dir, fake_renderer):
    site = tmp_path / "spa-crawl"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f'<url><loc>http://h/p1</loc></url></urlset>')
    (site / "p1").write_text("<html><body><div id='root'></div></body></html>")  # casca
    url = serve_dir(site)
    renderer = fake_renderer({f"{url}/p1": RenderedPage(
        url=f"{url}/p1", html="<article><h1>Page 1</h1><p>" + "Rendered p1 body. " * 20 +
        "</p></article>")})
    ws = Workspace(root=tmp_path / ".r")
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        docs = CrawlAdapter(s, renderer=renderer).ingest(
            Source(id="s1", location=f"{url}/", adapter="crawl"), ws)
    assert len(docs) == 1
    assert "Rendered p1 body" in docs[0].content
    assert docs[0].metadata["title"] == "Page 1"


def test_detect_cli_has_browser_flag(tmp_path, serve_dir, monkeypatch):
    from typer.testing import CliRunner
    from rag_skill.cli import app
    monkeypatch.chdir(tmp_path)
    site = tmp_path / "s"
    site.mkdir()
    (site / "index.html").write_text("<html><body>hi there plain content</body></html>")
    url = serve_dir(site)
    r = CliRunner().invoke(app, ["detect", f"{url}/index.html", "--browser", "off"])
    assert r.exit_code in (0, 1)  # runs; flag accepted


def test_invalid_browser_mode_errors(tmp_path, serve_dir, monkeypatch):
    from typer.testing import CliRunner
    from rag_skill.cli import app
    monkeypatch.chdir(tmp_path)
    site = tmp_path / "s2"
    site.mkdir()
    (site / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(site)
    r = CliRunner().invoke(app, ["detect", f"{url}/index.html", "--browser", "YES"])
    assert r.exit_code == 4
