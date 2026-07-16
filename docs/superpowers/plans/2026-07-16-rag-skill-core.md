# rag-skill — Plano 1: Núcleo Vertical (OpenAPI → Skill)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pipeline completo funcionando para o caso OpenAPI: `rag-skill build <spec.json|url> --name x-docs --no-llm` produz uma Agent Skill válida (SKILL.md + módulos + INDEX + lockfile) idêntica em formato às 4 skills artesanais.

**Architecture:** Fatia vertical dos 4 estágios da spec ([2026-07-16-rag-skill-design.md](../specs/2026-07-16-rag-skill-design.md)): adapter `openapi` (Ingest) → DocSet (Normalize) → organizador fallback determinístico (Organize, sem LLM) → emissor + validador (Emit). CLI Typer com comando `build`.

**Tech Stack:** Python 3.11+, Typer, Pydantic v2, httpx, jsonref, PyYAML, pytest.

**Roadmap dos planos** (este é o 1 de 5; cada um produz software testável):

| # | Plano | Entrega |
|---|-------|---------|
| **1** | **Núcleo vertical (este)** | OpenAPI local/URL → skill válida, `--no-llm` |
| 2 | Detecção + sites | cascata `detect`, adapters `llmstxt`/`platform`(Mintlify)/`crawl`, trafilatura/markitdown |
| 3 | Organize LLM | CopilotCLIProvider (workdir isolado, timeout, retries), chamadas module-map/skill-meta, `--require-llm` |
| 4 | PDF + Git | adapters `pdf` (Docling extra + fallback poppler), `gitrepo`, `localfiles`, build multi-fonte |
| 5 | Ciclo de vida | `update` incremental (propriedade de arquivos), `install`, adapters `browser` e `fis-codeconnect` |

## Global Constraints

- Python `>=3.11`; pacote `rag_skill`; CLI `rag-skill`.
- Nomes de adapter em kebab-case (`"openapi"`); módulos Python em snake_case.
- Skill gerada: prosa em **inglês**; front matter `name` = nome da pasta, `[a-z0-9-]`, ≤64 chars; `description` 1–1024 chars contendo “Use when”.
- Front matter de endpoint (contrato com as skills existentes): `module`, `summary`, `method`, `path`, `operationId`, `tag`, `deprecated`, `sourceUrl` (+ `sandboxUrl`/`prodUrl` se identificáveis) + aditivos `kind`, `contentHash`.
- Nome de arquivo de endpoint: `METHOD-<path-slug>.md`; slug: `/`→`-`, `{param}`→`param`, lowercase.
- Exit codes: 0 ok, 1 estrutural, 2 parcial (>10% docs falharam), 3 validação, 4 uso/config.
- 100% dos arquivos de conteúdo com `sourceUrl` no front matter **e** seção `## Source`.
- TDD: teste falhando antes de cada implementação; commit ao fim de cada task.
- Fallback determinístico marca a description com `<!-- TODO: refine description -->`.

---

### Task 1: Scaffolding do projeto

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `rag_skill/__init__.py`, `rag_skill/cli.py`, `tests/__init__.py`, `tests/test_cli.py`

**Interfaces:**
- Produces: app Typer importável (`from rag_skill.cli import app`); comando `rag-skill --help` funcional.

- [ ] **Step 1: Escrever arquivos de projeto**

`pyproject.toml`:

```toml
[project]
name = "rag-skill"
version = "0.1.0"
description = "Turn heterogeneous documentation (sites, OpenAPI, PDFs) into Agent Skills for GitHub Copilot and Claude Code"
requires-python = ">=3.11"
dependencies = [
    "typer>=0.12",
    "httpx>=0.27",
    "pydantic>=2.7",
    "jsonref>=1.1",
    "PyYAML>=6.0",
]

[dependency-groups]
dev = ["pytest>=8.0"]

[project.scripts]
rag-skill = "rag_skill.cli:app"

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["rag_skill"]
```

`.gitignore`:

```
__pycache__/
*.egg-info/
.venv/
.ragskill/
.pytest_cache/
```

`rag_skill/__init__.py`:

```python
__version__ = "0.1.0"
```

`rag_skill/cli.py`:

```python
import typer

app = typer.Typer(help="Turn documentation sources into Agent Skills.", no_args_is_help=True)


@app.callback()
def main() -> None:
    """rag-skill: documentation → Agent Skill."""


if __name__ == "__main__":
    app()
```

- [ ] **Step 2: Escrever teste smoke**

`tests/test_cli.py`:

```python
from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_help_runs():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Agent Skills" in result.output
```

- [ ] **Step 3: Instalar e rodar**

Run: `uv sync && uv run pytest tests/test_cli.py -v`
Expected: PASS (1 passed)

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml .gitignore rag_skill/ tests/ uv.lock
git commit -m "feat: scaffold rag-skill package with typer CLI"
```

---

### Task 2: Modelos base de adapter

**Files:**
- Create: `rag_skill/adapters/__init__.py`, `rag_skill/adapters/base.py`
- Test: `tests/test_base_models.py`

**Interfaces:**
- Produces (usadas por TODAS as tasks seguintes):
  - `Source(BaseModel)`: `id: str`, `location: str`, `adapter: str`, `options: dict[str, Any] = {}`
  - `RawDoc(BaseModel)`: `raw_type: Literal["openapi-operation","openapi-facts","html-page","pdf-section","md-file"]`, `source_id: str`, `source_url: str`, `content: dict[str, Any] | str`, `metadata: dict[str, Any] = {}`
  - `ProbeResult(BaseModel)`: `adapter: str`, `score: float` (0–1), `metadata: dict[str, Any] = {}`
  - `Workspace`: `root: Path`; propriedades `raw_dir`, `documents_dir`, `cache_dir` (criam o diretório on-demand)
  - `SourceAdapter(Protocol)`: `name: str`, `robots_policy: str`, `probe(source) -> ProbeResult`, `ingest(source, ws) -> list[RawDoc]`

- [ ] **Step 1: Teste falhando**

`tests/test_base_models.py`:

```python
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
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_base_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'rag_skill.adapters'`

- [ ] **Step 3: Implementar**

`rag_skill/adapters/__init__.py`: vazio.

`rag_skill/adapters/base.py`:

```python
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

RawType = Literal["openapi-operation", "openapi-facts", "html-page", "pdf-section", "md-file"]


class Source(BaseModel):
    id: str
    location: str
    adapter: str
    options: dict[str, Any] = Field(default_factory=dict)


class RawDoc(BaseModel):
    raw_type: RawType
    source_id: str
    source_url: str
    content: dict[str, Any] | str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProbeResult(BaseModel):
    adapter: str
    score: float = Field(ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)


@dataclass
class Workspace:
    root: Path

    def _dir(self, name: str) -> Path:
        d = self.root / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def raw_dir(self) -> Path:
        return self._dir("raw")

    @property
    def documents_dir(self) -> Path:
        return self._dir("documents")

    @property
    def cache_dir(self) -> Path:
        return self._dir("cache")


class SourceAdapter(Protocol):
    name: str
    robots_policy: str

    def probe(self, source: Source) -> ProbeResult: ...

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]: ...
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_base_models.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add rag_skill/adapters/ tests/test_base_models.py
git commit -m "feat: base adapter models (Source, RawDoc, ProbeResult, Workspace)"
```

---

### Task 3: Utilitários de slug e front matter

**Files:**
- Create: `rag_skill/textutil.py`
- Test: `tests/test_textutil.py`

**Interfaces:**
- Produces:
  - `slugify(text: str) -> str` — kebab-case `[a-z0-9-]`, sem hífens duplicados/nas pontas
  - `path_slug(path: str) -> str` — `/accounts/{account_id}` → `accounts-account-id`
  - `endpoint_filename(method: str, path: str, version_suffix: str | None = None) -> str` — `GET-accounts-account-id.md` / `...--v2.md`
  - `front_matter(fields: dict) -> str` — bloco YAML `---\n…\n---\n` na ordem de inserção; valores string com aspas quando contêm `:` ou iniciam char especial
  - `set_front_matter_field(text: str, key: str, value: str) -> str` — insere/substitui campo num doc markdown existente

- [ ] **Step 1: Teste falhando**

`tests/test_textutil.py`:

```python
from rag_skill.textutil import (
    endpoint_filename,
    front_matter,
    path_slug,
    set_front_matter_field,
    slugify,
)


def test_slugify():
    assert slugify("Account Programs") == "account-programs"
    assert slugify("  Café -- API!! ") == "cafe-api"


def test_path_slug():
    assert path_slug("/accounts/{account_id}/relationships") == "accounts-account-id-relationships"
    assert path_slug("/cob/{txid}") == "cob-txid"


def test_endpoint_filename():
    assert endpoint_filename("GET", "/accounts/{account_id}") == "GET-accounts-account-id.md"
    assert endpoint_filename("PUT", "/cob/{txid}", "v2") == "PUT-cob-txid--v2.md"


def test_front_matter_order_and_quoting():
    fm = front_matter({"module": "accounts", "summary": "Create: an account", "deprecated": False})
    assert fm.startswith("---\n")
    assert 'summary: "Create: an account"' in fm
    assert "deprecated: false" in fm
    lines = fm.strip().splitlines()
    assert lines[1].startswith("module:")  # ordem de inserção preservada


def test_set_front_matter_field_inserts_and_replaces():
    doc = "---\ntitle: X\n---\n\n# Body\n"
    out = set_front_matter_field(doc, "module", "accounts")
    assert "module: accounts" in out
    out2 = set_front_matter_field(out, "module", "cards")
    assert "module: cards" in out2 and "module: accounts" not in out2
    assert out2.count("---") == 2
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_textutil.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/textutil.py`:

```python
from __future__ import annotations

import re
import unicodedata


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9]+", "-", text.lower())
    return text.strip("-")


def path_slug(path: str) -> str:
    cleaned = re.sub(r"[{}]", "", path)
    return slugify(cleaned.replace("/", "-").replace("_", "-"))


