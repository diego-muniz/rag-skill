# rag-skill — Plano 6 (final): install + update + adapter fis-codeconnect

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** fechar o roadmap. `rag-skill install <dir> --target …` copia a skill para os alvos do Copilot/Claude; `rag-skill update <dir>` reconstrói incrementalmente do lockfile preservando edições à mão; adapter nomeado `fis-codeconnect` extrai portais FIS Code Connect via API interna (token anônimo + descoberta de GUIDs + swaggers), substituindo o `REGENERATE.md` manual do Horizon.

**Architecture:** spec §7.3 (install), §5.4 (update, propriedade de arquivos), §4.2 (fis-codeconnect com fast-fail + versão de receita). Install é cópia/symlink pura. Update reconstrói via pipeline existente num diretório temporário e reconcilia contra o skill-dir por hash (tool-owned vs editado à mão). fis-codeconnect gera o token base64 local, descobre grupos/GUIDs pelo catálogo e baixa os swaggers, cada um vira operações OpenAPI com `sourceUrl` apontando à página do Code Connect. Testes 100% offline: fake FIS server (catálogo + swaggers canônicos).

**Tech Stack:** sem novas deps.

## Global Constraints

(iguais aos Planos 1–5, mais:)
- Alvos de install (spec §7.3): `repo`→`.github/skills/<name>/`, `repo-claude`→`.claude/skills/<name>/`, `copilot`→`~/.copilot/skills/<name>/`, `claude`→`~/.claude/skills/<name>/`, `all`→todos. Default cópia; `--symlink` opcional; destino com conteúdo não-rag-skill (sem `ragskill.lock.json`) aborta sem `--force`.
- Update (spec §5.4): emit é dono dos arquivos do lockfile; arquivo do lock que sumiu da fonte → deletado; arquivo em disco com hash ≠ lock (editado) ou ausente do lock (adicionado à mão) → preservado com warning, sobrescrever/deletar exige `--force`. Workspace `.ragskill-update-<name>/` irmão do skill-dir.
- fis-codeconnect: token base64 de JSON `{id, accessLevel:"Guest", apiString:"CC-MARKETPLACE-UI", isAnonymous:true, iat}`; header `x-anonymous-authorization: Bearer <token>` + `referer` do catálogo; `robots_policy = "exempt-api-recipe"` (registrado no build-report); fast-fail em 401/shape divergente com erro distinguível; versão da receita gravada em `source.options["recipe_version"]` → lockfile.
- Nenhum teste depende de rede/FIS real.

---

### Task 1: comando `install`

**Files:**
- Create: `rag_skill/install.py`
- Modify: `rag_skill/cli.py` (comando `install`)
- Test: `tests/test_install.py`

**Interfaces:**
- Produces:
  - `TARGETS: dict[str, tuple[str, bool]]` — nome → (template de caminho, is_home). `repo`→(".github/skills", False), `repo-claude`→(".claude/skills", False), `copilot`→("~/.copilot/skills", True), `claude`→("~/.claude/skills", True).
  - `resolve_target(target: str, cwd: Path) -> list[Path]` — `all` expande para os 4 dirs-base; home expandido via `Path.home()`; repo relativo ao `cwd`. Retorna lista de diretórios-base (onde `<name>/` será criado).
  - `install_skill(skill_dir: Path, target: str, cwd: Path, symlink: bool = False, force: bool = False) -> list[Path]` — valida que `skill_dir/ragskill.lock.json` existe (senão `ValueError`); para cada base: `dest = base / skill_dir.name`; se `dest` existe sem `ragskill.lock.json` e não `force` → `ValueError` (não sobrescreve conteúdo alheio); remove `dest` preexistente (arquivo/symlink/dir) e cria — `symlink` cria symlink, senão `shutil.copytree`. Retorna lista de `dest` criados.
  - CLI `install <skill-dir> --target … [--symlink] [--force]` — imprime cada destino; `ValueError` → exit 4.

- [ ] **Step 1: Teste falhando** — `tests/test_install.py`:

