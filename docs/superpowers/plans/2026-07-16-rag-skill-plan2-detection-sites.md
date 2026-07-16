# rag-skill — Plano 2: Detecção + Sites (llms.txt, Mintlify, crawl)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `rag-skill build https://docs.exemplo.com/v2/reference/introduction --name x-docs --no-llm` funciona com a **URL da página de docs** (não só o spec): cascata de detecção acha OpenAPI + llms.txt/plataforma/sitemap, baixa guias, deduplica contra endpoints e emite a skill completa. Novo comando `rag-skill detect <url>`.

**Architecture:** Implementa a cascata da spec §4.1 (sondas 1–3 sempre; conteúdo = primeiro hit llmstxt→platform→crawl; browser fica p/ Plano 5) sobre uma camada de rede única (`FetchSession`: cache, robots, backoff). Adapters novos produzem RawDocs `md-file`/`html-page` que o normalize do Plano 1 já entende. Seleção de versão de API pelo algoritmo da spec §4.2.

**Tech Stack:** adiciona `trafilatura>=1.9` e `markitdown>=0.1.2` (sem extras) ao core. Testes 100% offline com servidor HTTP local (`ThreadingHTTPServer`) servindo `tests/fixtures/site/`.

## Global Constraints

(iguais ao Plano 1, mais:)
- User-Agent: `rag-skill/<versão>`; robots.txt honrado por adapters de crawling (`respect_robots=True` default); `--ignore-robots` desliga com aviso.
- Rede: timeout 30 s; até 3 tentativas com backoff exponencial em 429/5xx; cache em `<workspace>/cache/` keyed por sha256(url); `--refresh` ignora cache.
- Regra anti soft-200 (spec §4.2): variante `.md` aceita sse corpo não começa com `<!doctype`/`<html` E `len(md) >= 0.7 * len(texto extraído do HTML)`.
- Dedup llms.txt vs OpenAPI (spec §4.2): entrada é duplicata sse path casa `/reference/<slug>` (com ou sem `/vN/`) E `<slug>` == operationId lowercase alfanumérico de operação ingerida.
- Seleção de versão (spec §4.2): (1) seed com `/v{N}/` prefere token `v{N}`; (2) senão maior token no filename (`openapi-v3` > `-v2` > `-v1` > sem token); desempate por `info.version`; `--api-version vN|legacy|all`.
- Cascata (spec §4.1): sondas OpenAPI/llms.txt/fingerprint sempre rodam; conteúdo = primeiro hit na ordem llmstxt → platform → crawl; no máximo UM adapter de conteúdo por host; nada achado → erro claro citando `--adapter` e que SPA/browser vem em release futura (exit 1).
- Novos módulos ficam pequenos e focados: `net.py`, `convert.py`, `detect.py`, `adapters/{llmstxt,platform,crawl}.py`.

---

### Task 1: Dependências + servidor de teste + fixture de site

**Files:**
- Modify: `pyproject.toml` (deps)
- Modify: `tests/conftest.py` (fixture `serve_dir`)
- Create: `tests/fixtures/site/` (arquivos abaixo)

**Interfaces:**
- Produces: fixture pytest `serve_dir` — `serve_dir(path: Path) -> str` retorna `http://127.0.0.1:<porta>`, servindo o diretório; usada por todas as tasks com rede. Fixture-site com: 2 specs OpenAPI (v0 e v2), `llms.txt` (URLs relativas), `sitemap.xml` (locs com host placeholder — adapters usam só o path), páginas de guia com variante `.md`, página de endpoint `/reference/listaccounts`, `robots.txt` liberal, homepage com marcador Mintlify.

- [ ] **Step 1: Adicionar deps**

Em `pyproject.toml`, `dependencies` ganha:

```toml
    "trafilatura>=1.9",
    "markitdown>=0.1.2",
```

Run: `uv sync` — resolve sem conflito.

- [ ] **Step 2: Fixture `serve_dir` em `tests/conftest.py`** (append)

```python
import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # silence test output
        pass


@pytest.fixture
def serve_dir():
    servers = []

    def _serve(directory) -> str:
        handler = functools.partial(_QuietHandler, directory=str(directory))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    yield _serve
    for s in servers:
        s.shutdown()


@pytest.fixture
def site_url(serve_dir) -> str:
    return serve_dir(FIXTURES / "site")
```

- [ ] **Step 3: Criar `tests/fixtures/site/`**

`robots.txt`:

```
User-agent: *
Allow: /
```

`index.html` (homepage; marcador Mintlify nos assets):

```html
<!doctype html><html><head><title>Mini Docs</title>
<link rel="stylesheet" href="/mintlify-assets/_next/static/site.css"></head>
<body><main><h1>Mini Docs</h1><p>Welcome to the Mini API documentation portal, where guides and reference live.</p></main></body></html>
```

`openapi.json` — spec v0 legado (1 operação):

```json
{ "openapi": "3.0.3", "info": { "title": "Mini API", "version": "0.9.0" },
  "servers": [ { "url": "https://api.example.com/v0" } ],
  "paths": { "/accounts": { "get": { "operationId": "listAccounts", "summary": "List accounts",
    "tags": ["Accounts"], "responses": { "200": { "description": "OK" } } } } } }
```

`openapi-v2.json` — spec v2 atual (2 operações):

```json
{ "openapi": "3.0.3", "info": { "title": "Mini API", "version": "2.1.0" },
  "servers": [ { "url": "https://api.example.com/v2" } ],
  "paths": {
    "/accounts": {
      "get": { "operationId": "listAccounts", "summary": "List accounts",
        "tags": ["Accounts"], "responses": { "200": { "description": "OK" } } },
      "post": { "operationId": "createAccount", "summary": "Create account",
        "tags": ["Accounts"], "responses": { "201": { "description": "Created" } } } } } }
```

`llms.txt` (URLs relativas — o parser resolve contra a raiz):

```
# Mini Docs

## Docs

- [Guide One](/docs/guide-one): First guide about accounts
- [Guide Two](/docs/guide-two): Second guide about cards

## Reference

- [List accounts](/reference/listaccounts): Endpoint reference page
```

`sitemap.xml` (host placeholder — só o path é usado):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>http://site.local/docs/guide-one</loc></url>
  <url><loc>http://site.local/docs/guide-two</loc></url>
  <url><loc>http://site.local/reference/listaccounts</loc></url>
</urlset>
```

`docs/guide-one` (HTML, sem extensão — como URLs reais):

```html
<!doctype html><html><head><title>Guide One</title></head><body><article>
<h1>Guide One</h1><p>This guide explains how accounts work in the Mini API. It covers account creation, lifecycle and best practices for integrating with the accounts endpoints. Accounts are the core resource of the platform and everything else hangs off them.</p>
<p>Use the reference section for exact schemas.</p></article></body></html>
```

`docs/guide-one.md` (variante Mintlify válida):

```markdown
# Guide One

This guide explains how accounts work in the Mini API. It covers account creation, lifecycle and best practices for integrating with the accounts endpoints. Accounts are the core resource of the platform and everything else hangs off them.

Use the reference section for exact schemas.
```

`docs/guide-two` (HTML análogo, tema cards):

```html
<!doctype html><html><head><title>Guide Two</title></head><body><article>
<h1>Guide Two</h1><p>This guide explains how cards work in the Mini API. Card issuance follows the account setup and requires an active account. This page walks through issuing, activating and freezing cards with practical advice.</p>
<p>See also guide one for accounts.</p></article></body></html>
```

`docs/guide-two.md`:

```markdown
# Guide Two

This guide explains how cards work in the Mini API. Card issuance follows the account setup and requires an active account. This page walks through issuing, activating and freezing cards with practical advice.