def endpoint_filename(method: str, path: str, version_suffix: str | None = None) -> str:
    suffix = f"--{version_suffix}" if version_suffix else ""
    return f"{method.upper()}-{path_slug(path)}{suffix}.md"


def _fm_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return "null"
    s = str(value)
    if re.search(r"[:#\[\]{}'\"]|^\s|\s$", s):
        return '"' + s.replace('"', '\\"') + '"'
    return s


def front_matter(fields: dict) -> str:
    lines = [f"{k}: {_fm_value(v)}" for k, v in fields.items()]
    return "---\n" + "\n".join(lines) + "\n---\n"


def set_front_matter_field(text: str, key: str, value: str) -> str:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return front_matter({key: value}) + text
    block = m.group(1)
    line = f"{key}: {_fm_value(value)}"
    pattern = re.compile(rf"^{re.escape(key)}:.*$", re.M)
    block = pattern.sub(line, block) if pattern.search(block) else block + "\n" + line
    return f"---\n{block}\n---\n" + text[m.end():]
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_textutil.py -v`
Expected: PASS (5 passed)

- [ ] **Step 5: Commit**

```bash
git add rag_skill/textutil.py tests/test_textutil.py
git commit -m "feat: slug and front matter utilities"
```

---

### Task 4: DocSet — modelos, classificador de kind, unicidade de ids

**Files:**
- Create: `rag_skill/docset.py`
- Test: `tests/test_docset.py`

**Interfaces:**
- Consumes: `RawDoc`, `Source` (Task 2); `path_slug` (Task 3).
- Produces:
  - `DocumentMeta(BaseModel)`: `id: str`, `kind: Literal["endpoint","guide","concept"]`, `title: str`, `source_id: str`, `source_url: str`, `content_hash: str = ""`, opcionais `method`, `path`, `operation_id`, `tag`, `deprecated: bool = False`, `sandbox_url`, `prod_url`, `module: str | None`, `section: str | None`, `filename: str = ""`
  - `SourcePin(BaseModel)`: `id`, `kind: str`, `location`, `adapter`, `version: str | None`, `etag: str | None`, `commit: str | None`, `fetched_at: str`
  - `DocSet(BaseModel)`: `ragskill_version`, `name`, `created_at`, `sources: list[SourcePin]`, `facts: dict`, `documents: list[DocumentMeta]`
  - `classify_kind(raw: RawDoc) -> str` — tabela da spec §5.2 (openapi-operation→endpoint; pdf-section→concept; html-page/md-file→guide, com overrides por URL `/concepts/`|`/overview/` e `metadata["section_label"]` em {"concepts","core resources"})
  - `ensure_unique(docs: list[DocumentMeta]) -> list[DocumentMeta]` — desambigua `id`/`filename` em colisão: (1) sufixo `-<slug(tag)>`, (2) sufixo `-<source_id>`, (3) contador `-2`, `-3`… Nunca sobrescreve.
  - `sha256_text(text: str) -> str` — `"sha256:<hex>"`

- [ ] **Step 1: Teste falhando**

`tests/test_docset.py`:

```python
from rag_skill.adapters.base import RawDoc
from rag_skill.docset import DocumentMeta, classify_kind, ensure_unique, sha256_text


def _raw(raw_type, url="https://x.com/p", **meta):
    return RawDoc(raw_type=raw_type, source_id="s1", source_url=url, content="x", metadata=meta)


def test_classify_kind_table():
    assert classify_kind(_raw("openapi-operation")) == "endpoint"
    assert classify_kind(_raw("pdf-section")) == "concept"
    assert classify_kind(_raw("html-page")) == "guide"
    assert classify_kind(_raw("md-file")) == "guide"


def test_classify_kind_overrides():
    assert classify_kind(_raw("html-page", url="https://x.com/concepts/auth")) == "concept"
    assert classify_kind(_raw("html-page", url="https://x.com/overview/intro")) == "concept"
    assert classify_kind(_raw("md-file", section_label="Core resources")) == "concept"


def _meta(id_, tag=None, source_id="s1"):
    return DocumentMeta(
        id=id_, kind="endpoint", title=id_, source_id=source_id,
        source_url="https://x.com", tag=tag, filename=f"{id_}.md",
    )


def test_ensure_unique_by_tag_then_source_then_counter():
    docs = [_meta("GET-a", tag="Accounts"), _meta("GET-a", tag="Cards"),
            _meta("GET-a", tag="Cards", source_id="s2"), _meta("GET-a", tag="Cards", source_id="s2")]
    out = ensure_unique(docs)
    ids = [d.id for d in out]
    assert len(set(ids)) == 4
    assert ids[0] == "GET-a"                      # primeiro fica intacto
    assert ids[1] == "GET-a-cards"                # (1) tag
    assert ids[2] == "GET-a-cards-s2"             # (2) tag colide de novo → source_id
    assert ids[3] == "GET-a-cards-s2-2"           # (3) contador
    fnames = [d.filename for d in out]
    assert len(set(fnames)) == 4


def test_sha256_text():
    assert sha256_text("abc").startswith("sha256:")
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_docset.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/docset.py`:

```python
from __future__ import annotations

import hashlib
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from rag_skill.adapters.base import RawDoc
from rag_skill.textutil import slugify

Kind = Literal["endpoint", "guide", "concept"]

_CONCEPT_URL_MARKERS = ("/concepts/", "/overview/")
_CONCEPT_SECTIONS = {"concepts", "core resources"}


class DocumentMeta(BaseModel):
    id: str
    kind: Kind
    title: str
    source_id: str
    source_url: str
    content_hash: str = ""
    method: Optional[str] = None
    path: Optional[str] = None
    operation_id: Optional[str] = None
    tag: Optional[str] = None
    deprecated: bool = False
    sandbox_url: Optional[str] = None
    prod_url: Optional[str] = None
    module: Optional[str] = None
    section: Optional[str] = None
    filename: str = ""


class SourcePin(BaseModel):
    id: str
    kind: str
    location: str
    adapter: str
    version: Optional[str] = None
    etag: Optional[str] = None
    commit: Optional[str] = None
    fetched_at: str = ""


class DocSet(BaseModel):
    ragskill_version: str = "0.1.0"
    name: str
    created_at: str = ""
    sources: list[SourcePin] = Field(default_factory=list)
    facts: dict[str, Any] = Field(default_factory=dict)
    documents: list[DocumentMeta] = Field(default_factory=list)


def classify_kind(raw: RawDoc) -> Kind:
    if raw.raw_type == "openapi-operation":
        return "endpoint"
    if raw.raw_type == "pdf-section":
        return "concept"
    url = raw.source_url.lower()
    if any(m in url for m in _CONCEPT_URL_MARKERS):
        return "concept"
    if str(raw.metadata.get("section_label", "")).lower() in _CONCEPT_SECTIONS:
        return "concept"
    return "guide"


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _apply_suffix(doc: DocumentMeta, suffix: str) -> None:
    doc.id = f"{doc.id}-{suffix}"
    stem, dot, ext = doc.filename.rpartition(".")
    doc.filename = f"{stem}-{suffix}{dot}{ext}" if stem else f"{doc.filename}-{suffix}"


def ensure_unique(docs: list[DocumentMeta]) -> list[DocumentMeta]:
    seen: set[str] = set()
    for doc in docs:
        if doc.id in seen:
            if doc.tag and f"{doc.id}-{slugify(doc.tag)}" not in seen:
                _apply_suffix(doc, slugify(doc.tag))
            if doc.id in seen and f"{doc.id}-{doc.source_id}" not in seen:
                _apply_suffix(doc, doc.source_id)
            counter = 2
            while doc.id in seen:
                base_id, base_fn = doc.id, doc.filename
                _apply_suffix(doc, str(counter))
                if doc.id in seen:  # desfaz e tenta próximo contador
                    doc.id, doc.filename = base_id, base_fn
                counter += 1
        seen.add(doc.id)
    return docs
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_docset.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add rag_skill/docset.py tests/test_docset.py
git commit -m "feat: DocSet models, kind classifier, deterministic id uniqueness"
```

---

### Task 5: Fixture OpenAPI de teste

**Files:**
- Create: `tests/fixtures/mini_synctera.json`, `tests/conftest.py`

**Interfaces:**
- Produces: fixture pytest `mini_spec_path -> Path` usada nas Tasks 6–11. Spec OpenAPI 3.0.3 com 2 servers (sandbox+prod), bearerAuth, 2 tags, 4 operações (uma `deprecated`), schemas com `required`/`maxLength`/`enum`/`example`.

- [ ] **Step 1: Escrever a fixture**

`tests/fixtures/mini_synctera.json`:

```json
{
  "openapi": "3.0.3",
  "info": { "title": "Mini Synctera API", "version": "0.9.0" },
  "servers": [
    { "url": "https://api-sandbox.example.com/v0", "description": "Sandbox" },
    { "url": "https://api.example.com/v0", "description": "Production" }
  ],
  "components": {
    "securitySchemes": {
      "bearerAuth": { "type": "http", "scheme": "bearer", "bearerFormat": "api_key" }
    },
    "schemas": {
      "Account": {
        "type": "object",
        "required": ["account_type"],
        "properties": {
          "id": { "type": "string", "format": "uuid", "example": "f81d4fae-7dec-11d0-a765-00a0c91e6bf6" },
          "account_type": { "type": "string", "enum": ["CHECKING", "SAVINGS"] },
          "nickname": { "type": "string", "maxLength": 50 }
        }
      }
    }
  },
  "security": [{ "bearerAuth": [] }],
  "tags": [
    { "name": "Accounts" },
    { "name": "Cards" }
  ],
  "paths": {
    "/accounts": {
      "get": {
        "operationId": "listAccounts",
        "tags": ["Accounts"],
        "summary": "List accounts",
        "parameters": [
          { "name": "limit", "in": "query", "required": false,
            "schema": { "type": "integer", "default": 100 }, "description": "Page size" }
        ],
        "responses": { "200": { "description": "OK", "content": { "application/json": {
          "schema": { "type": "array", "items": { "$ref": "#/components/schemas/Account" } } } } } }
      },
      "post": {
        "operationId": "createAccount",
        "tags": ["Accounts"],
        "summary": "Create an account",
        "description": "Creates an account. Account holder must be ACCEPTED.",
        "parameters": [
          { "name": "Idempotency-Key", "in": "header", "required": false,
            "schema": { "type": "string" }, "description": "Retry-safe key" }
        ],
        "requestBody": { "required": true, "content": { "application/json": {
          "schema": { "$ref": "#/components/schemas/Account" } } } },
        "responses": {
          "201": { "description": "Created", "content": { "application/json": {
            "schema": { "$ref": "#/components/schemas/Account" } } } },
          "400": { "description": "Bad request" }
        }
      }
    },
    "/cards/{card_id}": {
      "get": {
        "operationId": "getCard",
        "tags": ["Cards"],
        "summary": "Get card",
        "parameters": [
          { "name": "card_id", "in": "path", "required": true,
            "schema": { "type": "string", "format": "uuid" }, "description": "Card id" }
        ],
        "responses": { "200": { "description": "OK" } }
      },
      "delete": {
        "operationId": "deleteCard",
        "tags": ["Cards"],
        "summary": "Delete card (legacy)",
        "deprecated": true,
        "parameters": [
          { "name": "card_id", "in": "path", "required": true,
            "schema": { "type": "string" }, "description": "Card id" }
        ],
        "responses": { "204": { "description": "Deleted" } }
      }
    }
  }
}
```

`tests/conftest.py`:

```python
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def mini_spec_path() -> Path:
    return FIXTURES / "mini_synctera.json"