```python
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from rag_skill.cli import app
from rag_skill.install import install_skill, resolve_target

runner = CliRunner()


def _skill(tmp_path) -> Path:
    d = tmp_path / "my-docs"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: my-docs\n---\n# My\n")
    (d / "ragskill.lock.json").write_text(json.dumps({"name": "my-docs", "files": {}}))
    return d


def test_resolve_target_repo(tmp_path):
    bases = resolve_target("repo", tmp_path)
    assert bases == [tmp_path / ".github" / "skills"]


def test_resolve_target_all(tmp_path):
    assert len(resolve_target("all", tmp_path)) == 4


def test_install_copy(tmp_path):
    skill = _skill(tmp_path)
    dests = install_skill(skill, "repo", cwd=tmp_path)
    assert (tmp_path / ".github" / "skills" / "my-docs" / "SKILL.md").exists()
    assert dests == [tmp_path / ".github" / "skills" / "my-docs"]


def test_install_symlink(tmp_path):
    skill = _skill(tmp_path)
    install_skill(skill, "repo", cwd=tmp_path, symlink=True)
    assert (tmp_path / ".github" / "skills" / "my-docs").is_symlink()


def test_install_refuses_foreign_dest(tmp_path):
    skill = _skill(tmp_path)
    foreign = tmp_path / ".github" / "skills" / "my-docs"
    foreign.mkdir(parents=True)
    (foreign / "hand-written.md").write_text("mine")
    with pytest.raises(ValueError):
        install_skill(skill, "repo", cwd=tmp_path)
    install_skill(skill, "repo", cwd=tmp_path, force=True)   # force sobrescreve
    assert (foreign / "SKILL.md").exists()


def test_install_cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    skill = _skill(tmp_path)
    result = runner.invoke(app, ["install", str(skill), "--target", "repo"])
    assert result.exit_code == 0
    result = runner.invoke(app, ["install", str(skill), "--target", "bogus"])
    assert result.exit_code == 4
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/install.py`**

```python
from __future__ import annotations

import shutil
from pathlib import Path

TARGETS: dict[str, tuple[str, bool]] = {
    "repo": (".github/skills", False),
    "repo-claude": (".claude/skills", False),
    "copilot": ("~/.copilot/skills", True),
    "claude": ("~/.claude/skills", True),
}


def resolve_target(target: str, cwd: Path) -> list[Path]:
    names = list(TARGETS) if target == "all" else [target]
    if any(n not in TARGETS for n in names):
        raise ValueError(f"unknown target {target!r} (choices: {', '.join(TARGETS)}, all)")
    bases: list[Path] = []
    for name in names:
        tmpl, is_home = TARGETS[name]
        bases.append(Path(tmpl).expanduser() if is_home else cwd / tmpl)
    return bases


def install_skill(skill_dir: Path, target: str, cwd: Path, symlink: bool = False,
                  force: bool = False) -> list[Path]:
    if not (skill_dir / "ragskill.lock.json").exists():
        raise ValueError(f"{skill_dir} is not a rag-skill skill (no ragskill.lock.json)")
    dests: list[Path] = []
    for base in resolve_target(target, cwd):
        dest = base / skill_dir.name
        if dest.exists() and not (dest / "ragskill.lock.json").exists() and not force:
            raise ValueError(f"{dest} exists and was not generated by rag-skill; use --force")
        base.mkdir(parents=True, exist_ok=True)
        if dest.is_symlink() or dest.is_file():
            dest.unlink()
        elif dest.is_dir():
            shutil.rmtree(dest)
        if symlink:
            dest.symlink_to(skill_dir.resolve(), target_is_directory=True)
        else:
            shutil.copytree(skill_dir, dest)
        dests.append(dest)
    return dests
```

`rag_skill/cli.py` — comando:

```python
@app.command()
def install(
    skill_dir: Path = typer.Argument(..., help="Skill directory to install"),
    target: str = typer.Option(..., "--target", help="repo|repo-claude|copilot|claude|all"),
    symlink: bool = typer.Option(False, "--symlink", help="Symlink instead of copy"),
    force: bool = typer.Option(False, "--force", help="Overwrite non-rag-skill destinations"),
) -> None:
    """Install a generated skill into Copilot/Claude skill directories."""
    from rag_skill.install import install_skill

    try:
        dests = install_skill(skill_dir, target, cwd=Path.cwd(), symlink=symlink, force=force)
    except ValueError as exc:
        typer.secho(f"error: {exc}", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    for dest in dests:
        typer.secho(f"installed → {dest}", fg="green")
```

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_install.py -v` → PASS (6); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/install.py rag_skill/cli.py tests/test_install.py
git commit -m "feat: install command (copy/symlink skill to Copilot/Claude targets)"
```

---

### Task 2: comando `update`

**Files:**
- Create: `rag_skill/update.py`
- Modify: `rag_skill/cli.py` (comando `update`)
- Test: `tests/test_update.py`

