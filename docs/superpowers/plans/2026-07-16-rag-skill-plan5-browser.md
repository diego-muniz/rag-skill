# rag-skill — Plano 5: Browser adapter (Playwright) + diagnóstico de SPA

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** sites renderizados por JavaScript (SPAs — ex.: FIS Code Connect, que hoje falha com "no documents ingested") passam a funcionar: a ferramenta detecta a casca vazia, renderiza com Playwright, e extrai o conteúdo do DOM + specs/catálogos expostos em XHR. Quando o Playwright não está instalado, a mensagem de erro explica claramente que o site é uma SPA e o que fazer.

**Architecture:** spec §4.1 nível 5. Um `Renderer` (Playwright) atrás de interface, produzindo `RenderedPage{html, xhr_json, final_url}`. A heurística de casca vazia (`is_probably_spa`) decide quando renderizar. O renderer se enfia em dois pontos: (1) `fetch_page_markdown` (usado por llmstxt/crawl — renderiza por página quando o fetch simples vem vazio) e (2) `detect` (renderiza a semente para fingerprint + descoberta de spec via DOM/XHR). Playwright é extra opcional `[browser]`; sem ele, nada quebra — só o diagnóstico melhora. Testes de fiação usam um `FakeRenderer`; um único smoke real do Playwright é `skipif` quando o Chromium não está instalado.

**Tech Stack:** extra `browser = ["playwright>=1.45"]`. Sem novas deps core.

## Global Constraints

(iguais aos Planos 1–3, mais:)
- Extra `[browser]`; `browser_available()` retorna False sem playwright (sem crash).
- `Renderer` protocol: `render(url: str) -> RenderedPage`. `RenderedPage(url, html, xhr_json: list[dict], final_url)`.
- Heurística SPA: página é "casca vazia" se `len(html_to_text(html)) < 200` (mesmo limiar do probe de crawl).
- `fetch_page_markdown` ganha param opcional `renderer=None` (assinatura atual: `(session, url, platform)` → `(session, url, platform, renderer=None)`); comportamento sem renderer é idêntico ao Plano 3.
- Renderização é cara: só acontece quando o fetch simples resulta vazio/casca — nunca proativamente em páginas que já têm conteúdo.
- XHR capturados: só `application/json` que parseiam; usados para achar specs OpenAPI (têm `openapi`/`swagger` + `paths`) ou catálogos (heurística leve, sem ingestão nesta versão — só specs).
- Nenhum teste de CI depende de Chromium/Playwright instalado (skipif nos smokes reais).
- `--browser auto|on|off` no build/detect: `auto` (default) = usa se disponível e necessário; `on` = exige (exit 4 se indisponível); `off` = nunca renderiza.

---

### Task 1: extra [browser] + Renderer + FakeRenderer

**Files:**
- Modify: `pyproject.toml`
- Create: `rag_skill/browser.py`
- Modify: `tests/conftest.py` (FakeRenderer + fixture)
- Test: `tests/test_browser.py`

**Interfaces:**
- Produces:
  - `pyproject`: seção `[project.optional-dependencies]` com `browser = ["playwright>=1.45"]`.
  - `RenderedPage(BaseModel)`: `url: str`, `html: str`, `xhr_json: list[dict] = []`, `final_url: str = ""`
  - `Renderer(Protocol)`: `render(url: str) -> RenderedPage`
  - `browser_available() -> bool` — True se `playwright.sync_api` importável.
  - `is_probably_spa(html: str) -> bool` — `len(html_to_text(html)) < 200`.
  - `PlaywrightRenderer(timeout_ms: int = 30000, wait_until: str = "networkidle")` — `render()` lança chromium headless, captura respostas `application/json` (parse tolerante), `page.goto`, retorna `RenderedPage`. Import de playwright dentro do método (não no topo).
  - `FakeRenderer(pages: dict[str, RenderedPage])` em conftest — `render(url)` devolve `pages[url]` ou um `RenderedPage` vazio; conta chamadas em `.calls`.

- [ ] **Step 1: pyproject** — adicionar (ou estender) `[project.optional-dependencies]`:

```toml
[project.optional-dependencies]
browser = ["playwright>=1.45"]
```

Run `uv sync` (extra NÃO instalado).

- [ ] **Step 2: Teste falhando** — `tests/test_browser.py`:

