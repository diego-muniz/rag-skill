# rag-skill — Plano 3: Organize LLM (Copilot CLI) + rede concorrente + build-report

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** builds sem `--no-llm` usam o **GitHub Copilot CLI headless** para gerar module-map e SKILL.md de verdade (description/triggers sem TODO), com fallback determinístico garantido; fetch de páginas fica **concorrente (4 workers)** — o build frio da Synctera cai de 1h12 para minutos; `build-report.json` passa a ser sempre escrito (spec §8.1) e o OpenAPIAdapter passa pela `FetchSession`.

**Architecture:** spec §6.1–§6.4. Provider atrás de interface (`LLMProvider`), Copilot invocado com CWD isolado por chamada, timeout duro, stdin desanexado; contrato "escreva JSON neste arquivo" validado por JSON Schema + checagens semânticas, ≤2 retries com o erro anexado, artefatos persistidos em `<workspace>/llm/`. Testes 100% offline com um **`copilot` fake** (script sh no PATH).

**Tech Stack:** adiciona `jsonschema>=4.21` ao core. `concurrent.futures.ThreadPoolExecutor` para prefetch.

## Global Constraints

(iguais aos Planos 1–2, mais:)
- LLM: 2 chamadas fixas (module-map, skill-meta), cada uma com até 2 retries; timeout duro por chamada 180 s (env `RAGSKILL_LLM_TIMEOUT`); CWD do subprocesso = diretório descartável da tentativa; só `out/<etapa>.json` é lido; exit ≠ 0 ou timeout = tentativa falha; o build **nunca** quebra por causa do LLM (fallback), exceto sob `--require-llm` (exit 4).
- `--no-llm` e `--require-llm` são mutuamente exclusivos (exit 4).
- Lockfile `organize` registra `{provider, model}` ou `{provider: "fallback", reason}`.
- `build-report.json` sempre escrito em `<workspace>/build-report.json` (mesmo em falha de validação).
- Concorrência de fetch: 4 workers default; throttle por host (200 ms) mantido **entre threads** (reserva de slot com lock).
- Nomes das etapas LLM: `module-map`, `skill-meta` (arquivos `out/module-map.json`, `out/skill-meta.json`). naming-review fica fora do Plano 3 (cosmético, spec marca opcional).

---

### Task 1: BuildReport + registro nos adapters

**Files:**
- Create: `rag_skill/report.py`
- Modify: `rag_skill/adapters/base.py` (campo `report` no Workspace), `rag_skill/adapters/llmstxt.py`, `rag_skill/adapters/crawl.py` (registrar skips/falhas), `rag_skill/cli.py` (escrever o report)
- Test: `tests/test_report.py`

**Interfaces:**
- Produces:
  - `BuildReport(BaseModel)`: `fetch_failures: list[dict]` (`{url, status, stage}`), `dedup_skipped: list[str]`, `robots_exempt: list[str]`, `notes: list[str]`, `organize: dict = {"provider": "fallback"}`, `counts: dict = {}`; método `write(path: Path) -> None` (JSON indentado).
  - `Workspace` ganha campo `report: BuildReport = field(default_factory=BuildReport)`.
  - LlmsTxtAdapter/CrawlAdapter registram: URL pulada por dedup → `ws.report.dedup_skipped.append(url)`; página com status ≠ 200 e md vazio → `ws.report.fetch_failures.append({"url": url, "status": <status ou 0>, "stage": self.name})` (para isso, `fetch_page_markdown` passa a retornar também o status: **nova assinatura** `fetch_page_markdown(session, url, platform) -> tuple[str, str, int]` — (md, title, status da página html)); entradas com `FetchBlockedError` → nota.
  - `build` escreve `ws.root / "build-report.json"` num `finally` (sempre), preenchendo `counts` do docset quando existir.

- [ ] **Step 1: Teste falhando** — `tests/test_report.py`:

```python
import json

from typer.testing import CliRunner

from rag_skill.cli import app
from rag_skill.report import BuildReport

runner = CliRunner()


def test_report_model_roundtrip(tmp_path):
    r = BuildReport()
    r.dedup_skipped.append("https://x/reference/listaccounts")
    r.write(tmp_path / "r.json")
    data = json.loads((tmp_path / "r.json").read_text())
    assert data["dedup_skipped"] == ["https://x/reference/listaccounts"]
    assert data["organize"]["provider"] == "fallback"


def test_build_writes_report_with_dedup(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", f"{site_url}/index.html", "--name", "rep-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    report = json.loads((tmp_path / ".ragskill-rep-docs" / "build-report.json").read_text())
    assert any("listaccounts" in u for u in report["dedup_skipped"])
    assert report["counts"]["endpoint"] == 2


def test_build_writes_report_even_on_failure(tmp_path, serve_dir, monkeypatch):
    monkeypatch.chdir(tmp_path)
    empty = tmp_path / "void"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(empty)
    result = runner.invoke(app, ["build", f"{url}/index.html", "--name", "failrep",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes"])
    assert result.exit_code == 1
    assert (tmp_path / ".ragskill-failrep" / "build-report.json").exists()
```

Run: `uv run pytest tests/test_report.py -v` → FAIL (módulo inexistente).

- [ ] **Step 2: Implementar**

`rag_skill/report.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class BuildReport(BaseModel):
    fetch_failures: list[dict[str, Any]] = Field(default_factory=list)
    dedup_skipped: list[str] = Field(default_factory=list)
    robots_exempt: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    organize: dict[str, Any] = Field(default_factory=lambda: {"provider": "fallback"})
    counts: dict[str, int] = Field(default_factory=dict)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
```

`rag_skill/adapters/base.py` — Workspace vira:

```python
@dataclass
class Workspace:
    root: Path
    report: "BuildReport" = field(default_factory=lambda: _new_report())
```

com, no topo do arquivo (evitando import circular):

```python
from dataclasses import dataclass, field


def _new_report():
    from rag_skill.report import BuildReport

    return BuildReport()
```

(e ajustar o import de `dataclass` já existente para incluir `field`).

`rag_skill/adapters/platform.py` — `fetch_page_markdown` retorna `(md, title, status)`:

```python
def fetch_page_markdown(session: FetchSession, url: str, platform: str | None) -> tuple[str, str, int]:
    page = session.get(url)
    html = page.text if page.status == 200 else ""
    if platform == "mintlify":
        variant = session.get(url.rstrip("/") + ".md")
        if variant.status == 200 and md_variant_valid(variant.text, html):
            md = variant.text.strip()
            return md, extract_title(md) or extract_title(html), page.status
    md = html_to_markdown(html, url=url)
    return md, extract_title(html) or extract_title(md), page.status
```

