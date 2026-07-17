from rag_skill.adapters.base import Source
from rag_skill.adapters.platform import fetch_page_markdown
from rag_skill.browser import RenderedPage
from rag_skill.net import FetchSession


def test_renderer_used_when_page_is_shell(tmp_path, serve_dir, fake_renderer):
    site = tmp_path / "spa"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "page").write_text("<html><body><div id='root'></div></body></html>")  # casca
    url = serve_dir(site)
    rendered_html = "<article><h1>Real Title</h1><p>" + "Rendered body content. " * 20 + "</p></article>"
    renderer = fake_renderer({f"{url}/page": RenderedPage(url=f"{url}/page", html=rendered_html)})
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title, status = fetch_page_markdown(s, f"{url}/page", None, renderer=renderer)
    assert "Rendered body content" in md
    assert title == "Real Title"
    assert renderer.calls == [f"{url}/page"]


def test_renderer_not_used_when_page_has_content(tmp_path, serve_dir, fake_renderer):
    site = tmp_path / "full"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "page").write_text(
        "<html><body><article><p>" + "Server-rendered real content. " * 30 +
        "</p></article></body></html>")
    url = serve_dir(site)
    renderer = fake_renderer({})
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title, status = fetch_page_markdown(s, f"{url}/page", None, renderer=renderer)
    assert "Server-rendered real content" in md
    assert renderer.calls == []                    # não renderizou: já tinha conteúdo