See also guide one for accounts.
```

`reference/listaccounts` (página de endpoint que deve ser DEDUPLICADA no build):

```html
<!doctype html><html><head><title>List accounts</title></head><body><article>
<h1>List accounts</h1><p>GET /accounts returns the account collection. This reference page duplicates the OpenAPI operation listAccounts and must be skipped when the spec is ingested.</p></article></body></html>
```

`reference/listaccounts.md`:

```markdown
# List accounts

GET /accounts returns the account collection. This reference page duplicates the OpenAPI operation listAccounts and must be skipped when the spec is ingested.
```

- [ ] **Step 4: Smoke da fixture**

`tests/test_site_fixture.py`:

```python
import httpx


def test_site_serves(site_url):
    assert httpx.get(f"{site_url}/llms.txt").status_code == 200
    assert httpx.get(f"{site_url}/openapi-v2.json").json()["info"]["version"] == "2.1.0"
    assert "Guide One" in httpx.get(f"{site_url}/docs/guide-one.md").text
```

Run: `uv run pytest tests/test_site_fixture.py -v` → PASS (1). Depois `uv run pytest -q` → suíte toda verde.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock tests/conftest.py tests/fixtures/site tests/test_site_fixture.py
git commit -m "test: local HTTP fixture site + trafilatura/markitdown deps"
```

---

### Task 2: FetchSession (`rag_skill/net.py`)

**Files:**
- Create: `rag_skill/net.py`
- Test: `tests/test_net.py`

**Interfaces:**
- Produces:
  - `FetchResult(BaseModel)`: `url: str`, `status: int`, `headers: dict[str, str]` (chaves lowercase), `text: str`, `from_cache: bool = False`
  - `FetchBlockedError(Exception)` — robots proibiu
  - `FetchSession(cache_dir: Path | None = None, *, user_agent: str = "rag-skill/0.1", timeout: float = 30.0, delay_ms: int = 200, retry_base: float = 0.5, respect_robots: bool = True, refresh: bool = False)`
    - `.get(url) -> FetchResult` — checa robots (por host, robots.txt buscado 1x e cacheado em memória; 404/erro ⇒ tudo permitido), cache em disco (`sha256(url).json`; hit e `not refresh` ⇒ retorna cached), retries com backoff `retry_base * 2^i` em 429/500/502/503/504 (3 tentativas), grava cache se status 200, espera `delay_ms` entre requests ao mesmo host.
    - `.close()`; uso como context manager (`__enter__`/`__exit__`).

- [ ] **Step 1: Teste falhando** — `tests/test_net.py`:

```python
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from rag_skill.net import FetchBlockedError, FetchSession


def test_get_and_cache(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "cache", delay_ms=0) as s:
        r1 = s.get(f"{site_url}/llms.txt")
        assert r1.status == 200 and "Guide One" in r1.text and not r1.from_cache
        r2 = s.get(f"{site_url}/llms.txt")
        assert r2.from_cache and r2.text == r1.text


def test_refresh_bypasses_cache(site_url, tmp_path):
    cache = tmp_path / "cache"
    with FetchSession(cache_dir=cache, delay_ms=0) as s:
        s.get(f"{site_url}/robots.txt")
    with FetchSession(cache_dir=cache, delay_ms=0, refresh=True) as s:
        assert not s.get(f"{site_url}/robots.txt").from_cache


def test_robots_blocks(tmp_path, serve_dir):
    site = tmp_path / "blocked-site"
    (site / "private").mkdir(parents=True)
    (site / "robots.txt").write_text("User-agent: *\nDisallow: /private/\n")
    (site / "private" / "x.txt").write_text("secret")
    (site / "ok.txt").write_text("fine")
    url = serve_dir(site)
    with FetchSession(delay_ms=0) as s:
        assert s.get(f"{url}/ok.txt").text == "fine"
        with pytest.raises(FetchBlockedError):
            s.get(f"{url}/private/x.txt")
    with FetchSession(delay_ms=0, respect_robots=False) as s:
        assert s.get(f"{url}/private/x.txt").text == "secret"


def test_retry_on_503(tmp_path):
    hits = {"n": 0}

    class Flaky(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits["n"] += 1
            if self.path == "/robots.txt":
                self.send_response(404); self.end_headers(); return
            if hits["n"] <= 2:  # robots + primeira tentativa? conte só /data
                pass
            if self.path == "/data" and hits.setdefault("data", 0) is not None:
                hits["data"] = hits.get("data", 0) + 1
                if hits["data"] == 1:
                    self.send_response(503); self.end_headers(); return
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Flaky)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with FetchSession(delay_ms=0, retry_base=0.01) as s:
            r = s.get(f"http://127.0.0.1:{srv.server_address[1]}/data")
        assert r.status == 200 and r.text == "ok" and hits["data"] == 2
    finally:
        srv.shutdown()
```

Run: `uv run pytest tests/test_net.py -v` → FAIL (módulo inexistente).

- [ ] **Step 2: Implementar `rag_skill/net.py`**

```python
from __future__ import annotations

import hashlib
import json
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel

_RETRY_STATUSES = {429, 500, 502, 503, 504}


class FetchBlockedError(Exception):
    """URL disallowed by the host's robots.txt."""


class FetchResult(BaseModel):
    url: str
    status: int
    headers: dict[str, str]
    text: str
    from_cache: bool = False


class FetchSession:
    def __init__(self, cache_dir: Path | None = None, *, user_agent: str = "rag-skill/0.1",
                 timeout: float = 30.0, delay_ms: int = 200, retry_base: float = 0.5,
                 respect_robots: bool = True, refresh: bool = False) -> None:
        self.cache_dir = cache_dir
        self.user_agent = user_agent
        self.delay_ms = delay_ms
        self.retry_base = retry_base
        self.respect_robots = respect_robots
        self.refresh = refresh
        self._client = httpx.Client(timeout=timeout, follow_redirects=True,
                                    headers={"User-Agent": user_agent})
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last_hit: dict[str, float] = {}
        if cache_dir:
            cache_dir.mkdir(parents=True, exist_ok=True)

    def __enter__(self) -> "FetchSession":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _robots_for(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
        if origin not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                resp = self._client.get(f"{origin}/robots.txt")
                if resp.status_code == 200:
                    rp.parse(resp.text.splitlines())
                    self._robots[origin] = rp
                else:
                    self._robots[origin] = None  # sem robots => tudo permitido
            except httpx.HTTPError:
                self._robots[origin] = None
        return self._robots[origin]

    def _cache_path(self, url: str) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / (hashlib.sha256(url.encode()).hexdigest() + ".json")

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        elapsed = time.monotonic() - self._last_hit.get(host, 0.0)
        wait = self.delay_ms / 1000.0 - elapsed
        if wait > 0:
            time.sleep(wait)
        self._last_hit[host] = time.monotonic()

    def get(self, url: str) -> FetchResult:
        if self.respect_robots:
            rp = self._robots_for(url)
            if rp is not None and not rp.can_fetch(self.user_agent, url):
                raise FetchBlockedError(f"robots.txt disallows {url} (use --ignore-robots for internal docs)")

        cpath = self._cache_path(url)
        if cpath and cpath.exists() and not self.refresh:
            data = json.loads(cpath.read_text(encoding="utf-8"))
            return FetchResult(**data, from_cache=True)

        resp: httpx.Response | None = None
        for attempt in range(3):
            self._throttle(url)
            resp = self._client.get(url)
            if resp.status_code not in _RETRY_STATUSES:
                break
            time.sleep(self.retry_base * (2 ** attempt))
        assert resp is not None
        result = FetchResult(url=str(resp.url), status=resp.status_code,
                             headers={k.lower(): v for k, v in resp.headers.items()},
                             text=resp.text)
        if cpath and resp.status_code == 200:
            cpath.write_text(result.model_dump_json(exclude={"from_cache"}), encoding="utf-8")
        return result
```

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_net.py -v` → PASS (4); `uv run pytest -q` verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/net.py tests/test_net.py
git commit -m "feat: FetchSession (cache, robots, throttle, backoff)"
```

