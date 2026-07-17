# rag-skill — Plano 4: PDF + Git + arquivos locais + multi-fonte

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `rag-skill build <manual.pdf> <repo-git> --name pix-docs` produz uma skill única combinando conceitos do PDF (split por headings detectados por fonte) e endpoints do spec no repo — os casos reais BCB Pix (`II_ManualdePadroesparaIniciacaodoPix.pdf` + `github.com/bacen/pix-api`) e Pershing (pasta local com specs+HTML).

**Architecture:** spec §4.2 (adapters `pdf`, `gitrepo`, `localfiles`). PDF: dois motores atrás de um formato comum (markdown com headings) + um splitter único de seções; **Docling** é extra `[pdf]` (torch/modelos), o fallback embutido usa **pdfplumber** (detecção de heading por tamanho/peso de fonte — validado na pesquisa do manual Pix: H1≈1.43×corpo bold, H2≈1.14×). Git: clone raso + globs + `sourceUrl` = blob URL + pin de commit. Roteamento por tipo no CLI. Testes offline: PDF gerado com `fpdf2` (dev dep), repo git local.

**Tech Stack:** adiciona `pdfplumber>=0.11` (core), extra `pdf = ["docling>=2"]`, dev `fpdf2>=2.7`.

## Global Constraints

(iguais aos Planos 1–3, mais:)
- `pdf-section` → kind `concept` (classificador já existe); `section` metadata = slug do H1 corrente (namespacing por seção-mãe, spec §4.2).
- Front matter/`## Source` de seções de PDF: `sourceUrl = <location>#page=<n>`.
- Pins de fonte: PDF grava `ModDate`/versão em `SourcePin.version`; git grava commit em `SourcePin.commit` — via `source.options["pin_version"|"pin_commit"]` lidos pelo `normalize`.
- Figuras de PDF: apenas anotação `> [figure omitted — see source PDF p.N]` (v1).
- Motor PDF: `--pdf-engine auto|docling|poppler` (default `auto` = docling se importável, senão fallback). O nome `poppler` é o da spec; a implementação v1 do fallback usa pdfplumber.
- `rag-skill setup pdf` pré-baixa modelos do Docling; sem o extra instalado → exit 4 com hint de instalação.
- Nenhum teste de CI depende de docling, poppler binário ou rede.

---

### Task 1: Dependências + fixture de PDF gerado

**Files:**
- Modify: `pyproject.toml`, `tests/conftest.py`
- Test: `tests/test_pdf_fixture.py`

**Interfaces:**
- Produces: fixture `make_pdf(tmp_path)` → função `_make() -> Path` que gera `manual.pdf` com estrutura conhecida: H1 16pt bold, H2 13pt bold, corpo 11pt, 2 páginas, seções "1. Introducao" (com H2 "1.1. Escopo") e "ANEXO I - Conceitos de Negocio" (com H2 "2.1. Cobranca").

- [ ] **Step 1: pyproject** — em `dependencies` adicionar `"pdfplumber>=0.11",`; criar seções:

```toml
[project.optional-dependencies]
pdf = ["docling>=2"]
browser = ["playwright>=1.45"]
```

e no grupo dev adicionar `"fpdf2>=2.7"`. Run `uv sync` (extras NÃO instalados por default).

- [ ] **Step 2: fixture em `tests/conftest.py`** (append):

```python
@pytest.fixture
def make_pdf(tmp_path):
    def _make() -> Path:
        from fpdf import FPDF

        pdf = FPDF()
        pdf.set_auto_page_break(True, 15)

        def h1(t):
            pdf.set_font("helvetica", "B", 16)
            pdf.multi_cell(0, 10, t)

        def h2(t):
            pdf.set_font("helvetica", "B", 13)
            pdf.multi_cell(0, 8, t)

        def body(t):
            pdf.set_font("helvetica", "", 11)
            pdf.multi_cell(0, 6, t)

        pdf.add_page()
        h1("1. Introducao")
        body("Este manual descreve os padroes de iniciacao do pagamento instantaneo. " * 5)
        h2("1.1. Escopo")
        body("O escopo cobre QR Codes, payloads e fluxos de cobranca imediata. " * 5)
        pdf.add_page()
        h1("ANEXO I - Conceitos de Negocio")
        body("Conceitos fundamentais do arranjo de pagamentos e seus participantes. " * 5)
        h2("2.1. Cobranca")
        body("A cobranca imediata possui campos obrigatorios como txid e valor. " * 5)
        out = tmp_path / "manual.pdf"
        pdf.output(str(out))
        return out

    return _make
```

- [ ] **Step 3: Smoke** — `tests/test_pdf_fixture.py`:

```python
def test_pdf_fixture_generates(make_pdf):
    import pdfplumber

    path = make_pdf()
    with pdfplumber.open(path) as pdf:
        assert len(pdf.pages) >= 2
        text = pdf.pages[0].extract_text()
    assert "Introducao" in text
```

Run: `uv run pytest tests/test_pdf_fixture.py -v` → PASS; `uv run pytest -q` verde.

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml uv.lock tests/conftest.py tests/test_pdf_fixture.py
git commit -m "test: generated PDF fixture + pdfplumber/docling/fpdf2 deps"
```

---

### Task 2: Splitter de seções markdown

**Files:**
- Create: `rag_skill/sections.py`
- Test: `tests/test_sections.py`

**Interfaces:**
- Produces:
  - `MdSection(BaseModel)`: `title: str`, `level: int` (1|2), `section: str` (slug do H1-pai; para H1, o próprio), `content: str` (markdown incl. o heading), `page_start: int | None = None`
  - `split_markdown_sections(md: str) -> list[MdSection]` — varre linhas: `# ` abre H1 (section = `slugify(título)`), `## ` abre H2 (section = slug do H1 corrente, `"root"` se nenhum); corpo acumula na seção aberta; texto **antes** do primeiro heading vira seção `Overview` (level 1) se tiver ≥ 200 chars, senão é descartado; marcadores `<!-- page:N -->` no md (emitidos pelos motores) setam `page_start` da próxima seção e são removidos do conteúdo.