```python
from rag_skill.browser import RenderedPage, browser_available, is_probably_spa


def test_browser_available_is_bool():
    assert browser_available() in (True, False)


def test_is_probably_spa():
    shell = "<html><body><div id='root'></div><script src='app.js'></script></body></html>"
    assert is_probably_spa(shell)
    full = "<html><body><article><p>" + "Real documentation content here. " * 30 + \
           "</p></article></body></html>"
    assert not is_probably_spa(full)


def test_rendered_page_model():
    rp = RenderedPage(url="https://x", html="<p>hi</p>", xhr_json=[{"a": 1}])
    assert rp.xhr_json[0]["a"] == 1
    assert rp.final_url == ""


def test_fake_renderer(fake_renderer):
    r = fake_renderer({"https://x/a": RenderedPage(url="https://x/a", html="<h1>A</h1>")})
    page = r.render("https://x/a")
    assert page.html == "<h1>A</h1>"
    assert r.render("https://unknown").html == ""
    assert r.calls == ["https://x/a", "https://unknown"]
```

Run → FAIL.

- [ ] **Step 3: Implementar `rag_skill/browser.py`**

```python
from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, Field

from rag_skill.convert import html_to_text

_SPA_TEXT_THRESHOLD = 200


class RenderedPage(BaseModel):
    url: str
    html: str
    xhr_json: list[dict] = Field(default_factory=list)
    final_url: str = ""


class Renderer(Protocol):
    def render(self, url: str) -> RenderedPage: ...


def browser_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401

        return True
    except Exception:
        return False


def is_probably_spa(html: str) -> bool:
    return len(html_to_text(html)) < _SPA_TEXT_THRESHOLD


class PlaywrightRenderer:
    def __init__(self, timeout_ms: int = 30000, wait_until: str = "networkidle") -> None:
        self.timeout_ms = timeout_ms
        self.wait_until = wait_until

    def render(self, url: str) -> RenderedPage:
        from playwright.sync_api import sync_playwright

        captured: list[dict] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()

            def _on_response(resp) -> None:
                ctype = resp.headers.get("content-type", "")
                if "application/json" in ctype:
                    try:
                        captured.append(resp.json())
                    except Exception:
                        pass

            page.on("response", _on_response)
            try:
                page.goto(url, wait_until=self.wait_until, timeout=self.timeout_ms)
                html = page.content()
                final_url = page.url
            finally:
                browser.close()
        return RenderedPage(url=url, html=html, xhr_json=captured, final_url=final_url)
```

`tests/conftest.py` (append):

```python
@pytest.fixture
def fake_renderer():
    from rag_skill.browser import RenderedPage

    class _Fake:
        def __init__(self, pages):
            self.pages = pages
            self.calls = []

        def render(self, url):
            self.calls.append(url)
            return self.pages.get(url, RenderedPage(url=url, html=""))

    def _make(pages):
        return _Fake(pages)

    return _make
```

- [ ] **Step 4: Rodar** — `uv run pytest tests/test_browser.py -v` → PASS (4); suíte verde.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock rag_skill/browser.py tests/conftest.py tests/test_browser.py
git commit -m "feat: browser Renderer interface, Playwright impl, SPA heuristic"
```

---

### Task 2: renderer em fetch_page_markdown

**Files:**
- Modify: `rag_skill/adapters/platform.py`
- Test: `tests/test_platform_renderer.py`

**Interfaces:**
- Produces: `fetch_page_markdown(session, url, platform, renderer=None) -> (md, title, status)`. Nova lógica: após computar `md` do HTML simples (fluxo atual, incl. variante `.md` Mintlify), se `renderer is not None` e (`not md` OU `is_probably_spa(html)`), renderiza `url`, converte o DOM renderizado; se o markdown renderizado for **maior** que o atual, usa-o (e o HTML renderizado para o título). O caminho Mintlify `.md` válido curto-circuita antes (não renderiza — já tem markdown bom). Sem renderer: comportamento idêntico ao Plano 3.

- [ ] **Step 1: Teste falhando** — `tests/test_platform_renderer.py`:

```python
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
```

Run → FAIL.

- [ ] **Step 2: Implementar** — em `rag_skill/adapters/platform.py`, substituir `fetch_page_markdown`:

```python
def fetch_page_markdown(session: FetchSession, url: str, platform: str | None,
                        renderer=None) -> tuple[str, str, int]:
    page = session.get(url)
    html = page.text if page.status == 200 else ""
    if platform == "mintlify":
        variant = session.get(url.rstrip("/") + ".md")
        if variant.status == 200 and md_variant_valid(variant.text, html):
            md = variant.text.strip()
            return md, extract_title(md) or extract_title(html), page.status
    md = html_to_markdown(html, url=url)
    if renderer is not None and (not md or is_probably_spa(html)):
        rendered = renderer.render(url)
        rendered_md = html_to_markdown(rendered.html, url=url)
        if len(rendered_md) > len(md):
            md = rendered_md
            html = rendered.html
    return md, extract_title(html) or extract_title(md), page.status