```

- [ ] **Step 2: Validar que a fixture é JSON válido**

Run: `uv run python -c "import json,pathlib; json.loads(pathlib.Path('tests/fixtures/mini_synctera.json').read_text()); print('ok')"`
Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add tests/fixtures/ tests/conftest.py
git commit -m "test: mini OpenAPI fixture (2 tags, 4 ops, sandbox+prod, bearer)"
```

---

### Task 6: OpenAPIAdapter (probe + ingest)

**Files:**
- Create: `rag_skill/adapters/openapi.py`
- Test: `tests/test_openapi_adapter.py`

**Interfaces:**
- Consumes: Tasks 2, 3, 5.
- Produces:
  - `OpenAPIAdapter` com `name = "openapi"`, `robots_policy = "honor"`.
  - `probe(source) -> ProbeResult`: score 1.0 se spec parseável com ≥1 operação; 0.0 caso contrário; `metadata` = `{"title", "version", "operations": int, "servers": [str]}`.
  - `ingest(source, ws) -> list[RawDoc]`: salva o spec cru em `ws.raw_dir`; retorna 1 `RawDoc(raw_type="openapi-facts")` com `content={"servers","security_schemes","tags","info","version"}` + 1 `RawDoc(raw_type="openapi-operation")` por operação com `content={"method","path","operation"(resolvida, sem $ref),"servers","security_schemes"}`.
  - `source_url` de operação: `<location>#operation/<operationId>` (fallback `#<METHOD> <path>` sem operationId).
  - Aceita path local ou URL http(s) (via `httpx.get`, 30 s timeout); JSON ou YAML.

- [ ] **Step 1: Teste falhando**

`tests/test_openapi_adapter.py`:

```python
from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter


def _src(p: Path) -> Source:
    return Source(id="s1", location=str(p), adapter="openapi")


def test_probe_valid_spec(mini_spec_path):
    r = OpenAPIAdapter().probe(_src(mini_spec_path))
    assert r.score == 1.0
    assert r.metadata["operations"] == 4
    assert "https://api.example.com/v0" in r.metadata["servers"]


def test_probe_invalid(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_text('{"not": "openapi"}')
    assert OpenAPIAdapter().probe(_src(bad)).score == 0.0


def test_ingest_shapes(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(_src(mini_spec_path), ws)
    facts = [d for d in docs if d.raw_type == "openapi-facts"]
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    assert len(facts) == 1 and len(ops) == 4
    assert facts[0].content["security_schemes"]["bearerAuth"]["scheme"] == "bearer"
    create = next(o for o in ops if o.content["operation"]["operationId"] == "createAccount")
    assert create.content["method"] == "POST"
    # $ref resolvido: o schema do body tem as properties inline
    body_schema = create.content["operation"]["requestBody"]["content"]["application/json"]["schema"]
    assert "account_type" in body_schema["properties"]
    assert create.source_url.endswith("#operation/createAccount")
    assert (ws.raw_dir / "s1-openapi.json").exists()
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_openapi_adapter.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/adapters/openapi.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import jsonref
import yaml

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace

_HTTP_METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")


def _load_spec_text(location: str) -> str:
    if location.startswith(("http://", "https://")):
        resp = httpx.get(location, timeout=30.0, follow_redirects=True,
                         headers={"User-Agent": "rag-skill/0.1"})
        resp.raise_for_status()
        return resp.text
    return Path(location).read_text(encoding="utf-8")


def _parse_spec(text: str) -> dict[str, Any] | None:
    try:
        spec = json.loads(text)
    except json.JSONDecodeError:
        try:
            spec = yaml.safe_load(text)
        except yaml.YAMLError:
            return None
    if not isinstance(spec, dict) or not ("openapi" in spec or "swagger" in spec):
        return None
    if not isinstance(spec.get("paths"), dict):
        return None
    return spec


def _count_operations(spec: dict) -> int:
    return sum(
        1
        for item in spec["paths"].values()
        if isinstance(item, dict)
        for m in item
        if m in _HTTP_METHODS
    )


class OpenAPIAdapter:
    name = "openapi"
    robots_policy = "honor"

    def probe(self, source: Source) -> ProbeResult:
        try:
            spec = _parse_spec(_load_spec_text(source.location))
        except (OSError, httpx.HTTPError):
            spec = None
        if spec is None or _count_operations(spec) == 0:
            return ProbeResult(adapter=self.name, score=0.0)
        info = spec.get("info", {})
        return ProbeResult(
            adapter=self.name,
            score=1.0,
            metadata={
                "title": info.get("title", ""),
                "version": str(info.get("version", "")),
                "operations": _count_operations(spec),
                "servers": [s.get("url", "") for s in spec.get("servers", [])],
            },
        )

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        text = _load_spec_text(source.location)
        (ws.raw_dir / f"{source.id}-openapi.json").write_text(text, encoding="utf-8")
        spec = _parse_spec(text)
        if spec is None:
            raise ValueError(f"not a parseable OpenAPI spec: {source.location}")
        resolved: dict = jsonref.replace_refs(spec, lazy_load=False)

        servers = resolved.get("servers", [])
        schemes = resolved.get("components", {}).get("securitySchemes", {})
        docs: list[RawDoc] = [
            RawDoc(
                raw_type="openapi-facts",
                source_id=source.id,
                source_url=source.location,
                content={
                    "info": resolved.get("info", {}),
                    "version": str(resolved.get("info", {}).get("version", "")),
                    "servers": servers,
                    "security_schemes": schemes,
                    "tags": resolved.get("tags", []),
                },
            )
        ]
        for path, item in resolved["paths"].items():
            if not isinstance(item, dict):
                continue
            for method, op in item.items():
                if method not in _HTTP_METHODS or not isinstance(op, dict):
                    continue
                op_id = op.get("operationId")
                anchor = f"#operation/{op_id}" if op_id else f"#{method.upper()} {path}"
                docs.append(
                    RawDoc(
                        raw_type="openapi-operation",
                        source_id=source.id,
                        source_url=f"{source.location}{anchor}",
                        content={
                            "method": method.upper(),
                            "path": path,
                            "operation": op,
                            "servers": servers,
                            "security_schemes": schemes,
                        },
                    )
                )
        return docs
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_openapi_adapter.py -v`
Expected: PASS (3 passed)

Nota: `jsonref.replace_refs` retorna proxies lazy por padrão; `lazy_load=False` materializa (necessário para serializar depois).

- [ ] **Step 5: Commit**

```bash
git add rag_skill/adapters/openapi.py tests/test_openapi_adapter.py
git commit -m "feat: OpenAPI adapter (probe + ingest with \$ref resolution)"
```

---

### Task 7: Renderer de endpoint

**Files:**
- Create: `rag_skill/render/__init__.py`, `rag_skill/render/openapi_md.py`
- Test: `tests/test_render_endpoint.py`

**Interfaces:**
- Consumes: `front_matter` (Task 3); `DocumentMeta` (Task 4); shape do `RawDoc` de operação (Task 6).
- Produces:
  - `example_from_schema(schema: dict) -> Any` — precedência: `example` > `default` > `enum[0]` > por tipo (`string`→`"string"` ou format-aware `"2026-01-01"`/uuid fixo, `integer`→`0`, `number`→`0`, `boolean`→`true`, `array`→`[item]`, `object`→dict das properties). Recursão máx. 8 níveis (contra ciclos).
  - `params_table(params: list[dict]) -> str` — tabela md `| Name | Required | Type | Constraints | Description | Example |`; constraints = junção de `maxLength`/`minLength`/`pattern`/`enum`/`format`/`default` presentes.
  - `auth_section(security_schemes: dict) -> str` — texto para bearer/apiKey/oauth2/http-basic; “No authentication documented.” se vazio.
  - `render_endpoint(meta: DocumentMeta, op_content: dict) -> str` — arquivo completo: front matter (ordem: `module`(se houver), `tag`, `method`, `path`, `operationId`, `summary`, `deprecated`, `kind`, `sourceUrl`, `sandboxUrl`/`prodUrl` se houver, `contentHash` vazio — preenchido no normalize) + corpo nas seções da spec §5.3.
  - `classify_servers(servers: list[dict]) -> tuple[str | None, str | None]` — (sandbox_url, prod_url): sandbox = primeiro server com “sandbox”/“test” em url ou description (case-insensitive); prod = primeiro sem.

- [ ] **Step 1: Teste falhando**

`tests/test_render_endpoint.py`:

```python
import json

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.docset import DocumentMeta
from rag_skill.render.openapi_md import (
    classify_servers,
    example_from_schema,
    render_endpoint,
)


def test_example_from_schema_precedence():
    assert example_from_schema({"type": "string", "example": "abc"}) == "abc"
    assert example_from_schema({"type": "integer", "default": 100}) == 100
    assert example_from_schema({"type": "string", "enum": ["A", "B"]}) == "A"
    obj = example_from_schema({"type": "object", "properties": {"n": {"type": "integer"}}})
    assert obj == {"n": 0}


def test_classify_servers():
    sandbox, prod = classify_servers([
        {"url": "https://api-sandbox.example.com/v0", "description": "Sandbox"},
        {"url": "https://api.example.com/v0", "description": "Production"},
    ])
    assert "sandbox" in sandbox and prod == "https://api.example.com/v0"


def _create_account_op(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(
        Source(id="s1", location=str(mini_spec_path), adapter="openapi"), ws)
    return next(d for d in docs
                if d.raw_type == "openapi-operation"
                and d.content["operation"].get("operationId") == "createAccount")


def test_render_endpoint_sections(mini_spec_path, tmp_path):
    raw = _create_account_op(mini_spec_path, tmp_path)
    meta = DocumentMeta(
        id="POST-accounts", kind="endpoint", title="Create an account",
        source_id="s1", source_url=raw.source_url, method="POST", path="/accounts",
        operation_id="createAccount", tag="Accounts", filename="POST-accounts.md",
    )
    text = render_endpoint(meta, raw.content)
    assert text.startswith("---\n")
    for field in ("method: POST", 'path: "/accounts"', "operationId: createAccount",
                  "kind: endpoint", "sourceUrl:", "sandboxUrl:", "prodUrl:"):
        assert field in text, field
    for section in ("# `POST` `/accounts`", "## Description", "## Source", "## Endpoint",
                    "## Authentication", "## Headers", "## Request Body",
                    "## Responses", "## cURL Example"):
        assert section in text, section
    assert "Bearer" in text                      # auth derivada do scheme
    assert "`account_type`" in text              # field reference do body
    assert "CHECKING" in text                    # enum no exemplo/constraints
    assert "curl -X POST" in text
    assert "https://api-sandbox.example.com/v0/accounts" in text


def test_render_query_params(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    docs = OpenAPIAdapter().ingest(
        Source(id="s1", location=str(mini_spec_path), adapter="openapi"), ws)
    raw = next(d for d in docs if d.raw_type == "openapi-operation"
               and d.content["operation"].get("operationId") == "listAccounts")
    meta = DocumentMeta(id="GET-accounts", kind="endpoint", title="List accounts",
                        source_id="s1", source_url=raw.source_url, method="GET",
                        path="/accounts", operation_id="listAccounts", tag="Accounts",
                        filename="GET-accounts.md")
    text = render_endpoint(meta, raw.content)
    assert "## Query Parameters" in text
    assert "`limit`" in text and "default: 100" in text
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_render_endpoint.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/render/__init__.py`: vazio.

`rag_skill/render/openapi_md.py`:

```python
from __future__ import annotations

import json
from typing import Any

from rag_skill.docset import DocumentMeta
from rag_skill.textutil import front_matter

_FORMAT_EXAMPLES = {
    "uuid": "f81d4fae-7dec-11d0-a765-00a0c91e6bf6",
    "date": "2026-01-01",
    "date-time": "2026-01-01T00:00:00Z",
    "email": "user@example.com",
}


def example_from_schema(schema: dict | None, depth: int = 0) -> Any:
    if not isinstance(schema, dict) or depth > 8:
        return None
    if "example" in schema:
        return schema["example"]
    if "default" in schema:
        return schema["default"]
    if schema.get("enum"):
        return schema["enum"][0]
    t = schema.get("type")
    if t == "object" or "properties" in schema:
        return {k: example_from_schema(v, depth + 1)
                for k, v in schema.get("properties", {}).items()}
    if t == "array":
        return [example_from_schema(schema.get("items", {}), depth + 1)]
    if t == "integer" or t == "number":
        return 0
    if t == "boolean":
        return True
    return _FORMAT_EXAMPLES.get(schema.get("format", ""), "string")


def _constraints(schema: dict | None) -> str:
    if not isinstance(schema, dict):
        return ""
    parts = []
    for key in ("format", "pattern", "maxLength", "minLength", "minimum", "maximum", "default"):
        if key in schema:
            parts.append(f"{key}: {schema[key]}")
    if schema.get("enum"):
        parts.append("enum: " + ", ".join(map(str, schema["enum"])))
    return "; ".join(parts)


def params_table(params: list[dict]) -> str:
    header = ("| Name | Required | Type | Constraints | Description | Example |\n"
              "|------|----------|------|-------------|-------------|---------|\n")
    rows = []
    for p in params:
        schema = p.get("schema", {})
        example = p.get("example", example_from_schema(schema))
        rows.append(
            f"| `{p.get('name', '')}` | {'yes' if p.get('required') else ''} "
            f"| `{schema.get('type', '')}` | {_constraints(schema)} "
            f"| {str(p.get('description', '')).replace(chr(10), ' ')} | `{example}` |"
        )
    return header + "\n".join(rows) + "\n"


def auth_section(schemes: dict) -> str:
    if not schemes:
        return "No authentication documented.\n"
    lines = []
    for name, s in schemes.items():
        stype, scheme = s.get("type"), s.get("scheme", "")
        if stype == "http" and scheme == "bearer":
            fmt = s.get("bearerFormat", "token")
            lines.append(f"Bearer token — send `Authorization: Bearer <{fmt.upper()}>` (scheme `{name}`).")
        elif stype == "apiKey":
            lines.append(f"API key — send `{s.get('name')}` in {s.get('in')} (scheme `{name}`).")
        elif stype == "oauth2":
            lines.append(f"OAuth 2.0 (scheme `{name}`) — see flows in the source spec.")
        else:
            lines.append(f"Scheme `{name}` ({stype} {scheme}).".strip())
    return "\n".join(lines) + "\n"


def classify_servers(servers: list[dict]) -> tuple[str | None, str | None]:
    sandbox = prod = None
    for s in servers:
        blob = (s.get("url", "") + " " + s.get("description", "")).lower()
        if ("sandbox" in blob or "test" in blob) and sandbox is None:
            sandbox = s.get("url")
        elif prod is None:
            prod = s.get("url")
    return sandbox, prod


def _field_reference(schema: dict, prefix: str = "") -> list[str]:
    rows = []
    required = set(schema.get("required", []))
    for name, sub in schema.get("properties", {}).items():
        rows.append(
            f"| `{prefix}{name}` | {'yes' if name in required else ''} "
            f"| `{sub.get('type', 'object')}` | {_constraints(sub)} "
            f"| {str(sub.get('description', '')).replace(chr(10), ' ')} |"
        )
        if sub.get("type") == "object" or "properties" in sub:
            rows.extend(_field_reference(sub, prefix=f"{prefix}{name}."))
    return rows


def _body_sections(op: dict) -> str:
    rb = op.get("requestBody")
    if not rb:
        return ""
    out = ["## Request Body", ""]
    if rb.get("required"):
        out += ["**Required.**", ""]
    for ctype, media in rb.get("content", {}).items():
        schema = media.get("schema", {})
        out += [f"**Content-Type:** `{ctype}`", "",
                "```json", json.dumps(example_from_schema(schema), indent=2, ensure_ascii=False), "```", ""]
        rows = _field_reference(schema)
        if rows:
            out += ["### Field reference", "",
                    "| Field | Required | Type | Constraints | Description |",
                    "|-------|----------|------|-------------|-------------|",
                    *rows, ""]
        break  # primeiro content-type é o canônico
    return "\n".join(out) + "\n"


def _responses_section(op: dict) -> str:
    out = ["## Responses", ""]
    for status, resp in op.get("responses", {}).items():
        out.append(f"### `{status}` — {resp.get('description', '')}")
        for _, media in resp.get("content", {}).items():
            out += ["", "```json",
                    json.dumps(example_from_schema(media.get("schema", {})), indent=2, ensure_ascii=False),
                    "```"]
            break
        out.append("")
    return "\n".join(out) + "\n"


def _curl_example(meta: DocumentMeta, op: dict, base_url: str | None, schemes: dict) -> str:
    url = f"{base_url or 'https://<base-url>'}{meta.path}"
    lines = [f"curl -X {meta.method} \\", f"  '{url}' \\"]
    if schemes:
        lines.append("  -H 'Authorization: Bearer <API_KEY>' \\")
    if op.get("requestBody"):
        media = next(iter(op["requestBody"].get("content", {}).values()), {})
        body = json.dumps(example_from_schema(media.get("schema", {})), ensure_ascii=False)
        lines += ["  -H 'Content-Type: application/json' \\", f"  -d '{body}'"]
    else:
        lines[-1] = lines[-1].rstrip(" \\")
    return "## cURL Example\n\n```bash\n" + "\n".join(lines) + "\n```\n"