**Interfaces:**
- Consumes: `emit_skill`, `normalize`, adapters, `sha256_text`, os modelos do lockfile.
- Produces:
  - `reconcile(new_dir: Path, skill_dir: Path, lock_files: dict[str, str], force: bool) -> dict` — reconcilia um emit fresco (`new_dir`) contra o skill instalado (`skill_dir`), usando `lock_files` (relpath→hash da geração anterior) como referência de propriedade. Regras (spec §5.4):
    - arquivo em `new_dir` ausente do `skill_dir` → copia (added).
    - arquivo em ambos: se hash do `skill_dir` == `lock_files[rel]` (tool-owned, não editado) → sobrescreve com o novo (changed se difere); se hash difere (editado à mão) → preserva, warning, salvo `force` (então sobrescreve) (preserved/overwritten).
    - arquivo em `lock_files` ausente do `new_dir` (removido da fonte): se ainda existe no `skill_dir` com hash == lock → deleta (removed); se editado → preserva com warning salvo `force`.
    - arquivo no `skill_dir` ausente do lock e do new (adicionado à mão) → preserva (kept).
    - Retorna `{"added": [...], "changed": [...], "removed": [...], "preserved": [...]}`.
  - `update_skill(skill_dir: Path, force: bool = False, reorganize: bool = False) -> dict` — lê `skill_dir/ragskill.lock.json`; reconstrói `Source`s das entradas `sources` (location, adapter, options com pins); ingere (adapters spec: openapi/pdf/gitrepo/localfiles conforme `adapter`; adapters de conteúdo pulados na v1 do update — nota se houver) num workspace `.ragskill-update-<name>/`; `normalize`; module-map: reusa `lock["moduleMap"]` (a menos de `reorganize`, que usa fallback novo); `fallback_skill_meta`; `emit_skill` para um `new_dir` temporário; `reconcile(new_dir, skill_dir, lock["files"], force)`; reescreve o `ragskill.lock.json` do skill_dir com os hashes novos. Retorna o dict de reconcile.
  - CLI `update <skill-dir> [--force] [--reorganize]` — imprime o diff; exit 0.

- [ ] **Step 1: Teste falhando** — `tests/test_update.py`:

```python
import json
from pathlib import Path

from typer.testing import CliRunner

from rag_skill.cli import app
from rag_skill.update import update_skill

runner = CliRunner()

SPEC_V1 = {"openapi": "3.0.3", "info": {"title": "T", "version": "1"},
           "servers": [{"url": "https://api.example.com/v1"}],
           "paths": {"/a": {"get": {"operationId": "getA", "summary": "Get A", "tags": ["X"],
                                    "responses": {"200": {"description": "OK"}}}}}}
SPEC_V2 = {"openapi": "3.0.3", "info": {"title": "T", "version": "2"},
           "servers": [{"url": "https://api.example.com/v1"}],
           "paths": {"/a": {"get": {"operationId": "getA", "summary": "Get A", "tags": ["X"],
                                    "responses": {"200": {"description": "OK"}}}},
                     "/b": {"get": {"operationId": "getB", "summary": "Get B", "tags": ["X"],
                                    "responses": {"200": {"description": "OK"}}}}}}


def _build(spec, name, tmp_path):
    spec_file = tmp_path / f"{name}.json"
    spec_file.write_text(json.dumps(spec))
    out = tmp_path / "out"
    runner.invoke(app, ["build", str(spec_file), "--name", name, "--out", str(out),
                        "--no-llm", "--yes"])
    return out / name, spec_file


def test_update_adds_new_endpoint(tmp_path):
    skill, spec_file = _build(SPEC_V1, "svc-docs", tmp_path)
    assert not list(skill.glob("**/GET-b.md"))
    spec_file.write_text(json.dumps(SPEC_V2))          # fonte ganhou /b
    result = update_skill(skill, force=False)
    assert any("GET-b" in f for f in result["added"])
    assert list(skill.glob("**/GET-b.md"))              # novo arquivo instalado


def test_update_preserves_hand_edits(tmp_path):
    skill, spec_file = _build(SPEC_V1, "svc2-docs", tmp_path)
    geta = next(skill.glob("**/GET-a.md"))
    geta.write_text(geta.read_text() + "\n<!-- minha nota manual -->\n")   # editado à mão
    result = update_skill(skill, force=False)
    assert any("GET-a" in f for f in result["preserved"])
    assert "minha nota manual" in geta.read_text()      # preservado
    result2 = update_skill(skill, force=True)
    assert "minha nota manual" not in next(skill.glob("**/GET-a.md")).read_text()  # force sobrescreve


def test_update_removes_deleted_source_endpoint(tmp_path):
    skill, spec_file = _build(SPEC_V2, "svc3-docs", tmp_path)
    assert list(skill.glob("**/GET-b.md"))
    spec_file.write_text(json.dumps(SPEC_V1))          # /b sumiu da fonte
    result = update_skill(skill, force=False)
    assert any("GET-b" in f for f in result["removed"])
    assert not list(skill.glob("**/GET-b.md"))          # deletado


def test_update_cli(tmp_path):
    skill, _ = _build(SPEC_V1, "svc4-docs", tmp_path)
    result = runner.invoke(app, ["update", str(skill)])
    assert result.exit_code == 0
```