```

(adicionar `from rag_skill.browser import is_probably_spa` aos imports.)

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_platform_renderer.py tests/test_platform.py -v` → PASS; suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/platform.py tests/test_platform_renderer.py
git commit -m "feat: fetch_page_markdown renders SPA shells via optional renderer"
```

---

### Task 3: renderer nos adapters de conteúdo + detect com render da semente

**Files:**
- Modify: `rag_skill/adapters/llmstxt.py`, `rag_skill/adapters/crawl.py`, `rag_skill/detect.py`, `rag_skill/adapters/openapi_discovery.py`
- Test: `tests/test_detect_browser.py`

**Interfaces:**
- Produces:
  - `LlmsTxtAdapter(session, renderer=None)`, `CrawlAdapter(session, renderer=None)` — passam `renderer` a cada `fetch_page_markdown`. Construtores atuais (`__init__(self, session)`) ganham `renderer=None`.
  - `discover_specs(seed_url, session, seed_html="", xhr_json=None)` — além dos links do HTML, varre `xhr_json` (lista de dicts): cada dict que pareça OpenAPI (`"openapi"` ou `"swagger"` em chaves E `"paths"` dict) vira um `SpecCandidate` com `url=f"{seed_url}#xhr-{i}"`, token/versão do próprio spec; o spec é escrito em `session`? Não — para simplicidade, `discover_specs` só relata candidatos de XHR via metadados; a ingestão de spec via XHR fica fora desta versão (nota). **Escopo v1:** `xhr_json` param aceito e specs detectados entram como candidatos apenas se também acessíveis por URL; senão gera nota. Manter simples: `discover_specs` ganha `xhr_json=None` e, para cada spec-like XHR, adiciona nota "spec found in XHR (not yet ingestable)". (A descoberta real de spec por XHR é melhoria futura.)
  - `detect(seed_url, session, api_version=None, renderer=None)` — se `renderer` e a semente é casca vazia (`is_probably_spa(seed_html)` após o fetch), renderiza: usa `rendered.html` como `seed_html` para `fingerprint` e `discover_specs`, passa `rendered.xhr_json`, e re-sonda llmstxt/crawl (que agora enxergam o DOM renderizado quando ingerirem, via renderer). Nota no plano registra que a renderização ocorreu.

- [ ] **Step 1: Teste falhando** — `tests/test_detect_browser.py`:

```python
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
```

Run → FAIL.

- [ ] **Step 2: Implementar**

`rag_skill/adapters/llmstxt.py` — construtor + repasse:

```python
    def __init__(self, session: FetchSession, renderer=None) -> None:
        self.session = session
        self.renderer = renderer
```

e nas chamadas `fetch_page_markdown(self.session, entry.url, platform)` → `fetch_page_markdown(self.session, entry.url, platform, renderer=self.renderer)`.

`rag_skill/adapters/crawl.py` — idem (construtor `renderer=None`, repasse nas chamadas de `fetch_page_markdown`).

`rag_skill/adapters/openapi_discovery.py` — `discover_specs` ganha `xhr_json=None`; após o loop de URLs, se `xhr_json`:

```python
    for i, blob in enumerate(xhr_json or []):
        if isinstance(blob, dict) and ("openapi" in blob or "swagger" in blob) \
                and isinstance(blob.get("paths"), dict) and blob["paths"]:
            # spec exposto via XHR — registrado, ingestão por XHR é melhoria futura
            out.append(SpecCandidate(url=f"{seed_url}#xhr-{i}",
                                     version_token=None,
                                     info_version=str(blob.get("info", {}).get("version", "")),
                                     operations=len(blob["paths"]),
                                     title=str(blob.get("info", {}).get("title", "XHR spec"))))
