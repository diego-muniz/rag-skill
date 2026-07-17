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


def test_update_does_not_report_lockfile(tmp_path):
    skill, _ = _build(SPEC_V1, "svc5-docs", tmp_path)
    result = update_skill(skill, force=False)
    all_reported = result["added"] + result["changed"] + result["removed"] + result["preserved"]
    assert "ragskill.lock.json" not in all_reported     # lockfile gerido à parte, fora do diff
    # e uma segunda rodada idempotente não reporta nada
    result2 = update_skill(skill, force=False)
    assert sum(len(v) for v in result2.values()) == 0


def test_update_preserves_content_source_files(tmp_path, monkeypatch):
    # skill com fonte openapi + uma fonte de conteúdo simulada no lockfile
    import json as _json
    skill, spec_file = _build(SPEC_V2, "svc6-docs", tmp_path)
    lock_path = skill / "ragskill.lock.json"
    lock = _json.loads(lock_path.read_text())
    # injeta um arquivo "de crawl" + uma source crawl no lock (simula skill mista)
    guide = skill / "guides" / "manual-guide.md"
    guide.parent.mkdir(parents=True, exist_ok=True)
    guide.write_text("---\nsourceUrl: https://x\n---\n\n## Source\nx\n")
    from rag_skill.docset import sha256_text
    lock["files"]["guides/manual-guide.md"] = sha256_text(guide.read_text())
    lock["sources"].append({"id": "s2", "kind": "crawl", "location": "https://x",
                            "adapter": "crawl", "fetched_at": ""})
    lock_path.write_text(_json.dumps(lock))
    result = update_skill(skill, force=False)
    assert guide.exists()                                  # NÃO deletado
    assert "guides/manual-guide.md" not in result["removed"]
    assert result.get("warnings")                          # avisou sobre fontes não reconstruídas