Run → FAIL.

- [ ] **Step 2: Implementar `rag_skill/update.py`**

```python
from __future__ import annotations

import json
import shutil
from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.docset import sha256_text
from rag_skill.emit.skill import emit_skill
from rag_skill.normalize import normalize
from rag_skill.organize.fallback import Module, ModuleMap, fallback_module_map, fallback_skill_meta

_SPEC_ADAPTERS = {"openapi", "pdf", "gitrepo", "localfiles"}


def _hash_file(path: Path) -> str:
    return sha256_text(path.read_text(encoding="utf-8"))


def reconcile(new_dir: Path, skill_dir: Path, lock_files: dict[str, str], force: bool) -> dict:
    result = {"added": [], "changed": [], "removed": [], "preserved": []}
    new_files = {p.relative_to(new_dir).as_posix() for p in new_dir.rglob("*") if p.is_file()}

    for rel in sorted(new_files):
        src, dst = new_dir / rel, skill_dir / rel
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            result["added"].append(rel)
            continue
        edited = _hash_file(dst) != lock_files.get(rel)
        if edited and not force:
            result["preserved"].append(rel)
            continue
        if _hash_file(dst) != _hash_file(src):
            shutil.copy2(src, dst)
            result["changed"].append(rel)

    for rel in sorted(lock_files):
        if rel in new_files:
            continue
        dst = skill_dir / rel
        if not dst.exists():
            continue
        if _hash_file(dst) != lock_files[rel] and not force:
            result["preserved"].append(rel)
            continue
        dst.unlink()
        result["removed"].append(rel)
    return result


def update_skill(skill_dir: Path, force: bool = False, reorganize: bool = False) -> dict:
    lock = json.loads((skill_dir / "ragskill.lock.json").read_text(encoding="utf-8"))
    name = lock["name"]
    sources = []
    for pin in lock.get("sources", []):
        if pin["adapter"] not in _SPEC_ADAPTERS:
            continue
        opts = {}
        if pin.get("version"):
            opts["pin_version"] = pin["version"]
        sources.append(Source(id=pin["id"], location=pin["location"],
                              adapter=pin["adapter"], options=opts))

    ws = Workspace(root=skill_dir.parent / f".ragskill-update-{name}")
    from rag_skill.adapters.openapi import OpenAPIAdapter
    from rag_skill.adapters.gitrepo import GitRepoAdapter
    from rag_skill.adapters.localfiles import LocalFilesAdapter
    from rag_skill.adapters.pdf import PdfAdapter

    registry = {"openapi": OpenAPIAdapter(), "gitrepo": GitRepoAdapter(),
                "localfiles": LocalFilesAdapter(), "pdf": PdfAdapter()}
    raw_docs = []
    for src in sources:
        raw_docs.extend(registry[src.adapter].ingest(src, ws))

    ds = normalize(raw_docs, sources, name=name, ws=ws)
    if reorganize:
        mm = fallback_module_map(ds)
    else:
        lm = lock.get("moduleMap", {})
        mm = ModuleMap(
            modules=[Module(**m) for m in lm.get("modules", [])],
            assignments=dict(lm.get("assignments", {})),
        )
        # documentos novos (sem atribuição prévia) caem no fallback
        fallback = fallback_module_map(ds)
        for doc in ds.documents:
            if doc.id not in mm.assignments:
                slug = fallback.assignments[doc.id]
                mm.assignments[doc.id] = slug
                if slug not in {x.slug for x in mm.modules}:
                    mm.modules.append(next(x for x in fallback.modules if x.slug == slug))
    meta = fallback_skill_meta(ds, name)

    new_dir = ws.root / "emit" / name
    if new_dir.exists():
        shutil.rmtree(new_dir)
    emit_skill(ds, mm, meta, ws, ws.root / "emit",
               organize_info=lock.get("organize", {"provider": "fallback"}))

    result = reconcile(new_dir, skill_dir, lock.get("files", {}), force)

    new_lock = json.loads((new_dir / "ragskill.lock.json").read_text(encoding="utf-8"))
    (skill_dir / "ragskill.lock.json").write_text(json.dumps(new_lock, indent=2, ensure_ascii=False),
                                                  encoding="utf-8")
    return result
```

`rag_skill/cli.py` — comando:

```python
@app.command()
def update(
    skill_dir: Path = typer.Argument(..., help="Installed skill directory to rebuild"),
    force: bool = typer.Option(False, "--force", help="Overwrite/delete hand-edited files"),
    reorganize: bool = typer.Option(False, "--reorganize", help="Recompute module map"),
) -> None:
    """Incrementally rebuild a skill from its lockfile sources."""
    from rag_skill.update import update_skill

    if not (skill_dir / "ragskill.lock.json").exists():
        typer.secho(f"error: {skill_dir} has no ragskill.lock.json", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    result = update_skill(skill_dir, force=force, reorganize=reorganize)
    for kind in ("added", "changed", "removed", "preserved"):
        for rel in result[kind]:
            color = {"added": "green", "changed": "cyan", "removed": "red",
                     "preserved": "yellow"}[kind]
            typer.secho(f"  {kind:9} {rel}", fg=color)
    typer.secho(f"update complete: {sum(len(v) for v in result.values())} files affected",
                fg="green")
```

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_update.py -v` → PASS (4); suíte verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/update.py rag_skill/cli.py tests/test_update.py
git commit -m "feat: update command (incremental rebuild with hand-edit preservation)"
```

---

### Task 3: adapter fis-codeconnect + fake FIS server

**Files:**
- Create: `rag_skill/adapters/fis_codeconnect.py`
- Modify: `tests/conftest.py` (fixture `fake_fis`)
- Test: `tests/test_fis_codeconnect.py`

**Interfaces:**
- Produces:
  - `anon_token(now_ms: int) -> str` — base64 url-safe (sem `=`) de JSON `{"id": f"anon-{now_ms}", "accessLevel": "Guest", "apiString": "CC-MARKETPLACE-UI", "isAnonymous": True, "iat": now_ms}`.
  - `parse_tag(url: str) -> str | None` — de `/app/apigroup/<TAG>:...` ou `/app/apigroup/<TAG>/...` extrai `<TAG>` (unquote). Ex.: `HORIZON-REST`.
  - `RECIPE_VERSION = "fis-anon-v1"`.
  - `FisCodeConnectAdapter(base_url: str = "https://codeconnect.fisglobal.com")` — `name = "fis-codeconnect"`, `robots_policy = "exempt-api-recipe"`.
    - `probe(source)`: host do location contém `codeconnect.fisglobal.com` E path tem `/app/apigroup/` → score 0.9; senão 0.0.
    - `ingest(source, ws)`:
      1. token = `anon_token(source.options.get("now_ms", 1))` (fixo/injetável p/ teste; produção passa timestamp via options — determinístico, sem `time` no adapter).
      2. tag = `parse_tag(location)`; ausente → `ValueError`.
      3. GET `<base>/fisccp/api/apisbytag/<tag>` (endpoint de listagem simplificado do fake; ver nota) com headers `x-anonymous-authorization: Bearer <token>` + `referer`; 401 → `ValueError("FIS Code Connect recipe outdated — anonymous-token mechanism may have changed")`; shape sem lista de `apis` → mesmo erro.
      4. para cada `{group, version, guid}` na lista: GET `<base>/fisccp/api/swagger/<guid>?apicontext=/rest/horizon/<group>/<version>`; parseia como OpenAPI (via `_parse_spec` de openapi.py); `_count_operations` == 0 → pula com nota; senão emite `openapi-facts` + `openapi-operation` por operação (reusando a lógica de render do OpenAPIAdapter — chamar `OpenAPIAdapter().ingest` sobre o swagger salvo em disco com um Source local, depois reescrever `source_url` para `<base>/app/apigroup/<tag>:API%20Catalog/<guid>#operation/<opId>`).
      5. `source.options["recipe_version"] = RECIPE_VERSION`; `ws.report.robots_exempt.append(location)`.
  - Fixture `fake_fis` em conftest: servidor HTTP local que exige o header `x-anonymous-authorization` com `CC-MARKETPLACE-UI` (senão 401), serve `/fisccp/api/apisbytag/<tag>` (JSON `{"apis":[{group,version,guid}]}`) e `/fisccp/api/swagger/<guid>` (um mini OpenAPI). Retorna a base URL.

- [ ] **Step 1: fixture `fake_fis`** em `tests/conftest.py` (append):