- [ ] **Step 1: Teste falhando** — `tests/test_sections.py`:

```python
from rag_skill.sections import split_markdown_sections

MD = """<!-- page:1 -->
# 1. Introducao

Body intro text.

## 1.1. Escopo

Scope body.

<!-- page:2 -->
# ANEXO I - Conceitos

Annex body.

## 2.1. Cobranca

Charge body.
"""


def test_split_levels_and_namespacing():
    secs = split_markdown_sections(MD)
    titles = [(s.level, s.title, s.section) for s in secs]
    assert (1, "1. Introducao", "1-introducao") in titles
    assert (2, "1.1. Escopo", "1-introducao") in titles           # H2 herda seção do H1
    assert (2, "2.1. Cobranca", "anexo-i-conceitos") in titles
    esc = next(s for s in secs if s.title == "1.1. Escopo")
    assert "Scope body." in esc.content and esc.content.startswith("## 1.1. Escopo")
    anexo = next(s for s in secs if s.title.startswith("ANEXO"))
    assert anexo.page_start == 2
    assert "<!-- page:" not in anexo.content


def test_preamble_rules():
    small = "tiny preamble\n\n# T\n\nbody"
    assert split_markdown_sections(small)[0].title == "T"
    big = ("x" * 250) + "\n\n# T\n\nbody"
    secs = split_markdown_sections(big)
    assert secs[0].title == "Overview" and secs[0].level == 1
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/sections.py`**

```python
from __future__ import annotations

import re

from pydantic import BaseModel

from rag_skill.textutil import slugify

_PAGE_RE = re.compile(r"^<!-- page:(\d+) -->$")
_H_RE = re.compile(r"^(#{1,2})\s+(.+)$")


class MdSection(BaseModel):
    title: str
    level: int
    section: str
    content: str
    page_start: int | None = None


def split_markdown_sections(md: str) -> list[MdSection]:
    sections: list[MdSection] = []
    current: MdSection | None = None
    current_h1_slug = "root"
    preamble: list[str] = []
    pending_page: int | None = None

    def close() -> None:
        nonlocal current
        if current is not None:
            current.content = current.content.strip() + "\n"
            sections.append(current)
            current = None

    for line in md.splitlines():
        page_m = _PAGE_RE.match(line.strip())
        if page_m:
            pending_page = int(page_m.group(1))
            continue
        h_m = _H_RE.match(line)
        if h_m:
            close()
            level = len(h_m.group(1))
            title = h_m.group(2).strip()
            if level == 1:
                current_h1_slug = slugify(title) or "root"
            current = MdSection(title=title, level=level, section=current_h1_slug,
                                content=line + "\n", page_start=pending_page)
            pending_page = None
            continue
        if current is not None:
            current.content += line + "\n"
        else:
            preamble.append(line)
    close()

    pre_text = "\n".join(preamble).strip()
    if len(pre_text) >= 200:
        sections.insert(0, MdSection(title="Overview", level=1, section="overview",
                                     content="# Overview\n\n" + pre_text + "\n"))
    return sections
```

- [ ] **Step 3: Rodar** — PASS (2); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/sections.py tests/test_sections.py
git commit -m "feat: markdown section splitter with H1 namespacing and page markers"
```

---

### Task 3: Motor PDF fallback (pdfplumber → markdown)

**Files:**
- Create: `rag_skill/adapters/pdf_engine.py`
- Test: `tests/test_pdf_engine.py`

**Interfaces:**
- Produces:
  - `plumber_to_markdown(path: Path) -> tuple[str, dict]` — markdown + meta `{"pages": int, "title": str, "moddate": str}`. Regras: linha por linha via `page.extract_text_lines()`; tamanho da linha = mediana dos chars; bold se >50% dos chars têm "bold" no fontname (case-insensitive); corpo = moda dos tamanhos arredondados a 0.1; **H1** = bold e size ≥ 1.3×corpo; **H2** = bold e size ≥ 1.1×corpo; headings consecutivos do mesmo nível na mesma página são mesclados (título quebrado em 2 linhas); linhas < 0.7×corpo descartadas (notas de rodapé); cada página emite `<!-- page:N -->` antes da primeira linha; imagens da página (page.images não vazio) emitem `> [figure omitted — see source PDF p.N]` uma vez por página.
  - `docling_available() -> bool`; `docling_to_markdown(path: Path) -> tuple[str, dict]` — importa docling, converte, `export_to_markdown()`; page markers não disponíveis (ok); meta com pages/title quando exposto. NUNCA importado no caminho fallback.

- [ ] **Step 1: Teste falhando** — `tests/test_pdf_engine.py`:

```python
from rag_skill.adapters.pdf_engine import docling_available, plumber_to_markdown