Ajustar os DOIS call sites (llmstxt, crawl) e os testes de plataforma existentes (`md, title = ...` → `md, title, _ = ...`).

`rag_skill/adapters/llmstxt.py` — no `ingest`, nos pontos de skip/falha:

```python
            if slug and slug in skip:
                ws.report.dedup_skipped.append(entry.url)
                continue
            try:
                md, title, status = fetch_page_markdown(self.session, entry.url, platform)
            except FetchBlockedError as exc:
                ws.report.notes.append(str(exc))
                continue
            if not md:
                ws.report.fetch_failures.append({"url": entry.url, "status": status, "stage": self.name})
                continue
```

`rag_skill/adapters/crawl.py` — idem no loop de páginas do `ingest`.

`rag_skill/cli.py` — no `build`, envolver o miolo (da criação das fontes até o validate) num `try/finally` externo que sempre escreve o report:

```python
    try:
        ...pipeline existente...
        ws.report.counts = dict(ds.facts["counts"])
    finally:
        ws.report.write(ws.root / "build-report.json")
```

(estruturar de forma que `ws` exista antes do try; falhas de detect/ingest continuam com os mesmos exit codes.)

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_report.py -v` → PASS (3); `uv run pytest -q` → suíte toda verde (ajustes de assinatura incluídos).

- [ ] **Step 4: Commit**

```bash
git add rag_skill/report.py rag_skill/adapters/ rag_skill/cli.py tests/test_report.py tests/test_platform.py
git commit -m "feat: build-report.json always written; adapters record dedup/fetch events"
```

---

### Task 2: Fetch concorrente (prefetch + throttle thread-safe)

**Files:**
- Modify: `rag_skill/net.py`, `rag_skill/adapters/llmstxt.py`, `rag_skill/adapters/crawl.py`
- Test: `tests/test_net_concurrency.py`

**Interfaces:**
- Produces:
  - `FetchSession.prefetch(urls: list[str], max_concurrency: int = 4) -> None` — aquece o cache em paralelo (ThreadPoolExecutor); engole `FetchBlockedError`; no-op sem `cache_dir`.
  - Throttle reescrito como **reserva de slot** thread-safe: lock protege só a contabilidade (`_next_slot[host]`); o `sleep` acontece fora do lock. Comportamento single-thread preservado (testes existentes de timing continuam passando).
  - `_robots_for` protegido pelo mesmo lock (dict compartilhado).
  - LlmsTxtAdapter.ingest: antes do loop, `prefetch` das URLs das entradas não-deduplicadas (+ variantes `.md` quando platform mintlify). CrawlAdapter.ingest: idem para o ramo sitemap (BFS continua sequencial — descoberta de links é inerentemente serial; anotar).

- [ ] **Step 1: Teste falhando** — `tests/test_net_concurrency.py`:

```python
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from rag_skill.net import FetchSession