def render_endpoint(meta: DocumentMeta, op_content: dict) -> str:
    op = op_content["operation"]
    sandbox, prod = classify_servers(op_content.get("servers", []))
    meta.sandbox_url = f"{sandbox}{meta.path}" if sandbox else None
    meta.prod_url = f"{prod}{meta.path}" if prod else None

    fm: dict = {}
    if meta.module:
        fm["module"] = meta.module
    fm.update({"tag": meta.tag or "", "method": meta.method, "path": meta.path,
               "operationId": meta.operation_id or "", "summary": meta.title,
               "deprecated": meta.deprecated, "kind": meta.kind, "sourceUrl": meta.source_url})
    if meta.sandbox_url:
        fm["sandboxUrl"] = meta.sandbox_url
    if meta.prod_url:
        fm["prodUrl"] = meta.prod_url
    fm["contentHash"] = meta.content_hash

    parts = [front_matter(fm), f"\n# `{meta.method}` `{meta.path}`\n", f"\n> {meta.title}\n"]
    parts.append(f"\n**Tag:** `{meta.tag}` · **operationId:** `{meta.operation_id}`\n")
    if meta.deprecated:
        parts.append("\n> ⚠️ **DEPRECATED** — prefer the current equivalent.\n")
    if op.get("description"):
        parts.append(f"\n## Description\n\n{op['description']}\n")
    parts.append(f"\n## Source\n\n- **Official documentation:** [{meta.source_url}]({meta.source_url})\n")

    endpoint_lines = []
    if meta.sandbox_url:
        endpoint_lines += ["# Sandbox", f"{meta.method} {meta.sandbox_url}"]
    if meta.prod_url:
        endpoint_lines += ["# Production", f"{meta.method} {meta.prod_url}"]
    if not endpoint_lines:
        endpoint_lines = [f"{meta.method} {meta.path}"]
    parts.append("\n## Endpoint\n\n```http\n" + "\n".join(endpoint_lines) + "\n```\n")

    schemes = op_content.get("security_schemes", {})
    parts.append("\n## Authentication\n\n" + auth_section(schemes))

    params = op.get("parameters", [])
    for section, where in (("Headers", "header"), ("Path Parameters", "path"),
                           ("Query Parameters", "query")):
        group = [p for p in params if p.get("in") == where]
        if group:
            parts.append(f"\n## {section}\n\n" + params_table(group))

    body = _body_sections(op)
    if body:
        parts.append("\n" + body)
    parts.append("\n" + _responses_section(op))
    parts.append("\n" + _curl_example(meta, op, meta.sandbox_url and (meta.sandbox_url[: -len(meta.path)] or None) or None, schemes))
    return "".join(parts)
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_render_endpoint.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add rag_skill/render/ tests/test_render_endpoint.py
git commit -m "feat: deterministic endpoint markdown renderer (spec §5.3 template)"
```

---

### Task 8: Estágio Normalize

**Files:**
- Create: `rag_skill/normalize.py`
- Test: `tests/test_normalize.py`

**Interfaces:**
- Consumes: Tasks 2–7.
- Produces:
  - `normalize(raw_docs: list[RawDoc], sources: list[Source], name: str, ws: Workspace) -> DocSet`
  - Comportamento: para cada RawDoc de operação → `DocumentMeta` (kind via `classify_kind`, id = stem do `endpoint_filename`, title = summary ou `METHOD path`) e render via `render_endpoint`; para `md-file`/`html-page` (string content) → doc de guia com `## Source` **injetado** ao final se ausente; `ensure_unique` antes de escrever; `content_hash` calculado sobre o corpo **sem** a linha `contentHash` e gravado via `set_front_matter_field`; grava `documents/<id>.md` e `docset.json` (facts agregados dos `openapi-facts`: `authSchemes` com `sourceId`, `servers` com `sourceId`, `apiVersions`, `counts` por kind).

- [ ] **Step 1: Teste falhando**

`tests/test_normalize.py`:

```python
import json

from rag_skill.adapters.base import RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.normalize import normalize


def _ingest(mini_spec_path, ws):
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    return OpenAPIAdapter().ingest(src, ws), src


def test_normalize_openapi(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    raw, src = _ingest(mini_spec_path, ws)
    ds = normalize(raw, [src], name="mini-docs", ws=ws)

    assert ds.name == "mini-docs"
    assert ds.facts["counts"] == {"endpoint": 4, "guide": 0, "concept": 0}
    assert ds.facts["authSchemes"][0]["type"] == "http"
    assert len(ds.documents) == 4
    ids = {d.id for d in ds.documents}
    assert "POST-accounts" in ids and "DELETE-cards-card-id" in ids

    f = ws.documents_dir / "POST-accounts.md"
    text = f.read_text()
    assert "contentHash: sha256:" in text
    assert "## Source" in text

    manifest = json.loads((ws.root / "docset.json").read_text())
    assert len(manifest["documents"]) == 4


def test_normalize_injects_source_section_in_guides(tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    raw = [RawDoc(raw_type="md-file", source_id="s1",
                  source_url="https://x.com/guide", content="# My Guide\n\nBody.\n",
                  metadata={"title": "My Guide"})]
    src = Source(id="s1", location="local", adapter="localfiles")
    ds = normalize(raw, [src], name="g", ws=ws)
    text = (ws.documents_dir / f"{ds.documents[0].id}.md").read_text()
    assert "## Source" in text and "https://x.com/guide" in text
    assert ds.documents[0].kind == "guide"


def test_normalize_deduplicates_ids(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    raw, src = _ingest(mini_spec_path, ws)
    dupes = raw + [r for r in raw if r.raw_type == "openapi-operation"][:1]
    ds = normalize(dupes, [src], name="d", ws=ws)
    ids = [d.id for d in ds.documents]
    assert len(ids) == len(set(ids)) == 5
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_normalize.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/normalize.py`:

```python
from __future__ import annotations

import datetime as dt
import json

from rag_skill.adapters.base import RawDoc, Source, Workspace
from rag_skill.docset import (
    DocSet,
    DocumentMeta,
    SourcePin,
    classify_kind,
    ensure_unique,
    sha256_text,
)
from rag_skill.render.openapi_md import render_endpoint
from rag_skill.textutil import endpoint_filename, set_front_matter_field, slugify


def _endpoint_meta(raw: RawDoc) -> DocumentMeta:
    op = raw.content["operation"]
    method, path = raw.content["method"], raw.content["path"]
    fname = endpoint_filename(method, path)
    return DocumentMeta(
        id=fname.removesuffix(".md"),
        kind="endpoint",
        title=op.get("summary") or f"{method} {path}",
        source_id=raw.source_id,
        source_url=raw.source_url,
        method=method,
        path=path,
        operation_id=op.get("operationId"),
        tag=(op.get("tags") or [None])[0],
        deprecated=bool(op.get("deprecated")),
        section=raw.metadata.get("section"),
        filename=fname,
    )


def _guide_meta(raw: RawDoc) -> DocumentMeta:
    title = raw.metadata.get("title") or raw.source_url.rstrip("/").rsplit("/", 1)[-1]
    slug = slugify(title) or "untitled"
    return DocumentMeta(
        id=slug, kind=classify_kind(raw), title=title,
        source_id=raw.source_id, source_url=raw.source_url,
        section=raw.metadata.get("section"), filename=f"{slug}.md",
    )


def _guide_body(raw: RawDoc, meta: DocumentMeta) -> str:
    from rag_skill.textutil import front_matter

    body = raw.content if isinstance(raw.content, str) else str(raw.content)
    if "## Source" not in body:
        body += f"\n\n## Source\n\n- [{meta.source_url}]({meta.source_url})\n"
    fm = front_matter({"title": meta.title, "kind": meta.kind,
                       "sourceUrl": meta.source_url, "contentHash": ""})
    return fm + "\n" + body


def normalize(raw_docs: list[RawDoc], sources: list[Source], name: str, ws: Workspace) -> DocSet:
    facts: dict = {"authSchemes": [], "servers": [], "apiVersions": [], "counts": {}}
    metas: list[DocumentMeta] = []
    bodies: dict[int, RawDoc] = {}

    for raw in raw_docs:
        if raw.raw_type == "openapi-facts":
            for sname, scheme in raw.content.get("security_schemes", {}).items():
                facts["authSchemes"].append({**scheme, "name": sname, "sourceId": raw.source_id})
            for server in raw.content.get("servers", []):
                facts["servers"].append({**server, "sourceId": raw.source_id})
            if raw.content.get("version"):
                facts["apiVersions"].append(raw.content["version"])
            continue
        meta = _endpoint_meta(raw) if raw.raw_type == "openapi-operation" else _guide_meta(raw)
        bodies[len(metas)] = raw
        metas.append(meta)

    ensure_unique(metas)

    for i, meta in enumerate(metas):
        raw = bodies[i]
        if meta.kind == "endpoint":
            text = render_endpoint(meta, raw.content)
        else:
            text = _guide_body(raw, meta)
        meta.content_hash = sha256_text(text)
        text = set_front_matter_field(text, "contentHash", meta.content_hash)
        (ws.documents_dir / meta.filename).write_text(text, encoding="utf-8")

    counts = {"endpoint": 0, "guide": 0, "concept": 0}
    for m in metas:
        counts[m.kind] += 1
    facts["counts"] = counts

    now = dt.datetime.now(dt.timezone.utc).isoformat()
    ds = DocSet(
        name=name,
        created_at=now,
        sources=[SourcePin(id=s.id, kind=s.adapter, location=s.location,
                           adapter=s.adapter, fetched_at=now) for s in sources],
        facts=facts,
        documents=metas,
    )
    (ws.root / "docset.json").write_text(ds.model_dump_json(indent=2), encoding="utf-8")
    return ds
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_normalize.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Rodar suíte inteira**

Run: `uv run pytest -q`
Expected: todos passam

- [ ] **Step 6: Commit**

```bash
git add rag_skill/normalize.py tests/test_normalize.py
git commit -m "feat: normalize stage (RawDoc -> DocSet + rendered documents)"
```

---

### Task 9: Organize fallback (module-map + skill-meta determinísticos)

**Files:**
- Create: `rag_skill/organize/__init__.py`, `rag_skill/organize/fallback.py`
- Test: `tests/test_fallback.py`

**Interfaces:**
- Consumes: `DocSet`, `DocumentMeta` (Task 4).
- Produces:
  - `Module(BaseModel)`: `slug: str`, `title: str`, `description: str = ""`
  - `ModuleMap(BaseModel)`: `modules: list[Module]`, `assignments: dict[str, str]` (docId→slug)
  - `SkillMeta(BaseModel)`: `description: str`, `overview_md: str`, `auth_md: str`, `rules: list[str]`, `anti_patterns: list[str]`
  - `fallback_module_map(ds: DocSet) -> ModuleMap` — endpoints agrupados por `slugify(tag)` (sem tag → `misc`); guides/concepts: por `section` se houver, senão módulo `guides`. Colisão de slug entre fontes distintas → prefixo `-<sourceId>` no slug posterior.
  - `fallback_skill_meta(ds: DocSet, name: str) -> SkillMeta` — description genérica em inglês contendo “Use when” + nome + contagens + `<!-- TODO: refine description -->`; `auth_md` derivado de `facts.authSchemes`; `rules`/`anti_patterns` default fixos (fidelidade a sourceUrl, não inventar campos).

- [ ] **Step 1: Teste falhando**

`tests/test_fallback.py`:

```python
from rag_skill.docset import DocSet, DocumentMeta
from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta


def _ep(id_, tag, source_id="s1"):
    return DocumentMeta(id=id_, kind="endpoint", title=id_, source_id=source_id,
                        source_url="https://x", tag=tag, filename=f"{id_}.md")


def _guide(id_, section=None):
    return DocumentMeta(id=id_, kind="guide", title=id_, source_id="s1",
                        source_url="https://x", section=section, filename=f"{id_}.md")


def test_module_map_by_tag_and_section():
    ds = DocSet(name="t", documents=[
        _ep("GET-a", "Accounts"), _ep("POST-a", "Accounts"), _ep("GET-c", "Cards"),
        _guide("intro"), _guide("pix-rules", section="anexo-iv"),
    ])
    mm = fallback_module_map(ds)
    slugs = {m.slug for m in mm.modules}
    assert slugs == {"accounts", "cards", "guides", "anexo-iv"}
    assert mm.assignments["GET-a"] == "accounts"
    assert mm.assignments["pix-rules"] == "anexo-iv"
    assert set(mm.assignments) == {d.id for d in ds.documents}  # todos atribuídos


def test_module_slug_collision_across_sources():
    ds = DocSet(name="t", documents=[_ep("GET-a", "Intro"), _ep("GET-b", "Intro", source_id="s2")])
    mm = fallback_module_map(ds)
    assert len({m.slug for m in mm.modules}) == 2


def test_skill_meta_fallback():
    ds = DocSet(name="t", facts={
        "authSchemes": [{"type": "http", "scheme": "bearer", "name": "bearerAuth", "sourceId": "s1"}],
        "counts": {"endpoint": 3, "guide": 1, "concept": 0}, "servers": [], "apiVersions": []},
        documents=[])
    meta = fallback_skill_meta(ds, "mini-docs")
    assert "Use when" in meta.description
    assert "<!-- TODO: refine description -->" in meta.description
    assert len(meta.description) <= 1024
    assert "Bearer" in meta.auth_md or "bearer" in meta.auth_md
    assert meta.rules and meta.anti_patterns
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_fallback.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/organize/__init__.py`: vazio.

`rag_skill/organize/fallback.py`:

```python
from __future__ import annotations

from pydantic import BaseModel, Field

from rag_skill.docset import DocSet
from rag_skill.render.openapi_md import auth_section
from rag_skill.textutil import slugify

DEFAULT_RULES = [
    "Copy field names, types and constraints exactly from the endpoint files; never rename or invent fields.",
    "Always return the canonical `sourceUrl` from the file's front matter when asked where information came from.",
    "Parameterize the base URL per environment; never hardcode production in examples or tests.",
]

DEFAULT_ANTI_PATTERNS = [
    "Do not invent endpoints or fields that are not listed in INDEX.md.",
    "Do not fabricate documentation URLs — use the exact `sourceUrl` of each file.",
    "Do not use deprecated endpoints without an explicit reason.",
]


class Module(BaseModel):
    slug: str
    title: str
    description: str = ""


class ModuleMap(BaseModel):
    modules: list[Module] = Field(default_factory=list)
    assignments: dict[str, str] = Field(default_factory=dict)


class SkillMeta(BaseModel):
    description: str
    overview_md: str
    auth_md: str
    rules: list[str] = Field(default_factory=list)
    anti_patterns: list[str] = Field(default_factory=list)


def fallback_module_map(ds: DocSet) -> ModuleMap:
    mm = ModuleMap()
    slug_owner: dict[str, str] = {}  # slug -> source_id que o criou

    def add(slug: str, title: str, source_id: str) -> str:
        if slug in slug_owner and slug_owner[slug] != source_id:
            slug = f"{slug}-{source_id}"
        if slug not in slug_owner:
            slug_owner[slug] = source_id
            mm.modules.append(Module(slug=slug, title=title))
        return slug

    for doc in ds.documents:
        if doc.kind == "endpoint":
            base = slugify(doc.tag) if doc.tag else "misc"
            slug = add(base, doc.tag or "Misc", doc.source_id)
        elif doc.section:
            slug = add(slugify(doc.section), doc.section, doc.source_id)
        else:
            slug = add("guides", "Guides", doc.source_id)
        mm.assignments[doc.id] = slug
    return mm


def fallback_skill_meta(ds: DocSet, name: str) -> SkillMeta:
    counts = ds.facts.get("counts", {})
    total = sum(counts.values())
    schemes = {s.get("name", ""): s for s in ds.facts.get("authSchemes", [])}
    description = (
        f"Use when integrating with the API documented in this skill ({name}). "
        f"Read the markdown files in this folder ({total} documents: "
        f"{counts.get('endpoint', 0)} endpoints, {counts.get('guide', 0)} guides, "
        f"{counts.get('concept', 0)} concepts) to extract schemas, generate clients and "
        f"explain flows faithfully to the source documentation. "
        f"Always return the canonical sourceUrl. <!-- TODO: refine description -->"
    )[:1024]
    overview = (
        f"Faithful mirror of the source documentation, generated by rag-skill. "
        f"{total} documents organized in modules. Use it to answer questions and "
        f"generate integration code that is faithful to the contract."
    )
    return SkillMeta(
        description=description,
        overview_md=overview,
        auth_md=auth_section(schemes),
        rules=list(DEFAULT_RULES),
        anti_patterns=list(DEFAULT_ANTI_PATTERNS),
    )
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_fallback.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add rag_skill/organize/ tests/test_fallback.py
git commit -m "feat: deterministic fallback organizer (module map + skill meta)"
```

---

### Task 10: Emit — montagem da skill + lockfile

**Files:**
- Create: `rag_skill/emit/__init__.py`, `rag_skill/emit/skill.py`
- Test: `tests/test_emit.py`

**Interfaces:**
- Consumes: `DocSet` (Task 4), `ModuleMap`/`SkillMeta` (Task 9), `Workspace` (Task 2), `set_front_matter_field`/`front_matter` (Task 3).
- Produces:
  - `emit_skill(ds: DocSet, mm: ModuleMap, meta: SkillMeta, ws: Workspace, out_dir: Path) -> Path` — retorna o diretório da skill. Escreve:
    - `SKILL.md`: front matter `name` (= ds.name) + `description` (meta.description); corpo na ordem §6.4 (overview → “Rule #1: always return the sourceUrl” hardcoded → `## Authentication` → tabela de servers por fonte → tabela de módulos → “How to navigate” hardcoded → “Code generation (faithful-first)” com `rules` → “Anti-patterns” com `anti_patterns` → “Regeneration” apontando `ragskill.lock.json`).
    - Documentos copiados de `ws.documents_dir` para `<module>/<filename>` (endpoints) ou `<module>/guides/<filename>` (guides/concepts), com `module:` inserido via `set_front_matter_field`.
    - `<module>/README.md`: título + tabela de endpoints (`| Method | Path | Summary | Doc | Source |`, agrupada por tag) + lista de guias.
    - `INDEX.md`: tabela de endpoints (`| Module | Tag | Method | Path | operationId | Summary | File | Source |`) e/ou tabela de conteúdo (`| Module | Title | File | Source |`) — as duas quando misto.
    - `README.md`: TOC de módulos com contagens. `REGENERATE.md`: 3 linhas (gerado por rag-skill; comando `rag-skill update <dir>`; fontes).
    - `ragskill.lock.json`: `{ragskillVersion, name, generatedAt, sources: [pins], organize: {provider: "fallback"}, moduleMap, files: {relpath: sha256}}` — hash de TODOS os arquivos emitidos.

- [ ] **Step 1: Teste falhando**

`tests/test_emit.py`:

```python
import json

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.docset import sha256_text
from rag_skill.emit.skill import emit_skill
from rag_skill.normalize import normalize
from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta


def _build(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    raw = OpenAPIAdapter().ingest(src, ws)
    ds = normalize(raw, [src], name="mini-docs", ws=ws)
    mm = fallback_module_map(ds)
    meta = fallback_skill_meta(ds, "mini-docs")
    return emit_skill(ds, mm, meta, ws, tmp_path / "out")


def test_emit_layout(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    assert skill.name == "mini-docs"
    for p in ("SKILL.md", "INDEX.md", "README.md", "REGENERATE.md", "ragskill.lock.json",
              "accounts/README.md", "accounts/POST-accounts.md",
              "cards/GET-cards-card-id.md"):
        assert (skill / p).exists(), p


def test_skill_md_structure(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    text = (skill / "SKILL.md").read_text()
    assert text.startswith("---\n")
    assert "name: mini-docs" in text
    assert "description:" in text and "Use when" in text
    assert "always return" in text.lower() and "sourceUrl".lower() in text.lower()
    assert "## Authentication" in text
    assert "[accounts]" in text  # tabela de módulos com link


def test_emitted_docs_have_module(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    text = (skill / "accounts" / "POST-accounts.md").read_text()
    assert "module: accounts" in text


def test_index_covers_all(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    index = (skill / "INDEX.md").read_text()
    for fname in ("POST-accounts.md", "GET-accounts.md", "GET-cards-card-id.md",
                  "DELETE-cards-card-id.md"):
        assert fname in index, fname


def test_lockfile_hashes_match(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    lock = json.loads((skill / "ragskill.lock.json").read_text())
    assert lock["organize"]["provider"] == "fallback"
    for rel, digest in lock["files"].items():
        assert sha256_text((skill / rel).read_text()) == digest
    assert "SKILL.md" in lock["files"] and "accounts/POST-accounts.md" in lock["files"]
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_emit.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/emit/__init__.py`: vazio.

`rag_skill/emit/skill.py`:

```python
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

from rag_skill import __version__
from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet, DocumentMeta, sha256_text
from rag_skill.organize.fallback import ModuleMap, SkillMeta
from rag_skill.textutil import front_matter, set_front_matter_field

RULE_ONE = (
    "## Rule #1 — always return the source link\n\n"
    "Every content file carries the canonical link in its front matter (`sourceUrl`) and in a "
    "`## Source` section. When asked where information came from, return that exact URL — "
    "never invent documentation links. [`INDEX.md`](INDEX.md) lists every document with its source.\n"
)