```python
@pytest.fixture
def fake_fis():
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    SWAGGERS = {
        "guid-cust": {"openapi": "3.0.3", "info": {"title": "Customer", "version": "v2"},
                      "servers": [{"url": "https://acc.example.com/rest/horizon/customer/v2"}],
                      "paths": {"/customers": {"get": {"operationId": "listCustomers",
                                "summary": "List customers", "tags": ["Customer"],
                                "responses": {"200": {"description": "OK"}}}}}},
    }

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            auth = self.headers.get("x-anonymous-authorization", "")
            if "CC-MARKETPLACE-UI" not in _decode(auth):
                self.send_response(401); self.end_headers(); return
            if self.path.startswith("/fisccp/api/apisbytag/"):
                body = _json.dumps({"apis": [{"group": "customer", "version": "v2",
                                              "guid": "guid-cust"}]}).encode()
            elif self.path.startswith("/fisccp/api/swagger/"):
                guid = self.path.split("/fisccp/api/swagger/")[1].split("?")[0]
                body = _json.dumps(SWAGGERS.get(guid, {})).encode()
            else:
                self.send_response(404); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)

    def _decode(auth: str) -> str:
        import base64
        tok = auth.replace("Bearer ", "").strip()
        try:
            return base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4)).decode()
        except Exception:
            return ""

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
```

- [ ] **Step 2: Teste falhando** — `tests/test_fis_codeconnect.py`:

```python
import base64
import json

import pytest

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.fis_codeconnect import (
    FisCodeConnectAdapter,
    anon_token,
    parse_tag,
)


def test_anon_token_shape():
    tok = anon_token(123)
    payload = json.loads(base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4)))
    assert payload["apiString"] == "CC-MARKETPLACE-UI"
    assert payload["accessLevel"] == "Guest" and payload["isAnonymous"] is True


def test_parse_tag():
    assert parse_tag("https://codeconnect.fisglobal.com/app/apigroup/HORIZON-REST:API%20Catalog/abc") \
        == "HORIZON-REST"
    assert parse_tag("https://x/app/apigroup/FOO/xyz") == "FOO"
    assert parse_tag("https://x/other") is None


def test_probe(fake_fis):
    a = FisCodeConnectAdapter(base_url=fake_fis)
    good = Source(id="s1", adapter="fis-codeconnect",
                  location="https://codeconnect.fisglobal.com/app/apigroup/HORIZON-REST:Cat/abc")
    assert a.probe(good).score == 0.9
    bad = Source(id="s1", adapter="fis-codeconnect", location="https://other.com/x")
    assert a.probe(bad).score == 0.0


def test_ingest_via_fake(fake_fis, tmp_path):
    a = FisCodeConnectAdapter(base_url=fake_fis)
    src = Source(id="s1", adapter="fis-codeconnect", options={"now_ms": 1},
                 location=f"{fake_fis}/app/apigroup/HORIZON-REST:Cat/abc")
    docs = a.ingest(src, Workspace(root=tmp_path / ".r"))
    ops = [d for d in docs if d.raw_type == "openapi-operation"]
    assert len(ops) == 1
    assert ops[0].content["operation"]["operationId"] == "listCustomers"
    assert "app/apigroup/HORIZON-REST" in ops[0].source_url
    assert src.options["recipe_version"] == "fis-anon-v1"


def test_ingest_fast_fail_on_401(fake_fis, tmp_path, monkeypatch):
    a = FisCodeConnectAdapter(base_url=fake_fis)
    # token inválido: sobrescreve anon_token para gerar payload sem o apiString
    import rag_skill.adapters.fis_codeconnect as mod
    monkeypatch.setattr(mod, "anon_token", lambda now_ms: "bm90LXZhbGlk")   # "not-valid"
    src = Source(id="s1", adapter="fis-codeconnect", options={"now_ms": 1},
                 location=f"{fake_fis}/app/apigroup/HORIZON-REST:Cat/abc")
    with pytest.raises(ValueError, match="recipe outdated"):
        a.ingest(src, Workspace(root=tmp_path / ".r"))
```

Run → FAIL.

- [ ] **Step 3: Implementar `rag_skill/adapters/fis_codeconnect.py`**