def _slow_server(delay: float):
    class Slow(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/robots.txt":
                self.send_response(404)
                self.end_headers()
                return
            time.sleep(delay)
            body = self.path.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_prefetch_is_concurrent_and_warms_cache(tmp_path):
    srv, base = _slow_server(0.3)
    try:
        urls = [f"{base}/p{i}" for i in range(8)]
        with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
            t0 = time.monotonic()
            s.prefetch(urls, max_concurrency=4)
            elapsed = time.monotonic() - t0
            assert elapsed < 1.5          # sequencial seria >= 2.4s (8 x 0.3)
            r = s.get(urls[0])
            assert r.from_cache and r.text == "/p0"
    finally:
        srv.shutdown()


def test_prefetch_without_cache_dir_is_noop():
    with FetchSession(delay_ms=0) as s:
        s.prefetch(["http://127.0.0.1:1/x"])  # não pode levantar nem demorar


def test_throttle_thread_safe_still_spaces_same_host(tmp_path):
    srv, base = _slow_server(0.0)
    try:
        urls = [f"{base}/q{i}" for i in range(4)]
        with FetchSession(cache_dir=tmp_path / "c", delay_ms=150) as s:
            t0 = time.monotonic()
            s.prefetch(urls, max_concurrency=4)
            elapsed = time.monotonic() - t0
            assert elapsed >= 0.45        # 4 slots espaçados de 150ms = 3 gaps
    finally:
        srv.shutdown()
```

Run → FAIL (`prefetch` inexistente).

- [ ] **Step 2: Implementar em `rag_skill/net.py`**

No `__init__`, substituir `self._last_hit: dict[str, float] = {}` por:

```python
        self._next_slot: dict[str, float] = {}
        self._lock = threading.Lock()
```

(+ `import threading` no topo). Substituir `_throttle`:

```python
    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        with self._lock:
            now = time.monotonic()
            slot = max(self._next_slot.get(host, now), now)
            self._next_slot[host] = slot + self.delay_ms / 1000.0
        wait = slot - time.monotonic()
        if wait > 0:
            time.sleep(wait)
```

Proteger `_robots_for` (o acesso ao dict) com o mesmo lock — computar fora, gravar dentro:

```python
    def _robots_for(self, url: str):
        origin = "{0.scheme}://{0.netloc}".format(urlparse(url))
        with self._lock:
            if origin in self._robots:
                return self._robots[origin]
        rp = urllib.robotparser.RobotFileParser()
        parsed = None
        try:
            resp = self._client.get(f"{origin}/robots.txt")
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                parsed = rp
        except httpx.HTTPError:
            parsed = None
        with self._lock:
            self._robots.setdefault(origin, parsed)
            return self._robots[origin]
```

Adicionar:

```python
    def prefetch(self, urls: list[str], max_concurrency: int = 4) -> None:
        """Warm the disk cache concurrently. No-op without cache_dir."""
        if not self.cache_dir or not urls:
            return
        from concurrent.futures import ThreadPoolExecutor

        def _one(url: str) -> None:
            try:
                self.get(url)
            except FetchBlockedError:
                pass

        with ThreadPoolExecutor(max_workers=max_concurrency) as pool:
            list(pool.map(_one, dict.fromkeys(urls)))
```

`rag_skill/adapters/llmstxt.py` — no início do `ingest`, após montar `skip`/`platform`:

```python
        entries = [e for e in self._entries(source)
                   if not ((slug := endpoint_slug_from_path(urlparse(e.url).path)) and slug in skip)]
        skipped = [e.url for e in self._entries(source) if e not in entries]
```

Simplificar sem duplo parse: computar a lista una vez —

```python
        kept, docs = [], []
        for entry in self._entries(source):
            slug = endpoint_slug_from_path(urlparse(entry.url).path)
            if slug and slug in skip:
                ws.report.dedup_skipped.append(entry.url)
                continue
            kept.append(entry)
        urls = [e.url for e in kept]
        if platform == "mintlify":
            urls += [u.rstrip("/") + ".md" for u in urls]
        self.session.prefetch(urls)
        for entry in kept:
            ...loop existente de fetch_page_markdown...
```

`rag_skill/adapters/crawl.py` — no ramo sitemap do `ingest`, depois de montar `urls` e antes do loop:

```python
        prefetch_urls = list(urls)
        if platform == "mintlify":
            prefetch_urls += [u.rstrip("/") + ".md" for u in urls]
        self.session.prefetch(prefetch_urls)
```

(no ramo BFS não há prefetch — comentário de uma linha explicando.)

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_net_concurrency.py tests/test_net.py tests/test_llmstxt_adapter.py tests/test_crawl_adapter.py -v` → PASS; `uv run pytest -q` verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/net.py rag_skill/adapters/llmstxt.py rag_skill/adapters/crawl.py tests/test_net_concurrency.py
git commit -m "feat: concurrent prefetch (4 workers) with thread-safe per-host throttle"
```

---

### Task 3: OpenAPIAdapter via FetchSession

**Files:**
- Modify: `rag_skill/adapters/openapi.py`, `rag_skill/cli.py`
- Test: `tests/test_openapi_session.py`

**Interfaces:**
- Produces: `OpenAPIAdapter(session: FetchSession | None = None)`; para locations http(s) com session: usa `session.get` (cache/throttle/robots); status ≠ 200 ⇒ `OSError(f"HTTP {status} fetching {url}")`; sem session (default): comportamento atual (httpx direto) — call sites do Plano 1/testes existentes intactos. `build` no cli passa `session` (criar a session ANTES do adapter). Com cache, probe+ingest fazem **1 request** por spec.

- [ ] **Step 1: Teste falhando** — `tests/test_openapi_session.py`:

```python
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.net import FetchSession

FIXTURES = Path(__file__).parent / "fixtures"


class _Counting(SimpleHTTPRequestHandler):
    counts: dict = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        type(self).counts[self.path] = type(self).counts.get(self.path, 0) + 1
        super().do_GET()


def test_probe_and_ingest_single_fetch_with_session(tmp_path):
    _Counting.counts = {}
    handler = partial(_Counting, directory=str(FIXTURES / "site"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/openapi-v2.json"
        with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
            adapter = OpenAPIAdapter(session=s)
            src = Source(id="s1", location=url, adapter="openapi")
            assert adapter.probe(src).score == 1.0
            docs = adapter.ingest(src, Workspace(root=tmp_path / ".r"))
        assert len([d for d in docs if d.raw_type == "openapi-operation"]) == 2
        assert _Counting.counts["/openapi-v2.json"] == 1     # cache absorveu o segundo fetch
    finally:
        srv.shutdown()


def test_without_session_still_works(mini_spec_path, tmp_path):
    adapter = OpenAPIAdapter()
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    assert adapter.probe(src).score == 1.0
    assert len(adapter.ingest(src, Workspace(root=tmp_path / ".r"))) == 5
```

Run → FAIL (construtor não aceita session).

- [ ] **Step 2: Implementar**

`rag_skill/adapters/openapi.py`:

```python
class OpenAPIAdapter:
    name = "openapi"
    robots_policy = "honor"

    def __init__(self, session: "FetchSession | None" = None) -> None:
        self.session = session

    def _load(self, location: str) -> str:
        if self.session is not None and location.startswith(("http://", "https://")):
            resp = self.session.get(location)
            if resp.status != 200:
                raise OSError(f"HTTP {resp.status} fetching {location}")
            return resp.text
        return _load_spec_text(location)
```

(usar `self._load` em `probe` e `ingest` no lugar de `_load_spec_text`; import de FetchSession só para typing via string/`TYPE_CHECKING`.)

`rag_skill/cli.py` — em `build`, mover a criação de `ws`/`session` para antes do adapter e usar `OpenAPIAdapter(session=session)`.

- [ ] **Step 3: Rodar** — PASS (2); `uv run pytest -q` verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/openapi.py rag_skill/cli.py tests/test_openapi_session.py
git commit -m "feat: OpenAPI adapter routes through FetchSession (cache, single fetch)"
```

---

### Task 4: LLMProvider + CopilotCLIProvider + copilot fake

**Files:**
- Modify: `pyproject.toml` (dep `jsonschema>=4.21`)
- Create: `rag_skill/organize/provider.py`
- Modify: `tests/conftest.py` (fixture `fake_copilot`)
- Test: `tests/test_provider.py`

**Interfaces:**
- Produces:
  - `ProviderUnavailable(Exception)`, `ProviderCallError(Exception)` (mensagem = razão: timeout/exit≠0/arquivo ausente/JSON inválido/schema).
  - `LLMProvider(Protocol)`: `name: str`, `model: str | None`, `available() -> bool`, `complete(prompt: str, call_dir: Path, expect: Path, schema: dict) -> dict`.
  - `CopilotCLIProvider(model: str | None = None, timeout: float | None = None, binary: str = "copilot")` — `name = "copilot-cli"`; timeout default 180.0, override por env `RAGSKILL_LLM_TIMEOUT`; `available()` roda `[binary, "--version"]` (capture, 10 s, False em FileNotFoundError/erro); `complete()`: roda `[binary, "-p", prompt, "-s", "--no-ask-user", "--add-dir", str(call_dir), "--allow-tool", "write"]` (+ `["--model", model]` se setado) com `cwd=call_dir`, `stdin=subprocess.DEVNULL`, `capture_output=True`, `timeout=self.timeout` (TimeoutExpired ⇒ kill + `ProviderCallError("timeout")`); exit ≠ 0 ⇒ `ProviderCallError`; lê **somente** `expect`; ausente/JSON inválido ⇒ `ProviderCallError`; valida com `jsonschema.validate` (ValidationError ⇒ `ProviderCallError` com a mensagem); retorna o dict.
  - Fixture `fake_copilot(tmp_path_factory, monkeypatch)` em conftest: cria script sh executável `copilot` num dir e o PREPENDE ao PATH; comportamento dirigido por env:
    - `FAKE_COPILOT_MODE=ok` (default): `mkdir -p out; cp "$FAKE_COPILOT_PAYLOAD" "out/$FAKE_COPILOT_OUT"`
    - `=garbage`: escreve `not json{` no arquivo de saída
    - `=hang`: `sleep 30`
    - `=fail`: `exit 1`
    - `--version` como 1º arg: `echo fake-copilot 1.0; exit 0`
  - A fixture retorna um helper `set_mode(mode, payload_path=None, out_name="module-map.json")` que seta os env vars via monkeypatch.

- [ ] **Step 1: Fixture em `tests/conftest.py`** (append):

```python
FAKE_COPILOT_SCRIPT = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "fake-copilot 1.0"; exit 0; fi
case "${FAKE_COPILOT_MODE:-ok}" in
  ok)      mkdir -p out; cp "$FAKE_COPILOT_PAYLOAD" "out/${FAKE_COPILOT_OUT:?}";;
  garbage) mkdir -p out; printf 'not json{' > "out/${FAKE_COPILOT_OUT:?}";;
  hang)    sleep 30;;
  fail)    exit 1;;
esac
"""


@pytest.fixture
def fake_copilot(tmp_path, monkeypatch):
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    script = bin_dir / "copilot"
    script.write_text(FAKE_COPILOT_SCRIPT)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")

    def set_mode(mode: str, payload: Path | None = None, out_name: str = "module-map.json"):
        monkeypatch.setenv("FAKE_COPILOT_MODE", mode)
        monkeypatch.setenv("FAKE_COPILOT_OUT", out_name)
        if payload is not None:
            monkeypatch.setenv("FAKE_COPILOT_PAYLOAD", str(payload))

    return set_mode
```

(adicionar `import os` no topo do conftest se faltar.)

- [ ] **Step 2: Teste falhando** — `tests/test_provider.py`:

```python
import json

import pytest

from rag_skill.organize.provider import CopilotCLIProvider, ProviderCallError

SCHEMA = {"type": "object", "required": ["x"], "properties": {"x": {"type": "integer"}}}


def _call(provider, tmp_path):
    call_dir = tmp_path / "call"
    call_dir.mkdir(exist_ok=True)
    return provider.complete("do it", call_dir, call_dir / "out" / "module-map.json", SCHEMA)


def test_available_and_ok(fake_copilot, tmp_path):
    payload = tmp_path / "p.json"
    payload.write_text(json.dumps({"x": 1}))
    fake_copilot("ok", payload)
    p = CopilotCLIProvider()
    assert p.available()
    assert _call(p, tmp_path) == {"x": 1}


def test_unavailable_without_binary(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))      # PATH sem copilot
    assert not CopilotCLIProvider().available()


def test_garbage_json_raises(fake_copilot, tmp_path):
    fake_copilot("garbage")
    with pytest.raises(ProviderCallError):
        _call(CopilotCLIProvider(), tmp_path)


def test_schema_violation_raises(fake_copilot, tmp_path):
    payload = tmp_path / "p.json"
    payload.write_text(json.dumps({"x": "not-an-int"}))
    fake_copilot("ok", payload)
    with pytest.raises(ProviderCallError):
        _call(CopilotCLIProvider(), tmp_path)


def test_timeout_kills_and_raises(fake_copilot, tmp_path):
    fake_copilot("hang")
    with pytest.raises(ProviderCallError, match="timeout"):
        _call(CopilotCLIProvider(timeout=1.0), tmp_path)


def test_nonzero_exit_raises(fake_copilot, tmp_path):
    fake_copilot("fail")
    with pytest.raises(ProviderCallError):
        _call(CopilotCLIProvider(), tmp_path)
```

Run → FAIL.

- [ ] **Step 3: Implementar `rag_skill/organize/provider.py`** (+ dep)

`pyproject.toml`: adicionar `"jsonschema>=4.21",` às dependencies; `uv sync`.

```python
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Protocol

import jsonschema


class ProviderUnavailable(Exception):
    pass


class ProviderCallError(Exception):
    pass


class LLMProvider(Protocol):
    name: str
    model: str | None

    def available(self) -> bool: ...

    def complete(self, prompt: str, call_dir: Path, expect: Path, schema: dict) -> dict: ...


class CopilotCLIProvider:
    name = "copilot-cli"

    def __init__(self, model: str | None = None, timeout: float | None = None,
                 binary: str = "copilot") -> None:
        self.model = model
        self.binary = binary
        env_timeout = os.environ.get("RAGSKILL_LLM_TIMEOUT")
        self.timeout = timeout if timeout is not None else (
            float(env_timeout) if env_timeout else 180.0)

    def available(self) -> bool:
        try:
            proc = subprocess.run([self.binary, "--version"], capture_output=True,
                                  timeout=10, stdin=subprocess.DEVNULL)
            return proc.returncode == 0
        except (FileNotFoundError, subprocess.SubprocessError, OSError):
            return False

    def complete(self, prompt: str, call_dir: Path, expect: Path, schema: dict) -> dict:
        call_dir.mkdir(parents=True, exist_ok=True)
        cmd = [self.binary, "-p", prompt, "-s", "--no-ask-user",
               "--add-dir", str(call_dir), "--allow-tool", "write"]
        if self.model:
            cmd += ["--model", self.model]
        try:
            proc = subprocess.run(cmd, cwd=call_dir, capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise ProviderCallError(f"timeout after {self.timeout}s") from exc
        except (FileNotFoundError, OSError) as exc:
            raise ProviderCallError(str(exc)) from exc
        if proc.returncode != 0:
            stderr = proc.stderr.decode(errors="replace")[-500:]
            raise ProviderCallError(f"exit {proc.returncode}: {stderr}")
        if not expect.exists():
            raise ProviderCallError(f"expected output file not written: {expect.name}")
        try:
            data = json.loads(expect.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProviderCallError(f"invalid JSON in {expect.name}: {exc}") from exc
        try:
            jsonschema.validate(data, schema)
        except jsonschema.ValidationError as exc:
            raise ProviderCallError(f"schema violation: {exc.message}") from exc
        return data
```

- [ ] **Step 4: Rodar** — `uv run pytest tests/test_provider.py -v` → PASS (6); suíte verde.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock rag_skill/organize/provider.py tests/conftest.py tests/test_provider.py
git commit -m "feat: LLMProvider interface + CopilotCLIProvider with isolated calls"
```

---

### Task 5: Organizer — chamada module-map

**Files:**
- Create: `rag_skill/organize/organizer.py`
- Test: `tests/test_organizer_module_map.py`

**Interfaces:**
- Produces:
  - `OrganizeError(Exception)` — retries esgotados; carrega a última razão.
  - `MODULE_MAP_SCHEMA` (JSON Schema): `{modules: [{slug, title, description?}], assignments: {str: str}}`, slugs `^[a-z0-9]+(-[a-z0-9]+)*$`, 1–20 módulos.
  - `MODULE_MAP_PROMPT` (constante, inglês): instruções para ler `./inventory.json`, agrupar espelhando a organização oficial (tags p/ endpoints, seções p/ guias) e escrever **apenas** `./out/module-map.json` no shape do schema; regra explícita: todo docId exatamente uma vez, valores ⊆ slugs.
  - `llm_module_map(provider, ds: DocSet, ws: Workspace) -> ModuleMap` —
    1. `call_dir = ws.root / "llm" / "module-map" / f"attempt-{n}"`; escreve `inventory.json` (lista `{id, title[:120], kind, tag, method, path, url}`) e `prompt.txt`;
    2. `provider.complete(prompt, call_dir, call_dir / "out" / "module-map.json", MODULE_MAP_SCHEMA)`;
    3. validação semântica extra (além do schema): `set(assignments.keys()) == {ids do inventário}`; `set(assignments.values()) ⊆ {slugs}`; slugs únicos. Falha ⇒ retry (máx. 2 retries, 3 tentativas) com `"\n\nPrevious attempt failed validation: <razão>"` anexado ao prompt;
    4. esgotou ⇒ `OrganizeError(última razão)`; sucesso ⇒ `ModuleMap` (modelos do fallback reutilizados).
  - Cada tentativa preserva em disco `prompt.txt` e o `out/` retornado (post-mortem, spec §8.1).

- [ ] **Step 1: Teste falhando** — `tests/test_organizer_module_map.py`:

```python
import json

import pytest

from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet, DocumentMeta
from rag_skill.organize.organizer import OrganizeError, llm_module_map


def _ds():
    return DocSet(name="t", documents=[
        DocumentMeta(id="GET-a", kind="endpoint", title="List A", source_id="s1",
                     source_url="https://x", tag="Accounts", filename="GET-a.md"),
        DocumentMeta(id="guide-one", kind="guide", title="Guide One", source_id="s1",
                     source_url="https://x/g", filename="guide-one.md"),
    ])


class FakeProvider:
    name = "fake"
    model = None

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def available(self):
        return True

    def complete(self, prompt, call_dir, expect, schema):
        self.prompts.append(prompt)
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


GOOD = {"modules": [{"slug": "accounts", "title": "Accounts"},
                    {"slug": "docs", "title": "Docs"}],
        "assignments": {"GET-a": "accounts", "guide-one": "docs"}}


def test_happy_path(tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    mm = llm_module_map(FakeProvider([GOOD]), _ds(), ws)
    assert mm.assignments["GET-a"] == "accounts"
    inv = json.loads((ws.root / "llm" / "module-map" / "attempt-1" / "inventory.json").read_text())
    assert {d["id"] for d in inv} == {"GET-a", "guide-one"}


def test_semantic_retry_then_success(tmp_path):
    bad = {"modules": [{"slug": "accounts", "title": "A"}],
           "assignments": {"GET-a": "accounts"}}          # falta guide-one
    provider = FakeProvider([bad, GOOD])
    mm = llm_module_map(provider, _ds(), tmp_path_ws(tmp_path))
    assert len(provider.prompts) == 2
    assert "Previous attempt failed validation" in provider.prompts[1]
    assert mm.assignments["guide-one"] == "docs"


def tmp_path_ws(tmp_path):
    return Workspace(root=tmp_path / ".r")


def test_exhausted_retries_raise(tmp_path):
    bad = {"modules": [{"slug": "m", "title": "M"}], "assignments": {"GET-a": "nope"}}
    with pytest.raises(OrganizeError):
        llm_module_map(FakeProvider([bad, bad, bad]), _ds(), tmp_path_ws(tmp_path))
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/organize/organizer.py`**

```python
from __future__ import annotations

import json
from pathlib import Path

from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet
from rag_skill.organize.fallback import Module, ModuleMap, SkillMeta
from rag_skill.organize.provider import LLMProvider, ProviderCallError

_SLUG_PATTERN = "^[a-z0-9]+(-[a-z0-9]+)*$"

MODULE_MAP_SCHEMA = {
    "type": "object",
    "required": ["modules", "assignments"],
    "properties": {
        "modules": {
            "type": "array", "minItems": 1, "maxItems": 20,
            "items": {
                "type": "object", "required": ["slug", "title"],
                "properties": {"slug": {"type": "string", "pattern": _SLUG_PATTERN},
                               "title": {"type": "string"},
                               "description": {"type": "string"}},
            },
        },
        "assignments": {"type": "object", "additionalProperties": {"type": "string"}},
    },
}

MODULE_MAP_PROMPT = """You are organizing an API documentation skill for coding agents.
Read ./inventory.json — a JSON list of documents with fields: id, title, kind
(endpoint|guide|concept), tag, method, path, url.

Group the documents into coherent modules that mirror how the official documentation
organizes content: group endpoints by their tag/resource, and guides/concepts by their
section or theme. Use at most 20 modules. Slugs must be kebab-case.

Write ONLY a JSON file at ./out/module-map.json with this exact shape:
{"modules": [{"slug": "...", "title": "...", "description": "..."}],
 "assignments": {"<document id>": "<module slug>"}}

Hard rules: every document id from inventory.json appears in assignments exactly once;
every assignment value is one of your module slugs. Do not write any other file.
Do not print JSON to stdout."""

_MAX_ATTEMPTS = 3


class OrganizeError(Exception):
    pass


def _inventory(ds: DocSet) -> list[dict]:
    return [{"id": d.id, "title": d.title[:120], "kind": d.kind, "tag": d.tag,
             "method": d.method, "path": d.path, "url": d.source_url}
            for d in ds.documents]


def _validate_module_map(data: dict, ids: set[str]) -> str | None:
    slugs = [m["slug"] for m in data["modules"]]
    if len(set(slugs)) != len(slugs):
        return "duplicate module slugs"
    assigned = set(data["assignments"].keys())
    if assigned != ids:
        missing, extra = ids - assigned, assigned - ids
        return f"assignments mismatch: missing={sorted(missing)[:5]} extra={sorted(extra)[:5]}"
    bad = {v for v in data["assignments"].values()} - set(slugs)
    if bad:
        return f"assignment values not in module slugs: {sorted(bad)[:5]}"
    return None


def _run_stage(provider: LLMProvider, ws: Workspace, stage: str, base_prompt: str,
               schema: dict, inputs: dict[str, str], semantic_check) -> dict:
    prompt = base_prompt
    last = "no attempts made"
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        call_dir = ws.root / "llm" / stage / f"attempt-{attempt}"
        call_dir.mkdir(parents=True, exist_ok=True)
        for fname, text in inputs.items():
            (call_dir / fname).write_text(text, encoding="utf-8")
        (call_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
        try:
            data = provider.complete(prompt, call_dir, call_dir / "out" / f"{stage}.json", schema)
        except ProviderCallError as exc:
            last = str(exc)
        else:
            reason = semantic_check(data)
            if reason is None:
                return data
            last = reason
        prompt = base_prompt + f"\n\nPrevious attempt failed validation: {last}"
    raise OrganizeError(last)


def llm_module_map(provider: LLMProvider, ds: DocSet, ws: Workspace) -> ModuleMap:
    inventory = _inventory(ds)
    ids = {d["id"] for d in inventory}
    data = _run_stage(
        provider, ws, "module-map", MODULE_MAP_PROMPT, MODULE_MAP_SCHEMA,
        {"inventory.json": json.dumps(inventory, indent=2, ensure_ascii=False)},
        lambda d: _validate_module_map(d, ids),
    )
    return ModuleMap(
        modules=[Module(slug=m["slug"], title=m["title"],
                        description=m.get("description", "")) for m in data["modules"]],
        assignments=dict(data["assignments"]),
    )
```

- [ ] **Step 3: Rodar** — PASS (3); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/organize/organizer.py tests/test_organizer_module_map.py
git commit -m "feat: LLM module-map stage with strict validation and retries"
```

---

### Task 6: Organizer — chamada skill-meta

**Files:**
- Modify: `rag_skill/organize/organizer.py`
- Test: `tests/test_organizer_skill_meta.py`

**Interfaces:**
- Produces:
  - `SKILL_META_SCHEMA`: `{description (50–1024), overviewMd, authMd, rules[≥1], antiPatterns[≥1]}` — **sem campo `name`** (o `--name` da CLI é a única autoridade).
  - `SKILL_META_PROMPT`: inglês; ler `./facts.json` e `./samples/*.md`; escrever só `./out/skill-meta.json`; description deve começar com "Use when", ≤1024 chars, terminar com keywords de acionamento **bilíngues (English + Portuguese)**; `authMd` só pode descrever esquemas presentes em facts.json; `rules`/`antiPatterns` 3–6 itens.
  - `llm_skill_meta(provider, ds: DocSet, ws: Workspace) -> SkillMeta` — inputs: `facts.json` (ds.facts) + até 6 amostras (`samples/<filename>` lidos de `ws.documents_dir`, truncados a 2.000 chars). Checagens semânticas: `"Use when" in description`; **auth**: tipos mencionados em `authMd` (bearer/oauth/api key/basic, case-insensitive) devem existir em `ds.facts["authSchemes"]` (mapeamento http+bearer→bearer, oauth2→oauth, apiKey→api key, http+basic→basic); menção órfã ⇒ retry com a discrepância. Retorna `SkillMeta` (camelCase→snake_case).

- [ ] **Step 1: Teste falhando** — `tests/test_organizer_skill_meta.py`:

```python
import pytest

from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet
from rag_skill.organize.organizer import OrganizeError, llm_skill_meta
from tests.test_organizer_module_map import FakeProvider


def _ds(auth=None):
    return DocSet(name="t", facts={
        "authSchemes": auth if auth is not None else
        [{"type": "http", "scheme": "bearer", "name": "bearerAuth", "sourceId": "s1"}],
        "servers": [], "apiVersions": [], "counts": {"endpoint": 1, "guide": 0, "concept": 0}})


GOOD_META = {"description": "Use when integrating with the Mini API. Extract schemas and "
                            "generate faithful clients. Triggers: mini api, contas, accounts.",
             "overviewMd": "Faithful mirror of the Mini API docs.",
             "authMd": "Bearer token — send Authorization: Bearer <API_KEY>.",
             "rules": ["Copy schemas exactly."], "antiPatterns": ["Do not invent fields."]}


def test_happy_path(tmp_path):
    meta = llm_skill_meta(FakeProvider([GOOD_META]), _ds(), Workspace(root=tmp_path / ".r"))
    assert meta.description.startswith("Use when")
    assert meta.rules == ["Copy schemas exactly."]


def test_auth_mention_not_in_facts_retries(tmp_path):
    bad = dict(GOOD_META, authMd="OAuth 2.0 client credentials flow.")   # facts só têm bearer
    provider = FakeProvider([bad, GOOD_META])
    meta = llm_skill_meta(provider, _ds(), Workspace(root=tmp_path / ".r"))
    assert len(provider.prompts) == 2
    assert "oauth" in provider.prompts[1].lower()
    assert "Bearer" in meta.auth_md


def test_missing_use_when_retries_then_fails(tmp_path):
    bad = dict(GOOD_META, description="Integrates with the Mini API for banking flows etc.")
    with pytest.raises(OrganizeError):
        llm_skill_meta(FakeProvider([bad, bad, bad]), _ds(), Workspace(root=tmp_path / ".r"))
```

Run → FAIL.

- [ ] **Step 2: Implementar** (append em `organizer.py`)

```python
SKILL_META_SCHEMA = {
    "type": "object",
    "required": ["description", "overviewMd", "authMd", "rules", "antiPatterns"],
    "properties": {
        "description": {"type": "string", "minLength": 50, "maxLength": 1024},
        "overviewMd": {"type": "string"},
        "authMd": {"type": "string"},
        "rules": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "antiPatterns": {"type": "array", "minItems": 1, "items": {"type": "string"}},
    },
}

SKILL_META_PROMPT = """You are writing the SKILL.md metadata for an Agent Skill that mirrors
API documentation. Read ./facts.json (auth schemes, servers, API versions, document counts)
and the sample documents under ./samples/.

Write ONLY a JSON file at ./out/skill-meta.json with this exact shape:
{"description": "...", "overviewMd": "...", "authMd": "...",
 "rules": ["..."], "antiPatterns": ["..."]}

Hard rules:
- description: starts with "Use when", max 1024 characters, written in English, and ends
  with a list of trigger keywords in BOTH English and Portuguese (integration terms,
  resource names, common phrasings a developer would type).
- authMd: describe ONLY the authentication schemes present in facts.json — never mention
  schemes that are not there.
- overviewMd: 2-4 sentences, English.
- rules and antiPatterns: 3-6 short imperative items each, faithful-first (copy schemas
  exactly, always cite sourceUrl, never invent endpoints).
Do not write any other file. Do not print JSON to stdout."""

_AUTH_FACT_TYPES = {
    ("http", "bearer"): "bearer",
    ("http", "basic"): "basic",
    ("oauth2", ""): "oauth",
    ("apikey", ""): "api key",
}
_AUTH_MENTIONS = {"bearer": ["bearer"], "oauth": ["oauth"], "api key": ["api key", "apikey"],
                  "basic": ["basic auth", "http basic", "basic authentication"]}


def _auth_types_in_facts(facts: dict) -> set[str]:
    types: set[str] = set()
    for scheme in facts.get("authSchemes", []):
        stype = str(scheme.get("type", "")).lower()
        sub = str(scheme.get("scheme", "")).lower()
        for (t, s), label in _AUTH_FACT_TYPES.items():
            if stype == t and (s == "" or sub == s):
                types.add(label)
    return types


def _validate_skill_meta(data: dict, facts: dict) -> str | None:
    if "Use when" not in data["description"]:
        return 'description must contain "Use when"'
    allowed = _auth_types_in_facts(facts)
    mentioned = {label for label, needles in _AUTH_MENTIONS.items()
                 if any(n in data["authMd"].lower() for n in needles)}
    orphan = mentioned - allowed
    if orphan:
        return (f"authMd mentions schemes not present in facts.json: {sorted(orphan)}; "
                f"allowed: {sorted(allowed) or 'none'}")
    return None


def llm_skill_meta(provider: LLMProvider, ds: DocSet, ws: Workspace) -> SkillMeta:
    inputs = {"facts.json": json.dumps(ds.facts, indent=2, ensure_ascii=False)}
    for doc in ds.documents[:6]:
        path = ws.documents_dir / doc.filename
        if path.exists():
            inputs[f"samples/{doc.filename}"] = path.read_text(encoding="utf-8")[:2000]
    data = _run_stage(provider, ws, "skill-meta", SKILL_META_PROMPT, SKILL_META_SCHEMA,
                      inputs, lambda d: _validate_skill_meta(d, ds.facts))
    return SkillMeta(description=data["description"], overview_md=data["overviewMd"],
                     auth_md=data["authMd"], rules=list(data["rules"]),
                     anti_patterns=list(data["antiPatterns"]))
```

`_run_stage` precisa criar subdiretórios de inputs (`samples/x.md`): no loop de escrita usar `(call_dir / fname).parent.mkdir(parents=True, exist_ok=True)` antes do write.

- [ ] **Step 3: Rodar** — PASS (3); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/organize/organizer.py tests/test_organizer_skill_meta.py
git commit -m "feat: LLM skill-meta stage with auth semantic check"
```

---

### Task 7: Fiação no build + `--require-llm` + E2E com copilot fake

**Files:**
- Modify: `rag_skill/cli.py`, `rag_skill/emit/skill.py`
- Test: `tests/test_build_llm_e2e.py`

**Interfaces:**
- Produces:
  - `emit_skill(ds, mm, meta, ws, out_dir, organize_info: dict | None = None)` — lockfile `organize` = `organize_info or {"provider": "fallback"}` (call sites antigos intactos).
  - `build` ganha `--require-llm` e `--model M`; `--no-llm` + `--require-llm` juntos ⇒ exit 4. Fluxo organize:
    1. `--no-llm` ⇒ fallback direto (`organize_info={"provider": "fallback", "reason": "--no-llm"}`).
    2. senão, `CopilotCLIProvider(model=model)`; `available()` falso ⇒ `--require-llm`? exit 4 : warning + fallback (`reason: "copilot unavailable"`).
    3. disponível ⇒ `llm_module_map` + `llm_skill_meta`; `OrganizeError` ⇒ `--require-llm`? exit 4 : warning + fallback (`reason: str(exc)`).
    4. sucesso ⇒ `organize_info={"provider": "copilot-cli", "model": model or "default"}`.
  - `ws.report.organize = organize_info` (aparece no build-report).
  - Remove a nota antiga "LLM organize not available yet".

- [ ] **Step 1: Teste falhando** — `tests/test_build_llm_e2e.py`:

```python
import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()

MODULES = {"modules": [{"slug": "core", "title": "Core"}], "assignments": {}}
META = {"description": "Use when integrating with the Mini API sandbox. Extract schemas, "
                       "generate clients faithfully. Triggers: mini api, accounts, contas, cartoes.",
        "overviewMd": "Mirror of Mini API docs.",
        "authMd": "Bearer token — Authorization: Bearer <API_KEY>.",
        "rules": ["Copy schemas exactly.", "Cite sourceUrl."],
        "antiPatterns": ["Never invent fields."]}


def _write_payloads(tmp_path, mini_spec_path):
    # assignments precisam cobrir os 4 endpoints do mini spec
    ids = ["GET-accounts", "POST-accounts", "GET-cards-card-id", "DELETE-cards-card-id"]
    modules = dict(MODULES, assignments={i: "core" for i in ids})
    mp = tmp_path / "modules.json"
    mp.write_text(json.dumps(modules))
    sp = tmp_path / "meta.json"
    sp.write_text(json.dumps(META))
    return mp, sp


def test_build_with_fake_llm(fake_copilot, mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    mp, sp = _write_payloads(tmp_path, mini_spec_path)
    # o fake usa UMA env por chamada; usar modo dirigido por etapa via FAKE_COPILOT_OUT
    # → configurar payload por etapa com um wrapper: primeiro module-map, depois skill-meta
    monkeypatch.setenv("FAKE_COPILOT_PAYLOAD_MODULE_MAP", str(mp))
    monkeypatch.setenv("FAKE_COPILOT_PAYLOAD_SKILL_META", str(sp))
    fake_copilot("stage-aware")
    result = runner.invoke(app, ["build", str(mini_spec_path), "--name", "llm-docs",
                                 "--out", str(tmp_path / "out"), "--yes"])
    assert result.exit_code == 0, result.output
    skill = tmp_path / "out" / "llm-docs"
    text = (skill / "SKILL.md").read_text()
    assert "TODO: refine description" not in text
    assert "mini api" in text
    lock = json.loads((skill / "ragskill.lock.json").read_text())
    assert lock["organize"] == {"provider": "copilot-cli", "model": "default"}
    assert (skill / "core" / "GET-accounts.md").exists()


def test_build_fallback_when_llm_fails(fake_copilot, mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    fake_copilot("fail")
    result = runner.invoke(app, ["build", str(mini_spec_path), "--name", "fb-docs",
                                 "--out", str(tmp_path / "out"), "--yes"])
    assert result.exit_code == 0, result.output
    lock = json.loads((tmp_path / "out" / "fb-docs" / "ragskill.lock.json").read_text())
    assert lock["organize"]["provider"] == "fallback"


def test_require_llm_exits_4_when_unavailable(mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))          # sem copilot
    result = runner.invoke(app, ["build", str(mini_spec_path), "--name", "req-docs",
                                 "--out", str(tmp_path / "out"), "--require-llm", "--yes"])
    assert result.exit_code == 4


def test_no_llm_and_require_llm_conflict(mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", str(mini_spec_path), "--name", "x-docs",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--require-llm", "--yes"])
    assert result.exit_code == 4
```

E adicionar o modo `stage-aware` ao script fake no conftest (substituir o case `ok)` por):

```sh
  ok)      mkdir -p out; cp "$FAKE_COPILOT_PAYLOAD" "out/${FAKE_COPILOT_OUT:?}";;
  stage-aware)
    mkdir -p out
    if [ -f inventory.json ]; then cp "$FAKE_COPILOT_PAYLOAD_MODULE_MAP" out/module-map.json
    elif [ -f facts.json ]; then cp "$FAKE_COPILOT_PAYLOAD_SKILL_META" out/skill-meta.json
    fi;;
```

Run → FAIL.

- [ ] **Step 2: Implementar**

`rag_skill/emit/skill.py` — assinatura e lockfile:

```python
def emit_skill(ds: DocSet, mm: ModuleMap, meta: SkillMeta, ws: Workspace, out_dir: Path,
               organize_info: dict | None = None) -> Path:
    ...
        "organize": organize_info or {"provider": "fallback"},
```

`rag_skill/cli.py` — em `build`, adicionar flags:

```python
    require_llm: bool = typer.Option(False, "--require-llm",
                                     help="Fail (exit 4) if the LLM provider is unavailable"),
    model: str = typer.Option(None, "--model", help="LLM model override"),
```

validação de conflito logo após a do nome:

```python
    if no_llm and require_llm:
        typer.secho("--no-llm and --require-llm are mutually exclusive", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
```

e substituir o bloco organize (após `normalize`):

```python
    mm = meta = None
    organize_info: dict = {"provider": "fallback", "reason": "--no-llm"}
    if not no_llm:
        from rag_skill.organize.organizer import OrganizeError, llm_module_map, llm_skill_meta
        from rag_skill.organize.provider import CopilotCLIProvider

        provider = CopilotCLIProvider(model=model)
        if not provider.available():
            if require_llm:
                typer.secho("error: --require-llm set but Copilot CLI is unavailable",
                            err=True, fg="red")
                raise typer.Exit(EXIT_USAGE)
            typer.secho("note: Copilot CLI unavailable — using deterministic fallback", fg="yellow")
            organize_info = {"provider": "fallback", "reason": "copilot unavailable"}
        else:
            try:
                mm = llm_module_map(provider, ds, ws)
                meta = llm_skill_meta(provider, ds, ws)
                organize_info = {"provider": provider.name, "model": model or "default"}
            except OrganizeError as exc:
                if require_llm:
                    typer.secho(f"error: LLM organize failed: {exc}", err=True, fg="red")
                    raise typer.Exit(EXIT_USAGE)
                typer.secho(f"note: LLM organize failed ({exc}) — using fallback", fg="yellow")
                mm = meta = None
                organize_info = {"provider": "fallback", "reason": str(exc)}

    from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta

    if mm is None:
        mm = fallback_module_map(ds)
    if meta is None:
        meta = fallback_skill_meta(ds, name)
    ws.report.organize = organize_info

    skill_dir = emit_skill(ds, mm, meta, ws, out, organize_info=organize_info)
```

(remover a nota antiga "LLM organize not available yet".)

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_build_llm_e2e.py -v` → PASS (4); `uv run pytest -q` → suíte TODA verde (os testes antigos usam `--no-llm` e continuam no fallback).

- [ ] **Step 4: Commit**

```bash
git add rag_skill/cli.py rag_skill/emit/skill.py tests/test_build_llm_e2e.py tests/conftest.py
git commit -m "feat: wire Copilot LLM organize into build with --require-llm and fallback"
```

---

## Self-Review (executado na escrita do plano)

1. **Cobertura da spec (escopo Plano 3):** §6.1 provider (CWD isolado, timeout, stdin, versão via available, só `out/<etapa>.json`, retries no organizer, `--require-llm`, artefatos em `llm/`, provider no lockfile/report) ✔; §6.2 chamadas 1–2 com schemas e validações (inclusive igualdade estrita de conjuntos e checagem semântica de auth; **sem** campo `name`) ✔; §6.4 mantida (montagem determinística usa `SkillMeta` igual) ✔; §4.3/§8.1 débitos: concorrência 4 ✔, build-report sempre ✔, OpenAPI via FetchSession ✔. Fora do plano (registrado): naming-review (opcional), checagem de faixa de versão do Copilot real (v1: `available()` só binário+auth implícita — nota para release checklist), `--secret-env-vars`.
2. **Placeholders:** nenhum; todo step tem código/comando completo.
3. **Consistência de tipos:** `fetch_page_markdown` nova assinatura (md, title, status) ajustada nos 2 call sites + testes da Task 5 do Plano 2 (feito na Task 1 deste plano); `FakeProvider` compartilhado entre testes 5→6 via import; `_run_stage(inputs)` cria subdirs (samples/); `emit_skill` com default preserva call sites do Plano 1; `Workspace.report` com default_factory não quebra construções existentes (`Workspace(root=...)`).