---

### Task 3: Conversão HTML→Markdown (`rag_skill/convert.py`)

**Files:**
- Create: `rag_skill/convert.py`
- Test: `tests/test_convert.py`

**Interfaces:**
- Produces:
  - `html_to_markdown(html: str, url: str = "") -> str` — trafilatura (output markdown, links+tabelas); se vazio/curto (<80 chars), fallback markitdown; se markitdown falhar, markdownify direto; retorna o maior resultado não vazio.
  - `html_to_text(html: str) -> str` — extração de texto puro (trafilatura; fallback: strip tags por regex). Usada na regra anti soft-200.
  - `extract_title(content: str) -> str` — `<title>` → primeiro `<h1>` → primeiro heading markdown `# ` → "".

- [ ] **Step 1: Teste falhando** — `tests/test_convert.py`:

```python
from rag_skill.convert import extract_title, html_to_markdown, html_to_text

ARTICLE = """<!doctype html><html><head><title>My Page</title></head><body><nav>Skip</nav>
<article><h1>Accounts Guide</h1><p>Accounts are the core resource of the platform and this
paragraph is long enough for extraction to keep it around without any trouble at all.</p>
<table><tr><th>Field</th><th>Type</th></tr><tr><td>id</td><td>uuid</td></tr></table>
</article></body></html>"""


def test_html_to_markdown_extracts_main_content():
    md = html_to_markdown(ARTICLE, url="https://x.com/guide")
    assert "Accounts Guide" in md
    assert "core resource" in md


def test_html_to_markdown_tiny_input_still_returns():
    md = html_to_markdown("<p>hi</p>")
    assert "hi" in md


def test_html_to_text():
    text = html_to_text(ARTICLE)
    assert "core resource" in text and "<" not in text


def test_extract_title():
    assert extract_title(ARTICLE) == "My Page"
    assert extract_title("<h1>Only H1</h1>") == "Only H1"
    assert extract_title("# MD Title\n\nbody") == "MD Title"
    assert extract_title("plain") == ""
```

Run → FAIL (módulo inexistente).

- [ ] **Step 2: Implementar `rag_skill/convert.py`**

```python
from __future__ import annotations

import re


def _markitdown_fallback(html: str) -> str:
    try:
        import io

        from markitdown import MarkItDown, StreamInfo

        res = MarkItDown().convert_stream(
            io.BytesIO(html.encode("utf-8")),
            stream_info=StreamInfo(extension=".html", mimetype="text/html"),
        )
        return (res.text_content or "").strip()
    except Exception:
        try:
            from markdownify import markdownify

            return markdownify(html, heading_style="ATX").strip()
        except Exception:
            return ""


def html_to_markdown(html: str, url: str = "") -> str:
    md = ""
    try:
        import trafilatura

        md = (trafilatura.extract(html, url=url or None, output_format="markdown",
                                  include_links=True, include_tables=True) or "").strip()
    except Exception:
        md = ""
    if len(md) >= 80:
        return md
    fallback = _markitdown_fallback(html)
    return fallback if len(fallback) > len(md) else md or fallback


def html_to_text(html: str) -> str:
    try:
        import trafilatura

        text = (trafilatura.extract(html) or "").strip()
        if text:
            return text
    except Exception:
        pass
    return re.sub(r"<[^>]+>", " ", html).strip()


def extract_title(content: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", content, re.S | re.I)
    if m:
        return re.sub(r"\s+", " ", m.group(1)).strip()
    m = re.search(r"<h1[^>]*>(.*?)</h1>", content, re.S | re.I)
    if m:
        return re.sub(r"<[^>]+>|\s+", " ", m.group(1)).strip()
    m = re.search(r"^#\s+(.+)$", content, re.M)
    if m:
        return m.group(1).strip()
    return ""
```

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_convert.py -v` → PASS (4); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/convert.py tests/test_convert.py
git commit -m "feat: html-to-markdown conversion (trafilatura + markitdown fallback)"
```

---

### Task 4: Parsers de índice (llms.txt e sitemap)

**Files:**
- Create: `rag_skill/webindex.py`
- Test: `tests/test_webindex.py`

**Interfaces:**
- Produces:
  - `LlmsEntry(BaseModel)`: `title: str`, `url: str` (absoluta), `description: str = ""`, `section: str = ""`
  - `parse_llms_txt(text: str, base_url: str) -> list[LlmsEntry]` — linhas `- [Title](url): desc` sob headers `## Section`; URLs relativas resolvidas com `urljoin(base_url, ...)`; ignora entradas para os próprios specs (`*.json`/`*.yaml`/`*.txt`).
  - `parse_sitemap(xml: str) -> list[str]` — todos os `<loc>` (paths retornados como veem; quem consome usa só o path).
  - `endpoint_slug_from_path(path: str) -> str | None` — casa `^(?:/v\d+)?/reference/([^/]+)/?$` e devolve o slug normalizado (lowercase, só alfanumérico), senão `None`. Base da regra de dedup.

- [ ] **Step 1: Teste falhando** — `tests/test_webindex.py`:

```python
from rag_skill.webindex import endpoint_slug_from_path, parse_llms_txt, parse_sitemap

LLMS = """# Mini Docs

## Docs

- [Guide One](/docs/guide-one): First guide about accounts
- [Guide Two](https://other.host/docs/guide-two): Second guide

## OpenAPI Specs

- [Spec](/openapi-v2.json): the spec

## Reference

- [List accounts](/reference/listaccounts): Endpoint page
"""


def test_parse_llms_txt():
    entries = parse_llms_txt(LLMS, "http://h.local")
    urls = [e.url for e in entries]
    assert "http://h.local/docs/guide-one" in urls
    assert "https://other.host/docs/guide-two" in urls          # absoluta preservada
    assert not any(u.endswith(".json") for u in urls)           # spec ignorado
    one = next(e for e in entries if e.title == "Guide One")
    assert one.section == "Docs" and one.description.startswith("First")


def test_parse_sitemap():
    xml = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           "<url><loc>http://s.local/a</loc></url><url><loc>http://s.local/b</loc></url></urlset>")
    assert parse_sitemap(xml) == ["http://s.local/a", "http://s.local/b"]


def test_endpoint_slug_from_path():
    assert endpoint_slug_from_path("/reference/listaccounts") == "listaccounts"
    assert endpoint_slug_from_path("/v2/reference/Create-Account") == "createaccount"
    assert endpoint_slug_from_path("/docs/guide-one") is None
    assert endpoint_slug_from_path("/reference/a/b") is None
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/webindex.py`**

