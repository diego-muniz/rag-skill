import json

import pytest
from typer.testing import CliRunner

from rag_skill.browser import browser_available
from rag_skill.cli import app

runner = CliRunner()


def test_browser_on_without_playwright_exits_4(tmp_path, serve_dir, monkeypatch):
    if browser_available():
        pytest.skip("playwright installed; this test asserts the missing-dep path")
    monkeypatch.chdir(tmp_path)
    site = tmp_path / "s"
    site.mkdir()
    (site / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(site)
    result = runner.invoke(app, ["build", f"{url}/index.html", "--name", "b-docs",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes",
                                 "--browser", "on"])
    assert result.exit_code == 4
    assert "uv sync --extra browser" in result.output


def test_spa_diagnostic_message(tmp_path, serve_dir, monkeypatch):
    monkeypatch.chdir(tmp_path)
    site = tmp_path / "spa"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "index.html").write_text("<html><body><div id='root'></div></body></html>")
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        '<url><loc>http://h/p1</loc></url></urlset>')
    (site / "p1").write_text("<html><body><div id='root'></div></body></html>")  # casca
    url = serve_dir(site)
    result = runner.invoke(app, ["build", f"{url}/index.html", "--name", "spa-docs",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes",
                                 "--browser", "off"])
    assert result.exit_code == 1
    assert "SPA" in result.output or "JavaScript-rendered" in result.output
    assert "--browser on" in result.output


def test_build_spa_with_fake_renderer_via_monkeypatch(tmp_path, serve_dir, monkeypatch):
    # injeta um PlaywrightRenderer falso no cli para provar a fiação sem Chromium
    monkeypatch.chdir(tmp_path)
    from rag_skill.browser import RenderedPage
    import rag_skill.cli as climod

    site = tmp_path / "spa2"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "index.html").write_text("<html><body><div id='root'></div></body></html>")
    (site / "sitemap.xml").write_text(
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        '<url><loc>http://h/p1</loc></url></urlset>')
    (site / "p1").write_text("<html><body><div id='root'></div></body></html>")
    url = serve_dir(site)

    class FakeRenderer:
        def render(self, u):
            return RenderedPage(url=u, html="<article><h1>Doc P1</h1><p>" +
                                "Rendered doc body. " * 20 + "</p></article>")

    monkeypatch.setattr(climod, "_make_renderer", lambda mode: (FakeRenderer(), None))
    result = runner.invoke(app, ["build", f"{url}/index.html", "--name", "spa2-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes",
                                 "--browser", "auto"])
    assert result.exit_code == 0, result.output
    lock = json.loads((tmp_path / "out" / "spa2-docs" / "ragskill.lock.json").read_text())
    assert any("guides/" in f for f in lock["files"])


@pytest.mark.skipif(not browser_available(), reason="Playwright/Chromium not installed")
def test_real_playwright_renders_injected_dom(tmp_path, serve_dir):
    from rag_skill.browser import PlaywrightRenderer

    site = tmp_path / "js"
    site.mkdir()
    (site / "index.html").write_text(
        "<html><body><div id='root'></div>"
        "<script>document.getElementById('root').innerHTML="
        "'<article><h1>Injected</h1><p>JS rendered content</p></article>';</script>"
        "</body></html>")
    url = serve_dir(site)
    page = PlaywrightRenderer(wait_until="load").render(f"{url}/index.html")
    assert "JS rendered content" in page.html
