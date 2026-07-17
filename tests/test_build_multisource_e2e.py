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


def test_invalid_pdf_engine_exits_4(make_pdf, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", str(make_pdf()), "--name", "x-docs",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes",
                                 "--pdf-engine", "popler"])
    assert result.exit_code == 4


def test_missing_pdf_path_clean_error(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", str(tmp_path / "nope.pdf"), "--name", "x-docs",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes",
                                 "--pdf-engine", "poppler"])
    assert result.exit_code == 1
    assert "structural failure" in result.output
    # deve ser mensagem limpa, não traceback
    assert "Traceback" not in result.output