```python
from __future__ import annotations

import re
from urllib.parse import urljoin

from pydantic import BaseModel

_ENTRY_RE = re.compile(r"^-\s*\[(?P<title>.+?)\]\((?P<url>\S+?)\)(?::\s*(?P<desc>.*))?$")
_LOC_RE = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.S)
_ENDPOINT_PATH_RE = re.compile(r"^(?:/v\d+)?/reference/([^/]+)/?$")
_SPEC_SUFFIXES = (".json", ".yaml", ".yml", ".txt")


class LlmsEntry(BaseModel):
    title: str
    url: str
    description: str = ""
    section: str = ""


def parse_llms_txt(text: str, base_url: str) -> list[LlmsEntry]:
    entries: list[LlmsEntry] = []
    section = ""
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        m = _ENTRY_RE.match(line)
        if not m:
            continue
        url = urljoin(base_url.rstrip("/") + "/", m.group("url"))
        if url.lower().endswith(_SPEC_SUFFIXES):
            continue
        entries.append(LlmsEntry(title=m.group("title").strip(), url=url,
                                 description=(m.group("desc") or "").strip(), section=section))
    return entries


def parse_sitemap(xml: str) -> list[str]:
    return [loc.strip() for loc in _LOC_RE.findall(xml)]


def endpoint_slug_from_path(path: str) -> str | None:
    m = _ENDPOINT_PATH_RE.match(path)
    if not m:
        return None
    slug = re.sub(r"[^a-z0-9]", "", m.group(1).lower())
    return slug or None
```

- [ ] **Step 3: Rodar** — PASS (3); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/webindex.py tests/test_webindex.py
git commit -m "feat: llms.txt and sitemap parsers + endpoint slug rule"
```

---

### Task 5: Fingerprint de plataforma + variante `.md` validada

**Files:**
- Create: `rag_skill/adapters/platform.py`
- Test: `tests/test_platform.py`

**Interfaces:**
- Consumes: `FetchSession` (Task 2), `html_to_markdown`/`html_to_text`/`extract_title` (Task 3).
- Produces:
  - `fingerprint(headers: dict[str, str], html: str) -> tuple[str | None, float]` — `("mintlify", 0.9)` se header `x-mintlify-client-version`; `("mintlify", 0.6)` se `/mintlify-assets/` no HTML; `("docusaurus", 0.8)` se `<meta name="generator" content="Docusaurus...">`; `("gitbook", 0.7)` se generator contém `GitBook`; `("readme", 0.7)` se `readme.com`/`readmeio` no HTML; senão `(None, 0.0)`.
  - `md_variant_valid(md_text: str, html: str) -> bool` — regra anti soft-200 das Global Constraints (corpo não-HTML e ≥70% do texto extraído do HTML; se extração vazia, aceita md não vazio e não-HTML).
  - `fetch_page_markdown(session: FetchSession, url: str, platform: str | None) -> tuple[str, str]` — retorna `(markdown, title)`. Se `platform == "mintlify"`: tenta `url + ".md"`; status 200 + `md_variant_valid` ⇒ usa; senão converte o HTML da página. Title via `extract_title` (md ou html).

- [ ] **Step 1: Teste falhando** — `tests/test_platform.py`:

```python
from rag_skill.adapters.platform import fetch_page_markdown, fingerprint, md_variant_valid
from rag_skill.net import FetchSession


def test_fingerprint_mintlify_header():
    assert fingerprint({"x-mintlify-client-version": "1.0"}, "") == ("mintlify", 0.9)


def test_fingerprint_mintlify_assets():
    assert fingerprint({}, '<link href="/mintlify-assets/x.css">') == ("mintlify", 0.6)


def test_fingerprint_docusaurus_and_none():
    assert fingerprint({}, '<meta name="generator" content="Docusaurus v3.1">') == ("docusaurus", 0.8)
    assert fingerprint({}, "<html><body>plain</body></html>") == (None, 0.0)


def test_md_variant_valid_rules():
    html = "<article><p>" + "real content here " * 30 + "</p></article>"
    good_md = "real content here " * 25
    assert md_variant_valid(good_md, html)
    assert not md_variant_valid("<!doctype html><html>app shell</html>", html)
    assert not md_variant_valid("tiny", html)                      # < 70%