```

(essa é uma marcação; o build ainda não ingere `#xhr-` — ver nota no detect.)

`rag_skill/detect.py` — assinatura e render da semente:

```python
def detect(seed_url: str, session: FetchSession, api_version: str | None = None,
           renderer=None) -> DetectPlan:
    ...
    # após o bloco de fetch da semente que popula seed_html/seed_headers e o short-circuit de host morto:
    xhr_json: list[dict] = []
    from rag_skill.browser import is_probably_spa

    if renderer is not None and seed_html and is_probably_spa(seed_html):
        rendered = renderer.render(seed_url)
        if rendered.html:
            seed_html = rendered.html
            xhr_json = rendered.xhr_json
            plan.notes.append("seed was a JS shell — rendered with browser before probing")

    plan.platform, plan.platform_score = fingerprint(seed_headers, seed_html)
    plan.specs = discover_specs(seed_url, session, seed_html, xhr_json=xhr_json)
    ...
```

(o resto do detect inalterado; note que `xhr-` candidatos entram em `plan.specs` mas `select_specs` pode escolhê-los — para evitar escolher um spec não-ingerível, filtrar: em `detect`, após `discover_specs`, separar candidatos `#xhr-` e, se algum for selecionado, adicionar nota "spec exposed via XHR is not yet ingestable; use --adapter or a direct spec URL" e removê-lo de `chosen_specs`.) Implementar esse filtro:

```python
    ingestable = [c for c in plan.specs if "#xhr-" not in c.url]
    xhr_specs = [c for c in plan.specs if "#xhr-" in c.url]
    if xhr_specs:
        plan.notes.append(f"{len(xhr_specs)} spec(s) exposed via XHR are not yet ingestable "
                          "(direct spec URL or --adapter needed)")
    try:
        plan.chosen_specs = select_specs(seed_url, ingestable, api_version)
    except ValueError as exc:
        plan.notes.append(str(exc))
```

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_detect_browser.py tests/test_detect.py tests/test_crawl_adapter.py tests/test_llmstxt_adapter.py tests/test_openapi_discovery.py -v` → PASS; suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/llmstxt.py rag_skill/adapters/crawl.py rag_skill/adapters/openapi_discovery.py rag_skill/detect.py tests/test_detect_browser.py
git commit -m "feat: render SPA seed in detect + per-page rendering in content adapters"
```

---

### Task 4: fiação no build + `--browser` + diagnóstico de SPA + smoke real

**Files:**
- Modify: `rag_skill/cli.py`
- Test: `tests/test_build_browser_e2e.py`

**Interfaces:**
- Produces:
  - `build` ganha `--browser auto|on|off` (default `auto`). Constrói um renderer:
    - `off` ⇒ `renderer=None`.
    - `on` ⇒ `browser_available()` falso? exit 4 com hint `uv pip install 'rag-skill[browser]' && playwright install chromium`; senão `PlaywrightRenderer()`.
    - `auto` ⇒ `PlaywrightRenderer()` se `browser_available()` senão `None` (silencioso).
  - Renderer passado a `run_detect(...)`, `LlmsTxtAdapter`, `CrawlAdapter`.
  - **Diagnóstico de SPA:** quando `raw_docs` fica vazio após ingestão de conteúdo E havia um `content_adapter` no plano (páginas baixadas mas vazias), a mensagem de "no documents ingested" vira: `"no documents ingested — the N pages fetched appear to be a JavaScript-rendered SPA (empty HTML shells). Retry with --browser on (needs: uv pip install 'rag-skill[browser]' && playwright install chromium)."` (só quando `--browser` não era `on` e renderer não foi usado). Registrar contagem de páginas do plano.
  - Smoke real (skipif): um teste `@pytest.mark.skipif(not browser_available())` que roda `PlaywrightRenderer().render()` contra uma página servida localmente com um `<script>` que injeta conteúdo, provando que o DOM renderizado tem o texto injetado. Roda só onde Chromium está instalado.

- [ ] **Step 1: Teste falhando** — `tests/test_build_browser_e2e.py`:

```python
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
    assert "rag-skill[browser]" in result.output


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

    monkeypatch.setattr(climod, "_make_renderer", lambda mode: FakeRenderer())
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
```

Run → FAIL.

- [ ] **Step 2: Implementar em `rag_skill/cli.py`**

Adicionar helper de módulo (fora do comando, para o monkeypatch do teste):

```python
def _make_renderer(mode: str):
    """Build a Renderer per --browser mode, or None. Returns (renderer, error_msg)."""
    from rag_skill.browser import PlaywrightRenderer, browser_available

    if mode == "off":
        return None, None
    if not browser_available():
        if mode == "on":
            return None, ("browser rendering requested but Playwright is not installed. "
                          "Install with: uv pip install 'rag-skill[browser]' && playwright install chromium")
        return None, None  # auto: silently skip
    return PlaywrightRenderer(), None
```

No `build`, flag e construção:

```python
    browser: str = typer.Option("auto", "--browser", help="SPA rendering: auto|on|off"),
```

Logo após validar o nome:

```python
    renderer, browser_err = _make_renderer(browser)
    if browser_err is not None:
        typer.secho(f"error: {browser_err}", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
```

Passar `renderer` a `run_detect(loc, session, api_version, renderer=renderer)` e aos adapters de conteúdo:

```python
        content_adapters = {"llmstxt": LlmsTxtAdapter(session, renderer=renderer),
                            "crawl": CrawlAdapter(session, renderer=renderer)}
```

Guardar a contagem de páginas do plano para o diagnóstico (quando vier de detect): ao criar a content source, lembrar `plan.content_pages`. Diagnóstico no ponto de `raw_docs` vazio — substituir a checagem atual:

```python
    if not raw_docs:
        pages = getattr(build, "_last_content_pages", 0)  # ou variável local acumulada
        if renderer is None and browser != "on" and pages:
            typer.secho(
                f"structural failure: no documents ingested — the {pages} pages fetched appear "
                "to be a JavaScript-rendered SPA (empty HTML shells). Retry with --browser on "
                "(needs: uv pip install 'rag-skill[browser]' && playwright install chromium).",
                err=True, fg="red")
        else:
            typer.secho("structural failure: no documents ingested", err=True, fg="red")
        raise typer.Exit(EXIT_STRUCTURAL)
```

(implementar `pages` como variável local: acumular `content_pages` do(s) plano(s) de detect numa variável no escopo do build, ex.: `detected_pages += plan.content_pages`.)

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_build_browser_e2e.py -v` → PASS (skip do real se sem Chromium); `uv run pytest -q` → suíte TODA verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/cli.py tests/test_build_browser_e2e.py
git commit -m "feat: --browser flag, SPA diagnostic message, wired renderer into build"
```

---

## Self-Review (executado na escrita do plano)

1. **Cobertura da spec (escopo Plano 5 — fatia browser):** §4.1 nível 5 (casca vazia → render Playwright → re-sonda fingerprint/discover no DOM + escuta XHR) ✔; extra `[browser]` ✔; render por página nos adapters de conteúdo ✔; `--browser auto|on|off` §8 ✔; diagnóstico de SPA ✔. Fora desta fatia (registrado, seguem no roadmap): ingestão de spec via XHR (só detectado/anotado agora), `update`/`install` (não selecionados pelo usuário nesta rodada), adapter nomeado `fis-codeconnect` (usuário preferiu o browser genérico — o Horizon renderiza pelo browser, embora o adapter dedicado fosse mais fiel; a skill `more-us-horizon-docs` existente cobre esse caso hoje).
2. **Placeholders:** nenhum; o `pages`/`_last_content_pages` do diagnóstico é descrito como variável local acumulada (não atributo de função) — implementar como `detected_pages` no escopo do build.
3. **Consistência de tipos:** `Renderer.render(url) -> RenderedPage` usado por platform/llmstxt/crawl/detect; `fetch_page_markdown(..., renderer=None)` assinatura estendida (default preserva Plano 3); construtores `LlmsTxtAdapter(session, renderer=None)`/`CrawlAdapter(session, renderer=None)` retrocompatíveis; `discover_specs(..., xhr_json=None)` retrocompatível; `detect(..., renderer=None)` retrocompatível; `_make_renderer` é função de módulo (monkeypatchável) retornando `(renderer|None, error|None)`.