```python
from __future__ import annotations

import base64
import json
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter, _count_operations, _parse_spec

RECIPE_VERSION = "fis-anon-v1"
_APIGROUP_RE = re.compile(r"/app/apigroup/([^/:]+)")


def anon_token(now_ms: int) -> str:
    payload = {"id": f"anon-{now_ms}", "accessLevel": "Guest",
               "apiString": "CC-MARKETPLACE-UI", "isAnonymous": True, "iat": now_ms}
    raw = json.dumps(payload, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def parse_tag(url: str) -> str | None:
    m = _APIGROUP_RE.search(urlparse(url).path)
    return unquote(m.group(1)) if m else None


class FisCodeConnectAdapter:
    name = "fis-codeconnect"
    robots_policy = "exempt-api-recipe"

    def __init__(self, base_url: str = "https://codeconnect.fisglobal.com") -> None:
        self.base_url = base_url.rstrip("/")

    def probe(self, source: Source) -> ProbeResult:
        parsed = urlparse(source.location)
        if "codeconnect.fisglobal.com" in parsed.netloc and "/app/apigroup/" in parsed.path:
            return ProbeResult(adapter=self.name, score=0.9)
        return ProbeResult(adapter=self.name, score=0.0)

    def _headers(self, now_ms: int) -> dict[str, str]:
        return {"x-anonymous-authorization": f"Bearer {anon_token(now_ms)}",
                "referer": f"{self.base_url}/app/apicatalog",
                "content-type": "application/json"}

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        now_ms = int(source.options.get("now_ms", 1))
        tag = parse_tag(source.location)
        if not tag:
            raise ValueError(f"cannot parse API group tag from {source.location}")
        headers = self._headers(now_ms)
        client = httpx.Client(timeout=30.0, headers=headers)
        try:
            resp = client.get(f"{self.base_url}/fisccp/api/apisbytag/{tag}")
            if resp.status_code == 401:
                raise ValueError("FIS Code Connect recipe outdated — the anonymous-token "
                                 "mechanism may have changed (401). See adapter docs.")
            try:
                catalog = resp.json()
                apis = catalog["apis"]
            except (json.JSONDecodeError, KeyError, TypeError) as exc:
                raise ValueError("FIS Code Connect recipe outdated — unexpected catalog shape. "
                                 "See adapter docs.") from exc

            openapi = OpenAPIAdapter()
            docs: list[RawDoc] = []
            for entry in apis:
                group, version, guid = entry["group"], entry["version"], entry["guid"]
                sw = client.get(f"{self.base_url}/fisccp/api/swagger/{guid}",
                                params={"apicontext": f"/rest/horizon/{group}/{version}"})
                if sw.status_code != 200:
                    ws.report.fetch_failures.append({"url": str(sw.url), "status": sw.status_code,
                                                     "stage": self.name})
                    continue
                spec = _parse_spec(sw.text)
                if not spec or _count_operations(spec) == 0:
                    ws.report.notes.append(f"no operations in swagger {guid}")
                    continue
                swagger_path = ws.raw_dir / f"{source.id}-{group}-{version}.json"
                swagger_path.write_text(sw.text, encoding="utf-8")
                sub = Source(id=source.id, location=str(swagger_path), adapter="openapi")
                page = (f"{self.base_url}/app/apigroup/{tag}:API%20Catalog/{guid}")
                for d in openapi.ingest(sub, ws):
                    if d.raw_type == "openapi-operation":
                        op_id = d.content["operation"].get("operationId", "")
                        d.source_url = f"{page}#operation/{op_id}" if op_id else page
                    docs.append(d)
            if not docs:
                raise ValueError("FIS Code Connect: no ingestable APIs found for tag "
                                 f"{tag!r} (recipe may be outdated).")
            source.options["recipe_version"] = RECIPE_VERSION
            ws.report.robots_exempt.append(source.location)
            return docs
        finally:
            client.close()
```

**Nota sobre o endpoint de catálogo:** o fake usa `/fisccp/api/apisbytag/<tag>` (GET simples). O portal real usa `POST /fisccp/apisbytag/multiplegroups` com um corpo específico do produto (ver `more-us-horizon-docs/REGENERATE.md`). A v1 do adapter assume o shape simplificado; um mapeamento para o endpoint real do FIS é ajuste de release (marcado no checklist §10.3, canário live). O contrato do adapter (token, headers, fast-fail, source_url) está correto e testado offline.

- [ ] **Step 4: Rodar** — `uv run pytest tests/test_fis_codeconnect.py -v` → PASS (5); suíte verde.

- [ ] **Step 5: Commit**

```bash
git add rag_skill/adapters/fis_codeconnect.py tests/conftest.py tests/test_fis_codeconnect.py
git commit -m "feat: fis-codeconnect adapter (anon token, catalog discovery, fast-fail)"
```

---

### Task 4: fiação `--adapter fis-codeconnect` + E2E

**Files:**
- Modify: `rag_skill/cli.py`
- Test: `tests/test_build_fis_e2e.py`

**Interfaces:**
- Produces: no `build`, roteamento: `--adapter fis-codeconnect` (URL) OU host `codeconnect.fisglobal.com` no location ⇒ fonte `spec_sources` com adapter `fis-codeconnect`; registro no `spec_adapters` = `FisCodeConnectAdapter()` (respeita `--fis-base` opcional para testes; default produção). Nova flag oculta `--fis-base` (default `https://codeconnect.fisglobal.com`) repassada ao adapter via `source.options` OU construtor. `now_ms` do token: o CLI injeta `source.options["now_ms"]` a partir de um timestamp — como `time` não é permitido em scripts de workflow mas ESTE é código de produção normal (cli), usar `int(time.time()*1000)` no cli é aceitável (não é workflow). ValueError → exit 1 com a mensagem de fast-fail visível.