def test_fetch_page_markdown_uses_md_variant(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title = fetch_page_markdown(s, f"{site_url}/docs/guide-one", "mintlify")
    assert md.startswith("# Guide One")
    assert title == "Guide One"


def test_fetch_page_markdown_falls_back_to_html(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        md, title = fetch_page_markdown(s, f"{site_url}/docs/guide-one", None)  # sem plataforma
    assert "accounts" in md.lower()
    assert title == "Guide One"
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/adapters/platform.py`**

```python
from __future__ import annotations

import re

from rag_skill.convert import extract_title, html_to_markdown, html_to_text
from rag_skill.net import FetchSession

_GENERATOR_RE = re.compile(r'<meta\s+name=["\']generator["\']\s+content=["\']([^"\']+)', re.I)


def fingerprint(headers: dict[str, str], html: str) -> tuple[str | None, float]:
    if "x-mintlify-client-version" in headers:
        return "mintlify", 0.9
    if "/mintlify-assets/" in html:
        return "mintlify", 0.6
    m = _GENERATOR_RE.search(html)
    generator = m.group(1) if m else ""
    if "docusaurus" in generator.lower():
        return "docusaurus", 0.8
    if "gitbook" in generator.lower():
        return "gitbook", 0.7
    if "readme.com" in html or "readmeio" in html:
        return "readme", 0.7
    return None, 0.0


def md_variant_valid(md_text: str, html: str) -> bool:
    body = md_text.lstrip().lower()
    if not body or body.startswith(("<!doctype", "<html")):
        return False
    reference = html_to_text(html)
    if not reference:
        return True
    return len(md_text) >= 0.7 * len(reference)


def fetch_page_markdown(session: FetchSession, url: str, platform: str | None) -> tuple[str, str]:
    page = session.get(url)
    html = page.text if page.status == 200 else ""
    if platform == "mintlify":
        variant = session.get(url.rstrip("/") + ".md")
        if variant.status == 200 and md_variant_valid(variant.text, html):
            md = variant.text.strip()
            return md, extract_title(md) or extract_title(html)
    md = html_to_markdown(html, url=url)
    return md, extract_title(html) or extract_title(md)
```

- [ ] **Step 3: Rodar** — PASS (6); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/platform.py tests/test_platform.py
git commit -m "feat: platform fingerprints + validated Mintlify .md variant"
```

---

### Task 6: Descoberta de specs + seleção de versão

**Files:**
- Create: `rag_skill/adapters/openapi_discovery.py`
- Test: `tests/test_openapi_discovery.py`

**Interfaces:**
- Consumes: `FetchSession`; `_parse_spec`/`_count_operations` de `rag_skill.adapters.openapi` (importar as funções privadas é aceitável dentro do pacote).
- Produces:
  - `SpecCandidate(BaseModel)`: `url: str`, `version_token: str | None` (ex. `"v2"` de `openapi-v2.json`), `info_version: str`, `operations: int`, `title: str`
  - `discover_specs(seed_url: str, session: FetchSession, seed_html: str = "") -> list[SpecCandidate]` — tenta na origem: `/openapi.json`, `/openapi.yaml`, `/swagger.json`, `/openapi-v1.json`, `/openapi-v2.json`, `/openapi-v3.json`, `/api-docs`; mais qualquer link `*.json|*.yaml` ou `spec-url="..."` achado no `seed_html` (urljoin, dedupe). Parseáveis com ≥1 operação viram candidato.
  - `select_specs(seed_url: str, candidates: list[SpecCandidate], api_version: str | None) -> list[SpecCandidate]` — `api_version="all"` ⇒ todos; `api_version="vN"` ⇒ token match (`"legacy"`/`"v0"` ⇒ candidato sem token); `None` ⇒ algoritmo: (1) seed contém `/v{N}/` e existe candidato com esse token ⇒ ele; (2) senão maior token numérico; sem token nenhum ⇒ maior `info_version` (comparação por tupla de ints extraídos); retorna lista de 1 (ou vazia se sem candidatos; erro de seleção explícita inexistente ⇒ `ValueError`).

- [ ] **Step 1: Teste falhando** — `tests/test_openapi_discovery.py`:

```python
import pytest

from rag_skill.adapters.openapi_discovery import discover_specs, select_specs
from rag_skill.net import FetchSession


def _discover(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        return discover_specs(f"{site_url}/reference/listaccounts", s)


def test_discover_finds_both_specs(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    tokens = {c.version_token for c in cands}
    assert tokens == {None, "v2"}
    v2 = next(c for c in cands if c.version_token == "v2")
    assert v2.operations == 2 and v2.info_version == "2.1.0"


def test_select_prefers_seed_version(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    chosen = select_specs(f"{site_url}/v2/reference/intro", cands, None)
    assert [c.version_token for c in chosen] == ["v2"]


def test_select_highest_token_without_seed_hint(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    assert select_specs(f"{site_url}/reference/intro", cands, None)[0].version_token == "v2"


def test_select_explicit_and_all(site_url, tmp_path):
    cands = _discover(site_url, tmp_path)
    assert select_specs("x", cands, "legacy")[0].version_token is None
    assert len(select_specs("x", cands, "all")) == 2
    with pytest.raises(ValueError):
        select_specs("x", cands, "v9")
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/adapters/openapi_discovery.py`**

```python
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from pydantic import BaseModel

from rag_skill.adapters.openapi import _count_operations, _parse_spec
from rag_skill.net import FetchBlockedError, FetchSession

_COMMON_PATHS = ["/openapi.json", "/openapi.yaml", "/swagger.json",
                 "/openapi-v1.json", "/openapi-v2.json", "/openapi-v3.json", "/api-docs"]
_HTML_SPEC_RE = re.compile(r'(?:href|src|spec-url)=["\']([^"\']+\.(?:json|ya?ml))["\']', re.I)
_TOKEN_RE = re.compile(r"-v(\d+)\.(?:json|ya?ml)$|-v(\d+)$", re.I)
_SEED_V_RE = re.compile(r"/v(\d+)(?:/|$)")


class SpecCandidate(BaseModel):
    url: str
    version_token: str | None = None
    info_version: str = ""
    operations: int = 0
    title: str = ""


def _token_of(url: str) -> str | None:
    m = _TOKEN_RE.search(urlparse(url).path)
    if not m:
        return None
    return f"v{m.group(1) or m.group(2)}"


def discover_specs(seed_url: str, session: FetchSession, seed_html: str = "") -> list[SpecCandidate]:
    origin = "{0.scheme}://{0.netloc}".format(urlparse(seed_url))
    urls = [origin + p for p in _COMMON_PATHS]
    urls += [urljoin(seed_url, u) for u in _HTML_SPEC_RE.findall(seed_html)]
    seen: set[str] = set()
    out: list[SpecCandidate] = []
    for url in urls:
        if url in seen:
            continue
        seen.add(url)
        try:
            resp = session.get(url)
        except FetchBlockedError:
            continue
        if resp.status != 200:
            continue
        spec = _parse_spec(resp.text)
        if not spec or _count_operations(spec) == 0:
            continue
        info = spec.get("info", {})
        out.append(SpecCandidate(url=url, version_token=_token_of(url),
                                 info_version=str(info.get("version", "")),
                                 operations=_count_operations(spec),
                                 title=info.get("title", "")))
    return out


def _numeric_version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)) or (0,)


def select_specs(seed_url: str, candidates: list[SpecCandidate],
                 api_version: str | None) -> list[SpecCandidate]:
    if not candidates:
        return []
    if api_version == "all":
        return list(candidates)
    if api_version in ("legacy", "v0"):
        chosen = [c for c in candidates if c.version_token is None]
        if not chosen:
            raise ValueError("no unversioned/legacy spec found")
        return chosen[:1]
    if api_version:
        chosen = [c for c in candidates if c.version_token == api_version]
        if not chosen:
            raise ValueError(f"no spec with version {api_version}; "
                             f"found: {sorted({c.version_token or 'legacy' for c in candidates})}")
        return chosen[:1]
    seed_v = _SEED_V_RE.search(urlparse(seed_url).path)
    if seed_v:
        wanted = f"v{seed_v.group(1)}"
        hit = [c for c in candidates if c.version_token == wanted]
        if hit:
            return hit[:1]
    tokened = [c for c in candidates if c.version_token]
    if tokened:
        return [max(tokened, key=lambda c: int(c.version_token[1:]))]
    return [max(candidates, key=lambda c: _numeric_version(c.info_version))]
```

- [ ] **Step 3: Rodar** — PASS (4); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/openapi_discovery.py tests/test_openapi_discovery.py
git commit -m "feat: OpenAPI spec discovery and version selection"
```

---

### Task 7: LlmsTxtAdapter

**Files:**
- Create: `rag_skill/adapters/llmstxt.py`
- Test: `tests/test_llmstxt_adapter.py`

**Interfaces:**
- Consumes: `Source`/`RawDoc`/`ProbeResult`/`Workspace` (base), `FetchSession`, `parse_llms_txt`/`endpoint_slug_from_path` (Task 4), `fetch_page_markdown` (Task 5).
- Produces: `LlmsTxtAdapter` — `name="llmstxt"`, `robots_policy="honor"`.
  - Construtor: `LlmsTxtAdapter(session: FetchSession)`.
  - `probe(source)` — GET `<origin>/llms.txt`; 200 com ≥5 entradas ⇒ 0.9; 1–4 ⇒ 0.5; senão 0.0. `metadata={"entries": n}`.
  - `ingest(source, ws)` — para cada entrada: se `endpoint_slug_from_path(path)` ∈ `source.options["skip_slugs"]` (set/list) ⇒ pula (dedup); senão `fetch_page_markdown(session, url, source.options.get("platform"))` ⇒ `RawDoc(raw_type="md-file", content=md, source_url=url, metadata={"title": entry.title or fetched title, "section_label": entry.section})`. Páginas com fetch falho (status ≠ 200 e md vazio) são puladas.

- [ ] **Step 1: Teste falhando** — `tests/test_llmstxt_adapter.py`:

```python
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
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/adapters/llmstxt.py`**

```python
from __future__ import annotations

from urllib.parse import urlparse

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.platform import fetch_page_markdown
from rag_skill.net import FetchBlockedError, FetchSession
from rag_skill.webindex import endpoint_slug_from_path, parse_llms_txt


class LlmsTxtAdapter:
    name = "llmstxt"
    robots_policy = "honor"

    def __init__(self, session: FetchSession) -> None:
        self.session = session

    def _entries(self, source: Source):
        origin = "{0.scheme}://{0.netloc}".format(urlparse(source.location))
        try:
            resp = self.session.get(f"{origin}/llms.txt")
        except FetchBlockedError:
            return []
        if resp.status != 200:
            return []
        return parse_llms_txt(resp.text, origin)

    def probe(self, source: Source) -> ProbeResult:
        n = len(self._entries(source))
        score = 0.9 if n >= 5 else (0.5 if n else 0.0)
        return ProbeResult(adapter=self.name, score=score, metadata={"entries": n})

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        skip = {s.lower() for s in source.options.get("skip_slugs", [])}
        platform = source.options.get("platform")
        docs: list[RawDoc] = []
        for entry in self._entries(source):
            slug = endpoint_slug_from_path(urlparse(entry.url).path)
            if slug and slug in skip:
                continue
            try:
                md, title = fetch_page_markdown(self.session, entry.url, platform)
            except FetchBlockedError:
                continue
            if not md:
                continue
            docs.append(RawDoc(raw_type="md-file", source_id=source.id, source_url=entry.url,
                               content=md,
                               metadata={"title": entry.title or title,
                                         "section_label": entry.section}))
        return docs
```

- [ ] **Step 3: Rodar** — PASS (3); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/llmstxt.py tests/test_llmstxt_adapter.py
git commit -m "feat: llms.txt adapter with endpoint dedup"
```

---

### Task 8: CrawlAdapter

**Files:**
- Create: `rag_skill/adapters/crawl.py`
- Test: `tests/test_crawl_adapter.py`

**Interfaces:**
- Consumes: base models, `FetchSession`, `parse_sitemap`/`endpoint_slug_from_path`, `fetch_page_markdown`, `html_to_text`.
- Produces: `CrawlAdapter(session)` — `name="crawl"`, `robots_policy="honor"`.
  - `probe(source)` — sitemap.xml na origem com ≥1 loc ⇒ 0.7 (`metadata={"pages": n, "via": "sitemap"}`); senão seed com `len(html_to_text) >= 200` ⇒ 0.5 (`via: "links"`); senão 0.0.
  - `ingest(source, ws)` — **sitemap primeiro:** paths dos locs re-baseados na origem do seed, filtrados por `options["scope_prefix"]` (default: path do seed até o primeiro segmento — `/v2/reference/x` ⇒ `/v2/`; seed na raiz ⇒ sem filtro); **sem sitemap:** BFS de links same-origin a partir do seed (regex `href=...`), respeitando prefixo, `max_depth=4`, `max_pages` (option, default 200), pulando extensões binárias (`.png .jpg .css .js .svg .ico .pdf .zip`). Dedup por URL. Aplica `skip_slugs` como no llmstxt. Cada página ⇒ `RawDoc(raw_type="html-page", content=md convertido, metadata={"title": ...})`. A página do próprio seed é incluída.

- [ ] **Step 1: Teste falhando** — `tests/test_crawl_adapter.py`:

```python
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
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/adapters/crawl.py`**

```python
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.platform import fetch_page_markdown
from rag_skill.convert import html_to_text
from rag_skill.net import FetchBlockedError, FetchSession
from rag_skill.webindex import endpoint_slug_from_path, parse_sitemap

_HREF_RE = re.compile(r'href=["\']([^"\'#]+)["\']', re.I)
_BINARY_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".css", ".js", ".svg", ".ico", ".pdf", ".zip")


def _origin(url: str) -> str:
    return "{0.scheme}://{0.netloc}".format(urlparse(url))


def _default_prefix(seed: str) -> str:
    path = urlparse(seed).path
    segments = [s for s in path.split("/") if s]
    return f"/{segments[0]}/" if len(segments) > 1 else "/"


class CrawlAdapter:
    name = "crawl"
    robots_policy = "honor"

    def __init__(self, session: FetchSession) -> None:
        self.session = session

    def _sitemap_paths(self, source: Source) -> list[str]:
        try:
            resp = self.session.get(f"{_origin(source.location)}/sitemap.xml")
        except FetchBlockedError:
            return []
        if resp.status != 200:
            return []
        return [urlparse(loc).path for loc in parse_sitemap(resp.text)]

    def probe(self, source: Source) -> ProbeResult:
        paths = self._sitemap_paths(source)
        if paths:
            return ProbeResult(adapter=self.name, score=0.7,
                               metadata={"pages": len(paths), "via": "sitemap"})
        try:
            seed = self.session.get(source.location)
        except FetchBlockedError:
            return ProbeResult(adapter=self.name, score=0.0)
        if seed.status == 200 and len(html_to_text(seed.text)) >= 200:
            return ProbeResult(adapter=self.name, score=0.5, metadata={"via": "links"})
        return ProbeResult(adapter=self.name, score=0.0)

    def _bfs_urls(self, seed: str, prefix: str, max_depth: int, max_pages: int) -> list[str]:
        origin = _origin(seed)
        queue: list[tuple[str, int]] = [(seed, 0)]
        seen: set[str] = set()
        out: list[str] = []
        while queue and len(out) < max_pages:
            url, depth = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            try:
                resp = self.session.get(url)
            except FetchBlockedError:
                continue
            if resp.status != 200:
                continue
            out.append(url)
            if depth >= max_depth:
                continue
            for href in _HREF_RE.findall(resp.text):
                nxt = urljoin(url, href).split("#")[0].rstrip("/") or urljoin(url, href)
                parsed = urlparse(nxt)
                if (f"{parsed.scheme}://{parsed.netloc}" == origin
                        and parsed.path.startswith(prefix)
                        and not parsed.path.lower().endswith(_BINARY_SUFFIXES)
                        and nxt not in seen):
                    queue.append((nxt, depth + 1))
        return out

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        prefix = source.options.get("scope_prefix") or _default_prefix(source.location)
        skip = {s.lower() for s in source.options.get("skip_slugs", [])}
        platform = source.options.get("platform")
        origin = _origin(source.location)

        paths = self._sitemap_paths(source)
        if paths:
            urls = [origin + p for p in paths if p.startswith(prefix) or prefix == "/"]
        else:
            urls = self._bfs_urls(source.location, prefix,
                                  max_depth=int(source.options.get("max_depth", 4)),
                                  max_pages=int(source.options.get("max_pages", 200)))

        docs: list[RawDoc] = []
        for url in urls:
            slug = endpoint_slug_from_path(urlparse(url).path)
            if slug and slug in skip:
                continue
            try:
                md, title = fetch_page_markdown(self.session, url, platform)
            except FetchBlockedError:
                continue
            if not md:
                continue
            docs.append(RawDoc(raw_type="html-page", source_id=source.id, source_url=url,
                               content=md, metadata={"title": title}))
        return docs
```

- [ ] **Step 3: Rodar** — PASS (4); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/crawl.py tests/test_crawl_adapter.py
git commit -m "feat: crawl adapter (sitemap-first, scoped BFS fallback)"
```

---

### Task 9: Cascata de detecção + comando `detect`

**Files:**
- Create: `rag_skill/detect.py`
- Modify: `rag_skill/cli.py` (novo comando `detect`)
- Test: `tests/test_detect.py`

**Interfaces:**
- Consumes: tudo acima.
- Produces:
  - `DetectPlan(BaseModel)`: `seed: str`, `platform: str | None`, `platform_score: float`, `specs: list[SpecCandidate]`, `chosen_specs: list[SpecCandidate]`, `content_adapter: str | None` (`"llmstxt" | "crawl"` — plataforma entra como *option* do adapter de conteúdo, não como adapter próprio nesta release), `content_pages: int`, `notes: list[str]`
  - `detect(seed_url: str, session: FetchSession, api_version: str | None = None) -> DetectPlan` — algoritmo §4.1: busca seed (tolera falha), roda SEMPRE: `discover_specs`, probe llmstxt, `fingerprint`, probe crawl; conteúdo = llmstxt se score ≥ 0.5, senão crawl se score > 0, senão `None` + note explicando (SPA/browser em release futura; sugerir `--adapter`/arquivos locais). `chosen_specs` via `select_specs` (nota registra escolha e alternativas).
  - CLI: `rag-skill detect <url> [--api-version] [--refresh] [--ignore-robots]` — imprime plano legível; exit 0 se achou spec OU conteúdo; senão exit 1.

- [ ] **Step 1: Teste falhando** — `tests/test_detect.py`:

```python
from typer.testing import CliRunner

from rag_skill.cli import app
from rag_skill.detect import detect
from rag_skill.net import FetchSession

runner = CliRunner()


def test_detect_full_site(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        plan = detect(f"{site_url}/index.html", s)
    assert plan.platform == "mintlify"
    assert {c.version_token for c in plan.specs} == {None, "v2"}
    assert [c.version_token for c in plan.chosen_specs] == ["v2"]
    assert plan.content_adapter == "llmstxt"
    assert plan.content_pages == 3


def test_detect_nothing(tmp_path, serve_dir):
    empty = tmp_path / "void"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>hi</body></html>")
    url = serve_dir(empty)
    with FetchSession(delay_ms=0) as s:
        plan = detect(f"{url}/index.html", s)
    assert plan.chosen_specs == [] and plan.content_adapter is None
    assert any("--adapter" in n for n in plan.notes)


def test_detect_cli(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["detect", f"{site_url}/index.html"])
    assert result.exit_code == 0
    assert "v2" in result.output and "llmstxt" in result.output


def test_detect_cli_nothing(tmp_path, serve_dir, monkeypatch):
    monkeypatch.chdir(tmp_path)
    empty = tmp_path / "void2"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(empty)
    result = runner.invoke(app, ["detect", f"{url}/index.html"])
    assert result.exit_code == 1
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/detect.py`**

```python
from __future__ import annotations

from pydantic import BaseModel, Field

from rag_skill.adapters.base import Source
from rag_skill.adapters.crawl import CrawlAdapter
from rag_skill.adapters.llmstxt import LlmsTxtAdapter
from rag_skill.adapters.openapi_discovery import SpecCandidate, discover_specs, select_specs
from rag_skill.adapters.platform import fingerprint
from rag_skill.net import FetchBlockedError, FetchSession


class DetectPlan(BaseModel):
    seed: str
    platform: str | None = None
    platform_score: float = 0.0
    specs: list[SpecCandidate] = Field(default_factory=list)
    chosen_specs: list[SpecCandidate] = Field(default_factory=list)
    content_adapter: str | None = None
    content_pages: int = 0
    notes: list[str] = Field(default_factory=list)


def detect(seed_url: str, session: FetchSession, api_version: str | None = None) -> DetectPlan:
    plan = DetectPlan(seed=seed_url)
    seed_html, seed_headers = "", {}
    try:
        seed = session.get(seed_url)
        if seed.status == 200:
            seed_html, seed_headers = seed.text, seed.headers
    except FetchBlockedError as exc:
        plan.notes.append(str(exc))

    plan.platform, plan.platform_score = fingerprint(seed_headers, seed_html)

    plan.specs = discover_specs(seed_url, session, seed_html)
    try:
        plan.chosen_specs = select_specs(seed_url, plan.specs, api_version)
    except ValueError as exc:
        plan.notes.append(str(exc))
    if plan.specs:
        alts = ", ".join(f"{c.version_token or 'legacy'}({c.operations} ops)" for c in plan.specs)
        plan.notes.append(f"specs found: {alts}")

    probe_src = Source(id="probe", location=seed_url, adapter="probe")
    llms = LlmsTxtAdapter(session).probe(probe_src)
    if llms.score >= 0.5:
        plan.content_adapter = "llmstxt"
        plan.content_pages = llms.metadata.get("entries", 0)
    else:
        crawl = CrawlAdapter(session).probe(probe_src)
        if crawl.score > 0:
            plan.content_adapter = "crawl"
            plan.content_pages = crawl.metadata.get("pages", 0)

    if not plan.chosen_specs and plan.content_adapter is None:
        plan.notes.append(
            "nothing detected: the site may be a JS-rendered SPA (browser rendering lands in a "
            "later release). Try --adapter to force one, or save the pages locally and build "
            "from files.")
    return plan
```

No `rag_skill/cli.py`, adicionar comando:

```python
@app.command()
def detect(
    url: str = typer.Argument(..., help="Documentation site URL"),
    api_version: str = typer.Option(None, "--api-version", help="vN | legacy | all"),
    refresh: bool = typer.Option(False, "--refresh", help="Bypass HTTP cache"),
    ignore_robots: bool = typer.Option(False, "--ignore-robots", help="Skip robots.txt checks"),
) -> None:
    """Probe a documentation site and print the extraction plan (no build)."""
    from pathlib import Path as _Path

    from rag_skill.detect import detect as run_detect
    from rag_skill.net import FetchSession

    with FetchSession(cache_dir=_Path(".ragskill-detect-cache"), refresh=refresh,
                      respect_robots=not ignore_robots) as session:
        plan = run_detect(url, session, api_version)
    typer.echo(f"seed:     {plan.seed}")
    typer.echo(f"platform: {plan.platform or '-'} (score {plan.platform_score})")
    for c in plan.specs:
        marker = "*" if c in plan.chosen_specs else " "
        typer.echo(f"  spec {marker} {c.version_token or 'legacy':7} {c.operations:4} ops  {c.url}")
    typer.echo(f"content:  {plan.content_adapter or '-'} ({plan.content_pages} pages)")
    for note in plan.notes:
        typer.secho(f"note: {note}", fg="yellow")
    if not plan.chosen_specs and plan.content_adapter is None:
        raise typer.Exit(EXIT_STRUCTURAL)
```

(atenção: renomear o parâmetro local para não colidir com a função importada — usar `run_detect` como acima.)

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_detect.py -v` → PASS (4); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/detect.py rag_skill/cli.py tests/test_detect.py
git commit -m "feat: detection cascade + detect CLI command"
```

---

### Task 10: Integração no `build` + E2E site→skill

**Files:**
- Modify: `rag_skill/cli.py` (comando `build`)
- Test: `tests/test_build_site_e2e.py`

**Interfaces:**
- Consumes: tudo.
- Produces: `build` aceita, além de spec local/URL direta (comportamento Plano 1 preservado):
  - **URL de site**: se a fonte é http(s) e o probe direto do OpenAPIAdapter dá score 0, roda `detect` com uma `FetchSession(cache_dir=ws.cache_dir, refresh=..., respect_robots=...)`; monta fontes: 1 `Source(adapter="openapi")` por spec escolhido + 1 fonte de conteúdo (`llmstxt` ou `crawl`) com `options={"platform", "skip_slugs", "scope_prefix"?}`; `skip_slugs` = operationIds (lowercase alfanumérico) das operações já ingeridas dos specs. Imprime o plano; pede confirmação `typer.confirm` a menos de `--yes`.
  - Novas flags: `--adapter` (força `openapi|llmstxt|crawl` para TODAS as fontes URL), `--api-version`, `--refresh`, `--ignore-robots`.
  - Nada detectado ⇒ mensagem clara + exit 1. Conteúdo sem spec (só guias) e spec sem conteúdo continuam válidos.
- Ordem interna do build: ingest specs → computa `skip_slugs` → ingest conteúdo → `normalize(all_raw, all_sources, ...)` → fallback organize → emit → validate (inalterados).

- [ ] **Step 1: Teste falhando** — `tests/test_build_site_e2e.py`:

```python
import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_build_from_site_url(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", f"{site_url}/index.html", "--name", "mini-site-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    skill = tmp_path / "out" / "mini-site-docs"

    lock = json.loads((skill / "ragskill.lock.json").read_text())
    endpoint_files = [f for f in lock["files"] if "GET-accounts" in f or "POST-accounts" in f]
    assert len(endpoint_files) == 2                       # spec v2 (2 ops), não o v0

    index = (skill / "INDEX.md").read_text()
    assert "Guide One" in index and "Guide Two" in index  # guias do llms.txt
    assert "List accounts" not in index                   # página de endpoint deduplicada

    guide_files = [f for f in lock["files"] if "/guides/" in f]
    assert len(guide_files) == 2


def test_build_site_nothing_detected(tmp_path, serve_dir, monkeypatch):
    monkeypatch.chdir(tmp_path)
    empty = tmp_path / "void"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(empty)
    result = runner.invoke(app, ["build", f"{url}/index.html", "--name", "x",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes"])
    assert result.exit_code == 1


def test_build_direct_spec_url_still_works(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", f"{site_url}/openapi-v2.json", "--name", "direct",
                                 "--out", str(tmp_path / "out2"), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    lock = json.loads((tmp_path / "out2" / "direct" / "ragskill.lock.json").read_text())
    assert len([f for f in lock["files"] if "accounts" in f and f.endswith(".md")
                and "README" not in f]) >= 2
```

Run → FAIL.

- [ ] **Step 2: Reescrever o comando `build` em `rag_skill/cli.py`**

Substituir a função `build` por:

```python
@app.command()
def build(
    sources: list[str] = typer.Argument(..., help="Docs site URL, OpenAPI file/URL"),
    name: str = typer.Option(..., "--name", help="Skill name (kebab-case, <=64 chars)"),
    out: Path = typer.Option(Path("."), "--out", help="Output directory"),
    adapter: str = typer.Option(None, "--adapter", help="Force adapter: openapi|llmstxt|crawl"),
    api_version: str = typer.Option(None, "--api-version", help="vN | legacy | all"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Skip LLM organization (fallback only)"),
    refresh: bool = typer.Option(False, "--refresh", help="Bypass HTTP cache"),
    ignore_robots: bool = typer.Option(False, "--ignore-robots", help="Skip robots.txt checks"),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation"),
) -> None:
    """Build an Agent Skill from documentation sources."""
    import re as _re

    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.crawl import CrawlAdapter
    from rag_skill.adapters.llmstxt import LlmsTxtAdapter
    from rag_skill.adapters.openapi import OpenAPIAdapter
    from rag_skill.detect import detect as run_detect
    from rag_skill.emit.skill import emit_skill
    from rag_skill.emit.validate import validate_skill
    from rag_skill.net import FetchSession
    from rag_skill.normalize import normalize

    if not _NAME_RE.match(name) or len(name) > 64:
        typer.secho(f"invalid --name {name!r}: must be kebab-case [a-z0-9-], <=64 chars",
                    err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    ws = Workspace(root=Path(f".ragskill-{name}"))
    openapi = OpenAPIAdapter()
    session = FetchSession(cache_dir=ws.cache_dir, refresh=refresh,
                           respect_robots=not ignore_robots)

    spec_sources: list[Source] = []
    content_sources: list[Source] = []
    sid = 0

    def _next_id() -> str:
        nonlocal sid
        sid += 1
        return f"s{sid}"

    try:
        for loc in sources:
            is_url = loc.startswith(("http://", "https://"))
            if adapter in ("llmstxt", "crawl") and is_url:
                content_sources.append(Source(id=_next_id(), location=loc, adapter=adapter))
                continue
            direct = openapi.probe(Source(id="probe", location=loc, adapter="openapi"))
            if direct.score == 1.0:
                spec_sources.append(Source(id=_next_id(), location=loc, adapter="openapi"))
                continue
            if not is_url:
                typer.secho(f"structural failure: {loc} is not a parseable OpenAPI spec "
                            f"(local html/pdf sources land in a later release)", err=True, fg="red")
                raise typer.Exit(EXIT_STRUCTURAL)

            plan = run_detect(loc, session, api_version)
            typer.echo(f"[detect] platform={plan.platform or '-'} "
                       f"specs={len(plan.specs)} content={plan.content_adapter or '-'} "
                       f"({plan.content_pages} pages)")
            for note in plan.notes:
                typer.secho(f"note: {note}", fg="yellow")
            if not plan.chosen_specs and plan.content_adapter is None:
                typer.secho("structural failure: nothing extractable detected at "
                            f"{loc} — see notes above", err=True, fg="red")
                raise typer.Exit(EXIT_STRUCTURAL)
            if not yes and not typer.confirm("Proceed with this plan?", default=True):
                raise typer.Exit(EXIT_USAGE)
            for cand in plan.chosen_specs:
                spec_sources.append(Source(id=_next_id(), location=cand.url, adapter="openapi"))
            if plan.content_adapter:
                content_sources.append(Source(
                    id=_next_id(), location=loc, adapter=plan.content_adapter,
                    options={"platform": plan.platform}))

        raw_docs = []
        for src in spec_sources:
            raw_docs.extend(openapi.ingest(src, ws))

        skip_slugs = sorted({
            _re.sub(r"[^a-z0-9]", "", (d.content["operation"].get("operationId") or "").lower())
            for d in raw_docs
            if d.raw_type == "openapi-operation" and d.content["operation"].get("operationId")
        } - {""})

        content_adapters = {"llmstxt": LlmsTxtAdapter(session), "crawl": CrawlAdapter(session)}
        for src in content_sources:
            src.options.setdefault("skip_slugs", skip_slugs)
            raw_docs.extend(content_adapters[src.adapter].ingest(src, ws))
    finally:
        session.close()

    if not raw_docs:
        typer.secho("structural failure: no documents ingested", err=True, fg="red")
        raise typer.Exit(EXIT_STRUCTURAL)

    from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta

    ds = normalize(raw_docs, spec_sources + content_sources, name=name, ws=ws)
    counts = ds.facts["counts"]
    typer.echo(f"normalized: {counts['endpoint']} endpoints, "
               f"{counts['guide']} guides, {counts['concept']} concepts")

    mm = fallback_module_map(ds)
    meta = fallback_skill_meta(ds, name)
    if not no_llm:
        typer.secho("note: LLM organize not available yet — using deterministic fallback",
                    fg="yellow")

    skill_dir = emit_skill(ds, mm, meta, ws, out)
    errors, warnings = validate_skill(skill_dir)
    for w in warnings:
        typer.secho(f"warning: {w}", fg="yellow")
    if errors:
        for e in errors:
            typer.secho(f"error: {e}", err=True, fg="red")
        raise typer.Exit(EXIT_VALIDATION)
    typer.secho(f"skill written to {skill_dir}", fg="green")
```

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_build_site_e2e.py -v` → PASS (3); `uv run pytest -q` → suíte TODA verde (todas as tasks anteriores + Plano 1 intactos).

- [ ] **Step 4: Smoke real (manual, fora de CI)**

Run: `uv run rag-skill detect https://docs.synctera.com/v2/reference/introduction` — deve listar specs v0/v1/v2 com v2 escolhido e llms.txt como conteúdo.

- [ ] **Step 5: Commit**

```bash
git add rag_skill/cli.py tests/test_build_site_e2e.py
git commit -m "feat: site URL builds via detection cascade (detect + build integration)"
```

---

## Self-Review (executado na escrita do plano)

1. **Cobertura da spec (escopo Plano 2):** §4.1 cascata (sondas sempre, conteúdo llmstxt→platform-como-option→crawl, browser explícito como futuro) ✔; §4.2 llmstxt (dedup exato), platform/Mintlify (.md validado anti soft-200), crawl (escopo por prefixo, profundidade 4), seleção de versão ✔; §4.3 UA/robots/backoff/cache/--refresh ✔; §8 flags novas ✔. Fora: browser/PDF/git/localfiles/update/install/LLM (planos 3–5), build-report.json detalhado (registrado como débito — hoje `notes` do plano + logs).
2. **Placeholders:** nenhum; todo step tem código/comando completo.
3. **Consistência de tipos:** `FetchSession.get -> FetchResult` usado por platform/llmstxt/crawl/discovery/detect; `fetch_page_markdown(session, url, platform) -> (str, str)` consistente entre Tasks 5, 7 e 8; `SpecCandidate` compartilhado entre Tasks 6 e 9; `Source.options` chaves (`platform`, `skip_slugs`, `scope_prefix`, `max_depth`, `max_pages`) consistentes entre Tasks 7, 8 e 10; `detect` CLI usa `run_detect` para evitar colisão de nome.