def test_plumber_headings_and_body(make_pdf):
    md, meta = plumber_to_markdown(make_pdf())
    assert meta["pages"] >= 2
    assert "# 1. Introducao" in md
    assert "## 1.1. Escopo" in md
    assert "# ANEXO I - Conceitos de Negocio" in md
    assert "## 2.1. Cobranca" in md
    assert "padroes de iniciacao" in md          # corpo preservado
    assert "<!-- page:1 -->" in md and "<!-- page:2 -->" in md


def test_docling_available_is_bool():
    assert docling_available() in (True, False)   # sem docling instalado: False, sem crash
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/adapters/pdf_engine.py`**

```python
from __future__ import annotations

import statistics
from pathlib import Path


def docling_available() -> bool:
    try:
        import docling  # noqa: F401

        return True
    except Exception:
        return False


def docling_to_markdown(path: Path) -> tuple[str, dict]:
    from docling.document_converter import DocumentConverter

    result = DocumentConverter().convert(str(path))
    md = result.document.export_to_markdown()
    meta = {"pages": getattr(result.document, "num_pages", 0) or 0,
            "title": path.stem, "moddate": ""}
    return md, meta


def plumber_to_markdown(path: Path) -> tuple[str, dict]:
    import pdfplumber

    lines: list[dict] = []
    with pdfplumber.open(path) as pdf:
        pdf_meta = pdf.metadata or {}
        meta = {"pages": len(pdf.pages),
                "title": str(pdf_meta.get("Title") or path.stem),
                "moddate": str(pdf_meta.get("ModDate") or pdf_meta.get("CreationDate") or "")}
        for pno, page in enumerate(pdf.pages, 1):
            has_images = bool(page.images)
            first_on_page = True
            for raw in page.extract_text_lines():
                chars = raw.get("chars") or []
                text = (raw.get("text") or "").strip()
                if not chars or not text:
                    continue
                size = statistics.median(c["size"] for c in chars)
                bold_chars = sum(1 for c in chars if "bold" in str(c.get("fontname", "")).lower())
                lines.append({"text": text, "size": size, "page": pno,
                              "bold": bold_chars > len(chars) / 2,
                              "first_on_page": first_on_page,
                              "page_has_images": has_images and first_on_page})
                first_on_page = False

    if not lines:
        return "", meta
    body_size = statistics.mode(round(ln["size"], 1) for ln in lines)

    out: list[str] = []
    prev_level: int | None = None
    prev_page = 0
    for ln in lines:
        if ln["page"] != prev_page:
            out.append(f"<!-- page:{ln['page']} -->")
            prev_page = ln["page"]
            if ln["page_has_images"]:
                out.append(f"> [figure omitted — see source PDF p.{ln['page']}]")
        if ln["size"] < body_size * 0.7:
            prev_level = None
            continue  # footnotes / fine print
        level = None
        if ln["bold"] and ln["size"] >= body_size * 1.3:
            level = 1
        elif ln["bold"] and ln["size"] >= body_size * 1.1:
            level = 2
        if level:
            if level == prev_level and out and out[-1].startswith("#" * level + " "):
                out[-1] += " " + ln["text"]          # heading quebrado em 2 linhas
            else:
                out.append("#" * level + " " + ln["text"])
        else:
            out.append(ln["text"])
        prev_level = level
    return "\n\n".join(out) + "\n", meta
```

- [ ] **Step 3: Rodar** — PASS (2); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/pdf_engine.py tests/test_pdf_engine.py
git commit -m "feat: pdfplumber fallback engine (font-based headings to markdown)"
```

---

### Task 4: PdfAdapter + comando `setup pdf`

**Files:**
- Create: `rag_skill/adapters/pdf.py`
- Modify: `rag_skill/cli.py` (comando `setup`), `rag_skill/normalize.py` (pins)
- Test: `tests/test_pdf_adapter.py`

**Interfaces:**
- Produces:
  - `PdfAdapter(session: FetchSession | None = None, engine: str = "auto")` — `name="pdf"`, `robots_policy="honor"`.
    - `probe(source)`: location termina `.pdf` (case-insens) OU arquivo local começando com `%PDF` ⇒ abre com pdfplumber para contar páginas ⇒ score 1.0, `metadata={"pages", "title"}`; erro/parse falho ⇒ 0.0.
    - `ingest(source, ws)`: URL ⇒ baixa via session (`resp.status != 200` ⇒ `ValueError`; **binário**: sessão devolve `.text` — para PDFs usar bytes: adicionar `FetchResult.content_b64`? NÃO — simplificar: para URLs, `PdfAdapter` baixa direto com `httpx.get` (30 s, UA rag-skill, stream para `ws.raw_dir/<id>.pdf`); nota no código de que PDFs não passam pelo cache de texto); path local ⇒ copia para `ws.raw_dir/<id>.pdf`. Motor: `engine="docling"` ⇒ `docling_to_markdown` (ImportError/exceção ⇒ `ValueError` com hint `rag-skill setup pdf`); `"poppler"` ⇒ `plumber_to_markdown`; `"auto"` ⇒ docling se `docling_available()` senão plumber (nota no report qual motor foi usado: `ws.report.notes`). `split_markdown_sections` ⇒ 1 `RawDoc(raw_type="pdf-section")` por seção com `content=section.content`, `source_url=f"{source.location}#page={page_start or 1}"`, `metadata={"title": s.title, "section": s.section}`. Seta `source.options["pin_version"] = meta["moddate"]`.
  - `rag_skill/normalize.py`: `SourcePin(version=s.options.get("pin_version"), commit=s.options.get("pin_commit"), ...)`.
  - CLI `setup`: `rag-skill setup pdf` — `docling_available()` falso ⇒ mensagem `install with: uv pip install 'rag-skill[pdf]'` + exit 4; verdadeiro ⇒ instancia `DocumentConverter()` (dispara download de modelos) e imprime ok.