HOW_TO_NAVIGATE = (
    "## How to navigate\n\n"
    "1. **By module:** open `<module>/README.md` (endpoints by tag + guides, with source links).\n"
    "2. **Flat search:** [`INDEX.md`](INDEX.md) lists everything.\n"
    "3. **By endpoint:** grep the front matter — e.g. `grep -r \"operationId: createAccount\"`.\n"
)


def _servers_table(ds: DocSet) -> str:
    servers = ds.facts.get("servers", [])
    if not servers:
        return ""
    rows = [f"| {s.get('description') or s.get('sourceId', '')} | `{s.get('url', '')}` |"
            for s in servers]
    return ("## Environments\n\n| Environment | Base URL |\n|---|---|\n"
            + "\n".join(rows) + "\n")


def _skill_md(ds: DocSet, mm: ModuleMap, meta: SkillMeta) -> str:
    by_module: dict[str, int] = defaultdict(int)
    for slug in mm.assignments.values():
        by_module[slug] += 1
    module_rows = [
        f"| [{m.slug}]({m.slug}/README.md) | {m.title} | {by_module.get(m.slug, 0)} |"
        for m in mm.modules
    ]
    parts = [
        front_matter({"name": ds.name, "description": meta.description}),
        f"\n# {ds.name}\n\n{meta.overview_md}\n\n",
        RULE_ONE, "\n",
        "## Authentication\n\n" + meta.auth_md + "\n",
        _servers_table(ds), "\n" if _servers_table(ds) else "",
        "## Modules\n\n| Module | Covers | Docs |\n|---|---|---|\n" + "\n".join(module_rows) + "\n\n",
        HOW_TO_NAVIGATE, "\n",
        "## Code generation (faithful-first)\n\n" + "\n".join(f"- {r}" for r in meta.rules) + "\n\n",
        "## Anti-patterns\n\n" + "\n".join(f"- ❌ {a}" for a in meta.anti_patterns) + "\n\n",
        "## Regeneration\n\nBuilt by rag-skill. Sources and pins live in "
        "[`ragskill.lock.json`](ragskill.lock.json); rebuild with `rag-skill update <this-dir>`.\n",
    ]
    return "".join(parts)


def _doc_link(doc: DocumentMeta, module: str, from_root: bool) -> str:
    sub = "" if doc.kind == "endpoint" else "guides/"
    prefix = f"{module}/{sub}" if from_root else sub
    return f"{prefix}{doc.filename}"


def _module_readme(ds: DocSet, module_slug: str, title: str, docs: list[DocumentMeta]) -> str:
    eps = [d for d in docs if d.kind == "endpoint"]
    others = [d for d in docs if d.kind != "endpoint"]
    parts = [f"# {title}\n\n**{len(eps)} endpoints · {len(others)} guides.** "
             f"Part of the `{ds.name}` skill.\n"]
    by_tag: dict[str, list[DocumentMeta]] = defaultdict(list)
    for d in eps:
        by_tag[d.tag or "misc"].append(d)
    if eps:
        parts.append("\n## Endpoints\n")
        for tag in sorted(by_tag):
            parts.append(f"\n### {tag}\n\n| Method | Path | Summary | Doc | Source |\n"
                         "|--------|------|---------|-----|--------|")
            for d in sorted(by_tag[tag], key=lambda x: (x.path or "", x.method or "")):
                parts.append(f"| `{d.method}` | `{d.path}` | {d.title} "
                             f"| [📄]({_doc_link(d, module_slug, False)}) | [↗]({d.source_url}) |")
    if others:
        parts.append("\n## Guides\n")
        for d in sorted(others, key=lambda x: x.title):
            parts.append(f"- [{d.title}]({_doc_link(d, module_slug, False)}) · [source]({d.source_url})")
    return "\n".join(parts) + "\n"


def _index_md(ds: DocSet, mm: ModuleMap) -> str:
    eps = [d for d in ds.documents if d.kind == "endpoint"]
    others = [d for d in ds.documents if d.kind != "endpoint"]
    parts = [f"# {ds.name} — Master Index\n\n**{len(eps)} endpoints + {len(others)} content docs.**\n"]
    if eps:
        parts.append("\n## Endpoints\n\n| Module | Tag | Method | Path | operationId | Summary | File | Source |\n"
                     "|--------|-----|--------|------|-------------|---------|------|--------|")
        for d in sorted(eps, key=lambda x: (mm.assignments[x.id], x.path or "", x.method or "")):
            mod = mm.assignments[d.id]
            parts.append(f"| {mod} | `{d.tag or ''}` | `{d.method}` | `{d.path}` "
                         f"| `{d.operation_id or ''}` | {d.title} "
                         f"| [📄]({_doc_link(d, mod, True)}) | [↗]({d.source_url}) |")
    if others:
        parts.append("\n## Guides & Concepts\n\n| Module | Title | File | Source |\n"
                     "|--------|-------|------|--------|")
        for d in sorted(others, key=lambda x: (mm.assignments[x.id], x.title)):
            mod = mm.assignments[d.id]
            parts.append(f"| {mod} | {d.title} | [📄]({_doc_link(d, mod, True)}) | [↗]({d.source_url}) |")
    return "\n".join(parts) + "\n"


def emit_skill(ds: DocSet, mm: ModuleMap, meta: SkillMeta, ws: Workspace, out_dir: Path) -> Path:
    skill_dir = out_dir if out_dir.name == ds.name else out_dir / ds.name
    skill_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, str] = {}

    def write(rel: str, text: str) -> None:
        p = skill_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        files[rel] = sha256_text(text)

    docs_by_module: dict[str, list[DocumentMeta]] = defaultdict(list)
    for doc in ds.documents:
        docs_by_module[mm.assignments[doc.id]].append(doc)

    for doc in ds.documents:
        mod = mm.assignments[doc.id]
        text = (ws.documents_dir / doc.filename).read_text(encoding="utf-8")
        text = set_front_matter_field(text, "module", mod)
        write(_doc_link(doc, mod, True), text)

    for module in mm.modules:
        docs = docs_by_module.get(module.slug, [])
        write(f"{module.slug}/README.md", _module_readme(ds, module.slug, module.title, docs))

    write("SKILL.md", _skill_md(ds, mm, meta))
    write("INDEX.md", _index_md(ds, mm))
    toc = "\n".join(
        f"- [{m.title}]({m.slug}/README.md) — {len(docs_by_module.get(m.slug, []))} docs"
        for m in mm.modules
    )
    write("README.md", f"# {ds.name}\n\nGenerated by rag-skill. Start at [SKILL.md](SKILL.md).\n\n{toc}\n")
    src_lines = "\n".join(f"- {p.adapter}: {p.location}" for p in ds.sources)
    write("REGENERATE.md",
          f"# Regenerating\n\nBuilt by rag-skill {__version__}. "
          f"Run: `rag-skill update <this-dir>`\n\nSources:\n{src_lines}\n")

    lock = {
        "ragskillVersion": __version__,
        "name": ds.name,
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "sources": [p.model_dump() for p in ds.sources],
        "organize": {"provider": "fallback"},
        "moduleMap": mm.model_dump(),
        "files": files,
    }
    lock_text = json.dumps(lock, indent=2, ensure_ascii=False)
    (skill_dir / "ragskill.lock.json").write_text(lock_text, encoding="utf-8")
    return skill_dir
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_emit.py -v`
Expected: PASS (5 passed)

Nota: o lockfile em si não entra em `files` (hash de si mesmo seria circular).

- [ ] **Step 5: Commit**

```bash
git add rag_skill/emit/ tests/test_emit.py
git commit -m "feat: emit stage (SKILL.md, modules, INDEX, lockfile)"
```

---

### Task 11: Validador de skill

**Files:**
- Create: `rag_skill/emit/validate.py`
- Test: `tests/test_validate.py`

**Interfaces:**
- Consumes: layout emitido (Task 10).
- Produces:
  - `validate_skill(skill_dir: Path) -> tuple[list[str], list[str]]` — `(errors, warnings)`:
    - **Erros:** SKILL.md ausente/sem front matter; `name` ≠ nome da pasta ou fora de `[a-z0-9-]{1,64}`; `description` vazia/ >1024 / sem “Use when”; arquivo de conteúdo (qualquer `.md` fora de SKILL/INDEX/README/REGENERATE) sem `sourceUrl:` no front matter ou sem `## Source`; link relativo quebrado em INDEX.md; arquivo de conteúdo fora do INDEX (órfão).
    - **Warnings:** `<!-- TODO: refine description -->` presente; arquivo > 512 KB.

- [ ] **Step 1: Teste falhando**

`tests/test_validate.py`:

```python
from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.emit.skill import emit_skill
from rag_skill.emit.validate import validate_skill
from rag_skill.normalize import normalize
from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta


def _build(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    raw = OpenAPIAdapter().ingest(src, ws)
    ds = normalize(raw, [src], name="mini-docs", ws=ws)
    return emit_skill(ds, fallback_module_map(ds), fallback_skill_meta(ds, "mini-docs"),
                      ws, tmp_path / "out")


def test_valid_skill_passes(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    errors, warnings = validate_skill(skill)
    assert errors == []
    assert any("TODO" in w for w in warnings)  # fallback deixa o marcador


def test_orphan_file_is_error(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    (skill / "accounts" / "rogue.md").write_text("---\nsourceUrl: https://x\n---\n\n## Source\nx\n")
    errors, _ = validate_skill(skill)
    assert any("rogue.md" in e and "INDEX" in e for e in errors)


def test_missing_source_is_error(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    f = skill / "accounts" / "POST-accounts.md"
    f.write_text(f.read_text().replace("## Source", "## Fonte"))
    errors, _ = validate_skill(skill)
    assert any("POST-accounts.md" in e and "Source" in e for e in errors)


def test_bad_name_is_error(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    sk = skill / "SKILL.md"
    sk.write_text(sk.read_text().replace("name: mini-docs", "name: Mini Docs!"))
    errors, _ = validate_skill(skill)
    assert any("name" in e for e in errors)
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_validate.py -v`
Expected: FAIL — módulo inexistente