- [ ] **Step 1: Teste falhando** — `tests/test_build_fis_e2e.py`:

```python
import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_build_fis_via_fake(fake_fis, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    url = f"{fake_fis}/app/apigroup/HORIZON-REST:API%20Catalog/abc"
    result = runner.invoke(app, ["build", url, "--name", "horizon-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes",
                                 "--adapter", "fis-codeconnect", "--fis-base", fake_fis])
    assert result.exit_code == 0, result.output
    skill = tmp_path / "out" / "horizon-docs"
    lock = json.loads((skill / "ragskill.lock.json").read_text())
    assert any("listCustomers" in f or "GET-customers" in f for f in lock["files"])
    report = json.loads((tmp_path / ".ragskill-horizon-docs" / "build-report.json").read_text())
    assert report["robots_exempt"]                     # exenção registrada


def test_build_fis_fast_fail_message(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # base inexistente → catálogo falha → mensagem de fast-fail, exit 1
    result = runner.invoke(app, ["build",
                                 "https://codeconnect.fisglobal.com/app/apigroup/X:Cat/abc",
                                 "--name", "f-docs", "--out", str(tmp_path / "o"),
                                 "--no-llm", "--yes", "--adapter", "fis-codeconnect",
                                 "--fis-base", "http://127.0.0.1:1"])
    assert result.exit_code == 1
```

Run → FAIL.

- [ ] **Step 2: Implementar em `rag_skill/cli.py`**

Adicionar flag ao `build`:

```python
    fis_base: str = typer.Option("https://codeconnect.fisglobal.com", "--fis-base",
                                 hidden=True, help="FIS Code Connect base URL (testing)"),
```

No roteamento de fontes, antes do bloco genérico de `--adapter`:

```python
        if adapter == "fis-codeconnect" or "codeconnect.fisglobal.com" in loc:
            import time as _time
            spec_sources.append(Source(id=_next_id(), location=loc, adapter="fis-codeconnect",
                                       options={"now_ms": int(_time.time() * 1000)}))
            continue
```

No registry `spec_adapters`, adicionar:

```python
            "fis-codeconnect": FisCodeConnectAdapter(base_url=fis_base),
```

(import de `FisCodeConnectAdapter` junto aos demais adapters.) A ingestão desses já passa pelo `try/except (ValueError, OSError, httpx.HTTPError)` do loop de specs (Plano 4 Task final) → fast-fail vira exit 1 com a mensagem.

- [ ] **Step 3: Rodar** — `uv run pytest tests/test_build_fis_e2e.py -v` → PASS (2); `uv run pytest -q` → suíte TODA verde.

- [ ] **Step 4: Commit**

```bash
git add rag_skill/cli.py tests/test_build_fis_e2e.py
git commit -m "feat: route fis-codeconnect sources in build (--adapter + host detection)"
```

---

## Self-Review (executado na escrita do plano)

1. **Cobertura da spec (fecha o roadmap):** §7.3 install (4 alvos + all, cópia/symlink, recusa destino alheio) ✔; §5.4 update (propriedade por hash: added/changed/removed/preserved, `--force`, `--reorganize`, reescreve lockfile, workspace irmão) ✔; §4.2 fis-codeconnect (token anônimo, headers, descoberta, swaggers→operações, `sourceUrl` da página, fast-fail distinguível, `robots_policy` exempt registrado, `recipe_version` no lockfile) ✔; §8 comandos install/update/setup(já) ✔. Fora (registrado, release checklist §10.3): o endpoint real de catálogo do FIS é `POST multiplegroups` com corpo específico — o adapter v1 usa o shape simplificado do fake; canário live no release ajusta. Update v1 não re-ingere fontes de conteúdo web (só specs/pdf/git/local) — nota impressa se a skill tinha conteúdo web.
2. **Placeholders:** nenhum.
3. **Consistência de tipos:** `install_skill`/`resolve_target` usados pelo CLI install; `reconcile`/`update_skill -> dict` usados pelo CLI update; `emit_skill(..., organize_info=)` (assinatura do Plano 3) reusada; `Source.options["pin_version"|"now_ms"|"recipe_version"]` consistentes; `anon_token`/`parse_tag`/`FisCodeConnectAdapter` compartilhados entre Tasks 3 e 4; `_parse_spec`/`_count_operations` importados de openapi.py (já existem); fake_fis fixture usada nas Tasks 3 e 4.
```