- [ ] **Step 1: Teste falhando** — `tests/test_pdf_adapter.py`:

```python
from typer.testing import CliRunner

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.pdf import PdfAdapter
from rag_skill.cli import app

runner = CliRunner()


def _src(path):
    return Source(id="s1", location=str(path), adapter="pdf")


def test_probe_pdf(make_pdf, tmp_path):
    r = PdfAdapter().probe(_src(make_pdf()))
    assert r.score == 1.0 and r.metadata["pages"] >= 2


def test_probe_non_pdf(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_text("not a pdf")
    assert PdfAdapter().probe(_src(f)).score == 0.0


def test_ingest_sections(make_pdf, tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    src = _src(make_pdf())
    docs = PdfAdapter(engine="poppler").ingest(src, ws)
    assert all(d.raw_type == "pdf-section" for d in docs)
    titles = {d.metadata["title"] for d in docs}
    assert "1. Introducao" in titles and "2.1. Cobranca" in titles
    cob = next(d for d in docs if d.metadata["title"] == "2.1. Cobranca")
    assert cob.metadata["section"] == "anexo-i-conceitos-de-negocio"
    assert "#page=" in cob.source_url
    assert (ws.raw_dir / "s1.pdf").exists()
    assert "pin_version" in src.options


def test_auto_engine_falls_back_without_docling(make_pdf, tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    docs = PdfAdapter(engine="auto").ingest(_src(make_pdf()), ws)
    assert docs                                     # CI não tem docling: caiu no plumber
    assert any("engine" in n for n in ws.report.notes)


def test_setup_pdf_without_docling_exits_4():
    result = runner.invoke(app, ["setup", "pdf"])
    assert result.exit_code == 4
    assert "rag-skill[pdf]" in result.output
```

Run → FAIL.

- [ ] **Step 2: Implementar**

`rag_skill/adapters/pdf.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import httpx

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.pdf_engine import docling_available, docling_to_markdown, plumber_to_markdown
from rag_skill.sections import split_markdown_sections

if TYPE_CHECKING:
    from rag_skill.net import FetchSession


class PdfAdapter:
    name = "pdf"
    robots_policy = "honor"

    def __init__(self, session: "FetchSession | None" = None, engine: str = "auto") -> None:
        self.session = session
        self.engine = engine

    def _local_path(self, source: Source, ws: Workspace) -> Path:
        dest = ws.raw_dir / f"{source.id}.pdf"
        loc = source.location
        if loc.startswith(("http://", "https://")):
            # PDFs are binary: fetched directly (text cache in FetchSession is text-only)
            with httpx.stream("GET", loc, timeout=60.0, follow_redirects=True,
                              headers={"User-Agent": "rag-skill/0.1"}) as resp:
                resp.raise_for_status()
                with dest.open("wb") as fh:
                    for chunk in resp.iter_bytes():
                        fh.write(chunk)
        else:
            dest.write_bytes(Path(loc).read_bytes())
        return dest

    def probe(self, source: Source) -> ProbeResult:
        loc = source.location
        looks_pdf = loc.lower().endswith(".pdf")
        if not looks_pdf and Path(loc).is_file():
            looks_pdf = Path(loc).read_bytes()[:5] == b"%PDF-"
        if not looks_pdf:
            return ProbeResult(adapter=self.name, score=0.0)
        if Path(loc).is_file():
            try:
                import pdfplumber

                with pdfplumber.open(loc) as pdf:
                    return ProbeResult(adapter=self.name, score=1.0,
                                       metadata={"pages": len(pdf.pages),
                                                 "title": str((pdf.metadata or {}).get("Title") or "")})
            except Exception:
                return ProbeResult(adapter=self.name, score=0.0)
        return ProbeResult(adapter=self.name, score=1.0, metadata={"pages": 0, "title": ""})

    def _to_markdown(self, path: Path, ws: Workspace) -> tuple[str, dict]:
        engine = self.engine
        if engine == "auto":
            engine = "docling" if docling_available() else "poppler"
        if engine == "docling":
            if not docling_available():
                raise ValueError("docling not installed — run: rag-skill setup pdf "
                                 "(or: uv pip install 'rag-skill[pdf]')")
            ws.report.notes.append("pdf engine: docling")
            return docling_to_markdown(path)
        ws.report.notes.append("pdf engine: poppler (pdfplumber fallback)")
        return plumber_to_markdown(path)

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        path = self._local_path(source, ws)
        md, meta = self._to_markdown(path, ws)
        source.options["pin_version"] = meta.get("moddate", "")
        docs: list[RawDoc] = []
        for section in split_markdown_sections(md):
            docs.append(RawDoc(
                raw_type="pdf-section",
                source_id=source.id,
                source_url=f"{source.location}#page={section.page_start or 1}",
                content=section.content,
                metadata={"title": section.title, "section": section.section},
            ))
        if not docs:
            raise ValueError(f"no extractable sections in PDF {source.location}")
        return docs
```

`rag_skill/normalize.py` — no SourcePin:

```python
        sources=[SourcePin(id=s.id, kind=s.adapter, location=s.location,
                           adapter=s.adapter, fetched_at=now,
                           version=s.options.get("pin_version"),
                           commit=s.options.get("pin_commit")) for s in sources],
```

`rag_skill/cli.py` — novo comando:

```python
@app.command()
def setup(component: str = typer.Argument(..., help="Component to set up: pdf")) -> None:
    """Pre-download optional components (docling models for PDF)."""
    if component != "pdf":
        typer.secho(f"unknown component {component!r} (available: pdf)", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    from rag_skill.adapters.pdf_engine import docling_available

    if not docling_available():
        typer.secho("docling is not installed. Install with: uv pip install 'rag-skill[pdf]'",
                    err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    from docling.document_converter import DocumentConverter

    DocumentConverter()  # triggers model download on first use
    typer.secho("docling ready (models cached)", fg="green")
```

- [ ] **Step 3: Rodar** — PASS (5); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/pdf.py rag_skill/normalize.py rag_skill/cli.py tests/test_pdf_adapter.py
git commit -m "feat: PDF adapter (docling/pdfplumber engines) + setup pdf command"
```

---

### Task 5: LocalFilesAdapter

**Files:**
- Create: `rag_skill/adapters/localfiles.py`
- Test: `tests/test_localfiles_adapter.py`

**Interfaces:**
- Produces: `LocalFilesAdapter()` — `name="localfiles"`, `robots_policy="honor"`.
  - `probe(source)`: location é diretório ⇒ score 1.0, `metadata={"specs": n, "html": n, "md": n}` (contagem por `rglob`); senão 0.0.
  - `ingest(source, ws)`: varre `rglob("*")` ordenado, ignorando ocultos (`.git`, `.*`):
    - `.json/.yaml/.yml` ⇒ delega a `OpenAPIAdapter().ingest` com Source apontando ao arquivo (herdando `source.id`); `ValueError` (não-spec) ⇒ ignora com nota no report;
    - `.html/.htm` ⇒ `RawDoc(html-page, content=html_to_markdown(texto), metadata={"title": extract_title(html)})`;
    - `.md` ⇒ `RawDoc(md-file, content=texto, metadata={"title": primeiro `# ` ou stem})`.
    - `source_url` = caminho absoluto do arquivo (`file://` não requerido).

- [ ] **Step 1: Teste falhando** — `tests/test_localfiles_adapter.py`:

```python
import json
import shutil
from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.localfiles import LocalFilesAdapter

FIXTURES = Path(__file__).parent / "fixtures"


def _folder(tmp_path) -> Path:
    d = tmp_path / "docs-folder"
    d.mkdir()
    shutil.copy(FIXTURES / "mini_synctera.json", d / "spec.json")
    (d / "notes.md").write_text("# Ops Notes\n\nHow we operate.\n")
    (d / "page.html").write_text(
        "<html><head><title>Fees</title></head><body><article><h1>Fees</h1>"
        "<p>" + "Fee schedule details for the platform. " * 10 + "</p></article></body></html>")
    (d / "random.json").write_text(json.dumps({"not": "a spec"}))
    (d / ".hidden.md").write_text("ignore me")
    return d


def test_probe(tmp_path):
    d = _folder(tmp_path)
    r = LocalFilesAdapter().probe(Source(id="s1", location=str(d), adapter="localfiles"))
    assert r.score == 1.0 and r.metadata["md"] == 1


def test_ingest_mixed(tmp_path):
    d = _folder(tmp_path)
    ws = Workspace(root=tmp_path / ".r")
    docs = LocalFilesAdapter().ingest(Source(id="s1", location=str(d), adapter="localfiles"), ws)
    kinds = {}
    for doc in docs:
        kinds.setdefault(doc.raw_type, 0)
        kinds[doc.raw_type] += 1
    assert kinds["openapi-operation"] == 4          # spec.json ingerido
    assert kinds["md-file"] == 1 and kinds["html-page"] == 1
    md = next(d_ for d_ in docs if d_.raw_type == "md-file")
    assert md.metadata["title"] == "Ops Notes"
    assert any("random.json" in n for n in ws.report.notes)   # não-spec anotado
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/adapters/localfiles.py`**

```python
from __future__ import annotations

import re
from pathlib import Path

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.convert import extract_title, html_to_markdown

_SPEC_SUFFIXES = {".json", ".yaml", ".yml"}


def _visible_files(root: Path) -> list[Path]:
    return sorted(
        p for p in root.rglob("*")
        if p.is_file() and not any(part.startswith(".") for part in p.relative_to(root).parts)
    )


def _md_title(text: str, fallback: str) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else fallback


class LocalFilesAdapter:
    name = "localfiles"
    robots_policy = "honor"

    def probe(self, source: Source) -> ProbeResult:
        root = Path(source.location)
        if not root.is_dir():
            return ProbeResult(adapter=self.name, score=0.0)
        files = _visible_files(root)
        return ProbeResult(adapter=self.name, score=1.0, metadata={
            "specs": sum(1 for f in files if f.suffix in _SPEC_SUFFIXES),
            "html": sum(1 for f in files if f.suffix in {".html", ".htm"}),
            "md": sum(1 for f in files if f.suffix == ".md"),
        })

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        root = Path(source.location)
        openapi = OpenAPIAdapter()
        docs: list[RawDoc] = []
        for f in _visible_files(root):
            if f.suffix in _SPEC_SUFFIXES:
                sub = Source(id=source.id, location=str(f), adapter="openapi")
                try:
                    docs.extend(openapi.ingest(sub, ws))
                except ValueError:
                    ws.report.notes.append(f"skipped non-OpenAPI file: {f.name}")
            elif f.suffix in {".html", ".htm"}:
                html = f.read_text(encoding="utf-8", errors="replace")
                docs.append(RawDoc(raw_type="html-page", source_id=source.id,
                                   source_url=str(f), content=html_to_markdown(html),
                                   metadata={"title": extract_title(html) or f.stem}))
            elif f.suffix == ".md":
                text = f.read_text(encoding="utf-8", errors="replace")
                docs.append(RawDoc(raw_type="md-file", source_id=source.id,
                                   source_url=str(f), content=text,
                                   metadata={"title": _md_title(text, f.stem)}))
        return docs
```