- [ ] **Step 3: Implementar**

`rag_skill/emit/validate.py`:

```python
from __future__ import annotations

import re
from pathlib import Path

_META_FILES = {"SKILL.md", "INDEX.md", "README.md", "REGENERATE.md"}
_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_LINK_RE = re.compile(r"\]\((?!https?://)([^)#]+)\)")


def _front_matter_block(text: str) -> str | None:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return m.group(1) if m else None


def validate_skill(skill_dir: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return (["SKILL.md missing"], [])
    text = skill_md.read_text(encoding="utf-8")
    fm = _front_matter_block(text)
    if fm is None:
        errors.append("SKILL.md: missing front matter")
    else:
        name_m = re.search(r"^name:\s*(.+)$", fm, re.M)
        name = name_m.group(1).strip().strip('"') if name_m else ""
        if not name or not _NAME_RE.match(name) or len(name) > 64:
            errors.append(f"SKILL.md: invalid name {name!r} (must be [a-z0-9-], <=64)")
        elif name != skill_dir.name:
            errors.append(f"SKILL.md: name {name!r} != folder {skill_dir.name!r}")
        desc_m = re.search(r"^description:\s*(.+)$", fm, re.M)
        desc = desc_m.group(1).strip().strip('"') if desc_m else ""
        if not desc or len(desc) > 1024:
            errors.append("SKILL.md: description missing or >1024 chars")
        elif "Use when" not in desc:
            errors.append("SKILL.md: description must contain 'Use when'")
    if "<!-- TODO: refine description -->" in text:
        warnings.append("SKILL.md: fallback TODO marker present — refine description")

    index_path = skill_dir / "INDEX.md"
    index_text = index_path.read_text(encoding="utf-8") if index_path.exists() else ""
    if not index_text:
        errors.append("INDEX.md missing")

    content_files = [
        p for p in skill_dir.rglob("*.md")
        if p.name not in _META_FILES
    ]
    for p in content_files:
        rel = p.relative_to(skill_dir).as_posix()
        body = p.read_text(encoding="utf-8")
        fm_block = _front_matter_block(body)
        if fm_block is None or "sourceUrl:" not in fm_block:
            errors.append(f"{rel}: missing sourceUrl in front matter")
        if "## Source" not in body:
            errors.append(f"{rel}: missing '## Source' section")
        if p.stat().st_size > 512 * 1024:
            warnings.append(f"{rel}: file larger than 512 KB")
        if p.name != "README.md" and p.name not in index_text:
            errors.append(f"{rel}: not referenced by INDEX.md (orphan)")

    for target in _LINK_RE.findall(index_text):
        if not (skill_dir / target).exists():
            errors.append(f"INDEX.md: broken link to {target}")

    return errors, warnings
```

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_validate.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Commit**

```bash
git add rag_skill/emit/validate.py tests/test_validate.py
git commit -m "feat: skill validator (front matter, Source sections, INDEX coverage)"
```

---

### Task 12: CLI `build` + E2E

**Files:**
- Modify: `rag_skill/cli.py`
- Test: `tests/test_build_e2e.py`

**Interfaces:**
- Consumes: tudo acima.
- Produces: comando `rag-skill build <fonte> --name <slug> [--out DIR] [--no-llm] [--yes]`. No Plano 1, `--no-llm` é aceito e SEMPRE efetivo (não há provider ainda); fonte deve ser spec OpenAPI (arquivo ou URL) — outros tipos → erro exit 4 com mensagem “adapter not available yet”. Exit codes: 0 ok; 1 estrutural (probe score 0, ingest quebrou); 3 validação; 4 uso.
- `validate` como comando: `rag-skill validate <dir>` (exit 3 em erro, imprime warnings).

- [ ] **Step 1: Teste falhando**

`tests/test_build_e2e.py`:

```python
import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_build_end_to_end(mini_spec_path, tmp_path):
    out = tmp_path / "skills"
    result = runner.invoke(app, ["build", str(mini_spec_path),
                                 "--name", "mini-docs", "--out", str(out), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    skill = out / "mini-docs"
    assert (skill / "SKILL.md").exists()
    lock = json.loads((skill / "ragskill.lock.json").read_text())
    assert lock["name"] == "mini-docs"
    assert "4 endpoints" in result.output or "endpoint" in result.output


def test_build_invalid_source_exits_1(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_text('{"not": "a spec"}')
    result = runner.invoke(app, ["build", str(bad), "--name", "x", "--out", str(tmp_path / "o"),
                                 "--no-llm", "--yes"])
    assert result.exit_code == 1


def test_build_bad_name_exits_4(mini_spec_path, tmp_path):
    result = runner.invoke(app, ["build", str(mini_spec_path), "--name", "Bad Name!",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes"])
    assert result.exit_code == 4


def test_validate_command(mini_spec_path, tmp_path):
    out = tmp_path / "skills"
    runner.invoke(app, ["build", str(mini_spec_path), "--name", "mini-docs",
                        "--out", str(out), "--no-llm", "--yes"])
    result = runner.invoke(app, ["validate", str(out / "mini-docs")])
    assert result.exit_code == 0
    (out / "mini-docs" / "INDEX.md").unlink()
    result = runner.invoke(app, ["validate", str(out / "mini-docs")])
    assert result.exit_code == 3
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/test_build_e2e.py -v`
Expected: FAIL — comando `build` não existe

- [ ] **Step 3: Implementar**

Substituir `rag_skill/cli.py`:

```python
from __future__ import annotations

import re
from pathlib import Path

import typer

app = typer.Typer(help="Turn documentation sources into Agent Skills.", no_args_is_help=True)

_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

EXIT_STRUCTURAL = 1
EXIT_PARTIAL = 2
EXIT_VALIDATION = 3
EXIT_USAGE = 4


@app.callback()
def main() -> None:
    """rag-skill: documentation → Agent Skill."""


@app.command()
def build(
    sources: list[str] = typer.Argument(..., help="Documentation sources (OpenAPI file/URL)"),
    name: str = typer.Option(..., "--name", help="Skill name (kebab-case, <=64 chars)"),
    out: Path = typer.Option(Path("."), "--out", help="Output directory"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Skip LLM organization (fallback only)"),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation"),
) -> None:
    """Build an Agent Skill from documentation sources."""
    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.openapi import OpenAPIAdapter
    from rag_skill.emit.skill import emit_skill
    from rag_skill.emit.validate import validate_skill
    from rag_skill.normalize import normalize
    from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta

    if not _NAME_RE.match(name) or len(name) > 64:
        typer.secho(f"invalid --name {name!r}: must be kebab-case [a-z0-9-], <=64 chars", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    adapter = OpenAPIAdapter()
    srcs = [Source(id=f"s{i+1}", location=loc, adapter=adapter.name)
            for i, loc in enumerate(sources)]

    ws = Workspace(root=Path(f".ragskill-{name}"))
    raw_docs = []
    for src in srcs:
        probe = adapter.probe(src)
        if probe.score == 0.0:
            typer.secho(f"structural failure: {src.location} is not a parseable OpenAPI spec "
                        f"(other adapters land in later releases)", err=True, fg="red")
            raise typer.Exit(EXIT_STRUCTURAL)
        typer.echo(f"[{src.id}] {probe.metadata.get('title', '')} — "
                   f"{probe.metadata.get('operations', 0)} operations")
        raw_docs.extend(adapter.ingest(src, ws))

    ds = normalize(raw_docs, srcs, name=name, ws=ws)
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


@app.command()
def validate(skill_dir: Path = typer.Argument(..., help="Skill directory")) -> None:
    """Validate an emitted skill."""
    from rag_skill.emit.validate import validate_skill

    errors, warnings = validate_skill(skill_dir)
    for w in warnings:
        typer.secho(f"warning: {w}", fg="yellow")
    for e in errors:
        typer.secho(f"error: {e}", err=True, fg="red")
    if errors:
        raise typer.Exit(EXIT_VALIDATION)
    typer.secho("valid", fg="green")


if __name__ == "__main__":
    app()
```

**Nota sobre o workspace:** `.ragskill-<name>` fica no CWD, um por skill; os planos seguintes movem para `--workdir` (spec §5.4).

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/test_build_e2e.py -v`
Expected: PASS (4 passed)

- [ ] **Step 5: Suíte completa + build real de fumaça**

Run: `uv run pytest -q && uv run rag-skill build tests/fixtures/mini_synctera.json --name mini-docs --out /tmp/ragskill-smoke --no-llm --yes && ls /tmp/ragskill-smoke/mini-docs/`
Expected: testes passam; saída lista `SKILL.md INDEX.md README.md REGENERATE.md ragskill.lock.json accounts cards`

- [ ] **Step 6: Limpar workspace de fumaça e commitar**

```bash
rm -rf .ragskill-mini-docs /tmp/ragskill-smoke
git add rag_skill/cli.py tests/test_build_e2e.py
git commit -m "feat: build + validate CLI commands (end-to-end OpenAPI -> skill)"
```

---

## Self-Review (executado na escrita do plano)

1. **Cobertura da spec (escopo Plano 1):** estágios 1–4 ✔ (adapter openapi §4.2, DocSet §5, fallback §6.3, emit §7.1–7.2, validador §7.4, CLI §8 parcial, exit codes §8.1 parcial). Fora deste plano e mapeado no roadmap: detect/cascata, demais adapters, LLM provider, update/install.
2. **Placeholders:** nenhum TBD; todo step tem código/comando completo.
3. **Consistência de tipos:** `DocumentMeta`/`DocSet`/`ModuleMap`/`SkillMeta` usados nas Tasks 8–12 conforme definidos nas Tasks 4 e 9; `render_endpoint(meta, op_content)` consistente entre Tasks 7 e 8; `validate_skill -> (errors, warnings)` consistente entre Tasks 11 e 12.
