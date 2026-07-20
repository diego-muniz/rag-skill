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


def test_renderer_failure_degrades_to_plain_md(tmp_path, serve_dir):
    site = tmp_path / "spa-fail"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "page").write_text("<html><body><div id='root'></div></body></html>")  # casca
    url = serve_dir(site)

    class BoomRenderer:
        def render(self, u):
            raise RuntimeError("timeout waiting for page load")

    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title, status = fetch_page_markdown(s, f"{url}/page", None, renderer=BoomRenderer())
    # não deve lançar — degrada para o md do shell (vazio, dado o casco sem conteúdo)
    assert md == ""
    assert status == 200


def test_shell_page_without_renderer_returns_empty(tmp_path, serve_dir):
    site = tmp_path / "shell"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "page").write_text('<html><body><div id="root">Loading...</div>'
                               '<script>fetch("/x")</script></body></html>')
    url = serve_dir(site)
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title, status = fetch_page_markdown(s, f"{url}/page", None)   # sem renderer
    assert md == ""              # casca vira vazio, não "Loading..."


def test_md_url_used_directly_not_reconverted(tmp_path, serve_dir):
    # página cujo llms.txt aponta já para .md: o corpo É markdown com bloco cercado;
    # não pode ser reconvertido por html_to_markdown (mutila o ```json)
    from rag_skill.adapters.platform import fetch_page_markdown
    from rag_skill.net import FetchSession
    site = tmp_path / "md"
    (site / "reference").mkdir(parents=True)
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    md_body = "# Criar\n\nRegras.\n\n# OpenAPI definition\n\n```json\n{\"paths\":{}}\n```\n"
    (site / "reference" / "criar.md").write_text(md_body)
    url = serve_dir(site)
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title, status = fetch_page_markdown(s, f"{url}/reference/criar.md", "readme")
    assert "# OpenAPI definition" in md and "```json" in md   # bloco intacto
    assert title == "Criar"