- [ ] **Step 3: Rodar** — PASS (2); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/adapters/localfiles.py tests/test_localfiles_adapter.py
git commit -m "feat: local files adapter (specs + html + md folders)"
```

---

### Task 6: GitRepoAdapter

**Files:**
- Create: `rag_skill/adapters/gitrepo.py`
- Modify: `tests/conftest.py` (fixture `make_git_repo`)
- Test: `tests/test_gitrepo_adapter.py`

**Interfaces:**
- Produces: `GitRepoAdapter()` — `name="gitrepo"`, `robots_policy="honor"`.
  - `DEFAULT_GLOBS = ["openapi*.json", "openapi*.yaml", "openapi*.yml", "*/openapi*.yaml", "swagger*.json", "swagger*.yaml", "docs/**/*.md"]`
  - `probe(source)`: `git ls-remote <location>` (subprocess, 30 s, capture) rc 0 ⇒ 0.9; senão 0.0.
  - `ingest(source, ws)`: `git clone --depth 1 <location> <ws.raw_dir/<id>-repo>` (limpa destino pré-existente; falha ⇒ `ValueError` com stderr tail); `git -C dest rev-parse HEAD` ⇒ `source.options["pin_commit"]`; globs de `source.options.get("include")` (lista) ou `DEFAULT_GLOBS`; specs ⇒ `OpenAPIAdapter().ingest` com pós-processamento do `source_url` trocando o caminho local pelo **blob URL** (`https://github.com/<owner>/<repo>/blob/<commit>/<rel>` quando o location casa github; senão `<location>#<rel>`); `.md` ⇒ `RawDoc(md-file)` com o mesmo esquema de URL. Fixture `make_git_repo(tmp_path)` cria repo local com `git init`/`add`/`commit` contendo `openapi.yaml` (mini spec com 1 op) e `docs/intro.md`.

- [ ] **Step 1: Fixture em conftest** (append):

```python
@pytest.fixture
def make_git_repo(tmp_path):
    def _make() -> Path:
        import subprocess

        repo = tmp_path / "srcrepo"
        repo.mkdir()
        (repo / "openapi.yaml").write_text(
            "openapi: 3.0.3\n"
            "info: {title: Pix API, version: '2.0'}\n"
            "servers: [{url: 'https://pix.example.com/api/v2'}]\n"
            "paths:\n"
            "  /cob/{txid}:\n"
            "    put:\n"
            "      operationId: putCob\n"
            "      summary: Criar cobranca\n"
            "      tags: [Cob]\n"
            "      parameters: [{name: txid, in: path, required: true, schema: {type: string}}]\n"
            "      responses: {'201': {description: Created}}\n")
        (repo / "docs").mkdir()
        (repo / "docs" / "intro.md").write_text("# Pix API Intro\n\nHow the API works.\n")
        for cmd in (["git", "init", "-q"], ["git", "add", "."],
                    ["git", "-c", "user.email=t@t", "-c", "user.name=t",
                     "commit", "-qm", "init"]):
            subprocess.run(cmd, cwd=repo, check=True, capture_output=True)
        return repo

    return _make
```

- [ ] **Step 2: Teste falhando** — `tests/test_gitrepo_adapter.py`:

```python
from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.gitrepo import GitRepoAdapter


def test_probe_local_repo(make_git_repo):
    repo = make_git_repo()
    r = GitRepoAdapter().probe(Source(id="s1", location=str(repo), adapter="gitrepo"))
    assert r.score == 0.9


def test_probe_nonrepo(tmp_path):
    r = GitRepoAdapter().probe(Source(id="s1", location=str(tmp_path), adapter="gitrepo"))
    assert r.score == 0.0


def test_ingest_specs_and_docs(make_git_repo, tmp_path):
    repo = make_git_repo()
    ws = Workspace(root=tmp_path / ".r")
    src = Source(id="s1", location=str(repo), adapter="gitrepo")
    docs = GitRepoAdapter().ingest(src, ws)
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    mds = [d for d in docs if d.raw_type == "md-file"]
    assert len(ops) == 1 and ops[0].content["operation"]["operationId"] == "putCob"
    assert len(mds) == 1 and mds[0].metadata["title"] == "Pix API Intro"
    assert ops[0].source_url.startswith(str(repo)) and "#" in ops[0].source_url
    assert len(src.options["pin_commit"]) == 40


def test_blob_url_for_github_location():
    from rag_skill.adapters.gitrepo import _blob_base

    base = _blob_base("https://github.com/bacen/pix-api", "abc123")
    assert base == "https://github.com/bacen/pix-api/blob/abc123/"
    assert _blob_base("git@github.com:bacen/pix-api.git", "abc123") == \
        "https://github.com/bacen/pix-api/blob/abc123/"
    assert _blob_base("/local/path", "abc123") is None
```

Run → FAIL.

- [ ] **Step 3: Implementar `rag_skill/adapters/gitrepo.py`**

```python
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter

DEFAULT_GLOBS = ["openapi*.json", "openapi*.yaml", "openapi*.yml", "*/openapi*.yaml",
                 "swagger*.json", "swagger*.yaml", "docs/**/*.md"]

_GITHUB_RE = re.compile(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


def _blob_base(location: str, commit: str) -> str | None:
    m = _GITHUB_RE.search(location)
    if not m:
        return None
    return f"https://github.com/{m.group(1)}/{m.group(2)}/blob/{commit}/"


def _md_title(text: str, fallback: str) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else fallback


class GitRepoAdapter:
    name = "gitrepo"
    robots_policy = "honor"

    def probe(self, source: Source) -> ProbeResult:
        try:
            proc = subprocess.run(["git", "ls-remote", source.location],
                                  capture_output=True, timeout=30)
        except (subprocess.SubprocessError, FileNotFoundError, OSError):
            return ProbeResult(adapter=self.name, score=0.0)
        return ProbeResult(adapter=self.name, score=0.9 if proc.returncode == 0 else 0.0)

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        dest = ws.raw_dir / f"{source.id}-repo"
        if dest.exists():
            shutil.rmtree(dest)
        proc = subprocess.run(["git", "clone", "--depth", "1", source.location, str(dest)],
                              capture_output=True, timeout=300)
        if proc.returncode != 0:
            raise ValueError(f"git clone failed: {proc.stderr.decode(errors='replace')[-300:]}")
        commit = subprocess.run(["git", "-C", str(dest), "rev-parse", "HEAD"],
                                capture_output=True, timeout=30,
                                text=True).stdout.strip()
        source.options["pin_commit"] = commit
        blob = _blob_base(source.location, commit)

        def url_for(f: Path) -> str:
            rel = f.relative_to(dest).as_posix()
            return f"{blob}{rel}" if blob else f"{source.location}#{rel}"

        globs = source.options.get("include") or DEFAULT_GLOBS
        files = sorted({f for g in globs for f in dest.glob(g) if f.is_file()})
        openapi = OpenAPIAdapter()
        docs: list[RawDoc] = []
        for f in files:
            if f.suffix in {".json", ".yaml", ".yml"}:
                sub = Source(id=source.id, location=str(f), adapter="openapi")
                try:
                    raw = openapi.ingest(sub, ws)
                except ValueError:
                    ws.report.notes.append(f"skipped non-OpenAPI file in repo: {f.name}")
                    continue
                for d in raw:
                    d.source_url = d.source_url.replace(str(f), url_for(f))
                docs.extend(raw)
            elif f.suffix == ".md":
                text = f.read_text(encoding="utf-8", errors="replace")
                docs.append(RawDoc(raw_type="md-file", source_id=source.id,
                                   source_url=url_for(f), content=text,
                                   metadata={"title": _md_title(text, f.stem)}))
        return docs
```

- [ ] **Step 4: Rodar** — PASS (4); suíte verde.

- [ ] **Step 5: Commit**

```bash
git add rag_skill/adapters/gitrepo.py tests/conftest.py tests/test_gitrepo_adapter.py
git commit -m "feat: git repo adapter (shallow clone, blob URLs, commit pin)"
```

---

### Task 7: Roteamento no CLI + E2E multi-fonte

**Files:**
- Modify: `rag_skill/cli.py`
- Test: `tests/test_build_multisource_e2e.py`

**Interfaces:**
- Produces: no `build`, ANTES do fluxo URL/detect existente, roteamento por tipo para cada `loc`:
  1. `loc.lower().endswith(".pdf")` (URL ou arquivo) ⇒ fonte `pdf` (adapter `PdfAdapter(session=session, engine=pdf_engine)`).
  2. `Path(loc).is_dir()` e não parece repo? ⇒ se `Path(loc, ".git").exists()` ⇒ `gitrepo`, senão `localfiles`.
  3. `re.search(r"github\.com|gitlab\.com|\.git$", loc)` ou `loc.startswith("git+")` (strip do prefixo) ⇒ `gitrepo` com `options={"include": [include] if include else None}` (filtrar None).
  4. senão: fluxo existente (spec direto / detect).
- Novas flags: `--pdf-engine auto|docling|poppler` (default auto), `--include GLOB` (repetível: `list[str]`, aplicada a fontes gitrepo).
- Ingest: fontes desses adapters entram ANTES do conteúdo web na lista (specs de gitrepo contribuem para `skip_slugs` como as demais operações — a computação de skip_slugs já varre `raw_docs` inteiro; garantir que o ingest desses adapters aconteça na fase de specs). Estrutura: classificar fontes em `spec_like` (openapi direto, pdf, gitrepo, localfiles) e `content_sources` (llmstxt/crawl); ingerir `spec_like` primeiro.
- `EXIT_PARTIAL`/mensagens: `ValueError` de pdf/gitrepo/localfiles ⇒ `typer.secho` + exit 1 (estrutural).

- [ ] **Step 1: Teste falhando** — `tests/test_build_multisource_e2e.py`:

```python
import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_build_pdf_plus_gitrepo(make_pdf, make_git_repo, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pdf, repo = make_pdf(), make_git_repo()
    result = runner.invoke(app, ["build", str(pdf), str(repo), "--name", "pix-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes",
                                 "--pdf-engine", "poppler"])
    assert result.exit_code == 0, result.output
    skill = tmp_path / "out" / "pix-docs"
    lock = json.loads((skill / "ragskill.lock.json").read_text())

    endpoint_files = [f for f in lock["files"] if "PUT-cob-txid" in f]
    assert len(endpoint_files) == 1                                # spec do repo
    concept_files = [f for f in lock["files"] if "guides/" in f]
    assert concept_files                                           # seções do PDF

    index = (skill / "INDEX.md").read_text()
    assert "## Endpoints" in index and "## Guides & Concepts" in index
    assert "1. Introducao" in index

    pins = {p["adapter"]: p for p in lock["sources"]}
    assert len(pins["gitrepo"]["commit"]) == 40
    assert "pdf" in pins

    ep = (skill / [f for f in lock["files"] if "PUT-cob-txid" in f][0]).read_text()
    assert "#operation/putCob" in ep or "openapi.yaml" in ep       # sourceUrl do repo


def test_build_local_folder(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    fixtures = Path(__file__).parent / "fixtures"
    folder = tmp_path / "pershing-like"
    folder.mkdir()
    shutil.copy(fixtures / "mini_synctera.json", folder / "swagger.json")
    (folder / "manual.md").write_text("# Manual\n\nOperating manual body.\n")
    result = runner.invoke(app, ["build", str(folder), "--name", "local-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    lock = json.loads((tmp_path / "out" / "local-docs" / "ragskill.lock.json").read_text())
    assert any("GET-accounts" in f for f in lock["files"])
    assert any("manual" in f for f in lock["files"])


def test_pdf_engine_docling_without_install_fails_clean(make_pdf, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", str(make_pdf()), "--name", "d-docs",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes",
                                 "--pdf-engine", "docling"])
    assert result.exit_code == 1
    assert "setup pdf" in result.output or "rag-skill[pdf]" in result.output
```

Run → FAIL.

- [ ] **Step 2: Implementar no `rag_skill/cli.py`**

Adicionar flags ao `build`:

```python
    pdf_engine: str = typer.Option("auto", "--pdf-engine", help="PDF engine: auto|docling|poppler"),
    include: list[str] = typer.Option(None, "--include", help="Glob(s) for git repo sources"),
```

No loop de fontes, antes do bloco de `--adapter`/probe direto:

```python
        from pathlib import Path as _P

        path_like = _P(loc)
        if loc.lower().endswith(".pdf"):
            spec_like.append(Source(id=_next_id(), location=loc, adapter="pdf"))
            continue
        if path_like.is_dir():
            kind = "gitrepo" if (path_like / ".git").exists() else "localfiles"
            spec_like.append(Source(id=_next_id(), location=loc, adapter=kind,
                                    options={"include": list(include)} if include else {}))
            continue
        if loc.startswith("git+") or re.search(r"github\.com|gitlab\.com|\.git$", loc):
            spec_like.append(Source(
                id=_next_id(), location=loc.removeprefix("git+"), adapter="gitrepo",
                options={"include": list(include)} if include else {}))
            continue
```

(renomear a lista `spec_sources` para `spec_like` OU manter o nome e só adicionar — manter `spec_sources` é aceitável; o plano usa `spec_like` como conceito.) Registry de ingest:

```python
        spec_adapters = {
            "openapi": openapi,
            "pdf": PdfAdapter(session=session, engine=pdf_engine),
            "gitrepo": GitRepoAdapter(),
            "localfiles": LocalFilesAdapter(),
        }
        for src in spec_sources:
            try:
                raw_docs.extend(spec_adapters[src.adapter].ingest(src, ws))
            except ValueError as exc:
                typer.secho(f"structural failure ingesting {src.location}: {exc}",
                            err=True, fg="red")
                raise typer.Exit(EXIT_STRUCTURAL)
```

(imports locais de PdfAdapter/GitRepoAdapter/LocalFilesAdapter junto aos demais.) A mensagem de erro para path local não-spec (“local html/pdf sources land in a later release”) deve ser atualizada: agora só dispara para ARQUIVO local que não é spec nem pdf — texto novo: `f"structural failure: {loc} is not a parseable OpenAPI spec, PDF, directory or git repo"`.

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_build_multisource_e2e.py -v` → PASS (3); `uv run pytest -q` → suíte TODA verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/cli.py tests/test_build_multisource_e2e.py
git commit -m "feat: source-type routing (pdf/gitrepo/localfiles) + multi-source builds"
```

---

## Self-Review (executado na escrita do plano)

1. **Cobertura da spec (escopo Plano 4):** §4.2 pdf (motores docling extra/fallback por fonte, split por heading, section namespacing, pin de versão, figuras anotadas, `setup pdf`) ✔; gitrepo (clone raso, include glob, blob URL, pin commit, $ref relativo via OpenAPIAdapter sobre arquivo local — jsonref resolve $refs relativos ao arquivo) ✔; localfiles ✔; multi-fonte (§5.1 merge por sourceId já existente; INDEX misto §7.1 já existente; roteamento §4.1 fontes não-URL) ✔; `--pdf-engine`/`--include` §8 ✔. Fora (registrado): parse de Sumário impresso do PDF (heurística de fonte cobre o caso; TOC-parse fica como melhoria), OCR, `--api-version all` sufixo `--v{n}`, sitemaps de repos não-github (blob URL genérico só p/ github; outros hosts usam `#rel`).
2. **Placeholders:** nenhum.
3. **Consistência de tipos:** `split_markdown_sections` compartilhado entre motores (ambos emitem markdown; só o plumber emite `<!-- page:N -->` — splitter tolera ausência); `source.options["pin_version"/"pin_commit"]` lidos em `normalize` (Task 4 altera; Tasks 4/6 escrevem); `make_pdf`/`make_git_repo` fixtures usadas nas Tasks 3/4/6/7; `RawDoc.source_url` é campo mutável (pydantic BaseModel sem frozen) — pós-processamento do gitrepo válido.
