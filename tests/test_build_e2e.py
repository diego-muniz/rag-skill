import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_build_end_to_end(mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "skills"
    result = runner.invoke(app, ["build", str(mini_spec_path),
                                 "--name", "mini-docs", "--out", str(out), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    skill = out / "mini-docs"
    assert (skill / "SKILL.md").exists()
    lock = json.loads((skill / "ragskill.lock.json").read_text())
    assert lock["name"] == "mini-docs"
    assert "4 endpoints" in result.output or "endpoint" in result.output


def test_build_invalid_source_exits_1(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    bad = tmp_path / "x.json"
    bad.write_text('{"not": "a spec"}')
    result = runner.invoke(app, ["build", str(bad), "--name", "x", "--out", str(tmp_path / "o"),
                                 "--no-llm", "--yes"])
    assert result.exit_code == 1


def test_build_bad_name_exits_4(mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", str(mini_spec_path), "--name", "Bad Name!",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes"])
    assert result.exit_code == 4


def test_validate_command(mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = tmp_path / "skills"
    runner.invoke(app, ["build", str(mini_spec_path), "--name", "mini-docs",
                        "--out", str(out), "--no-llm", "--yes"])
    result = runner.invoke(app, ["validate", str(out / "mini-docs")])
    assert result.exit_code == 0
    (out / "mini-docs" / "INDEX.md").unlink()
    result = runner.invoke(app, ["validate", str(out / "mini-docs")])
    assert result.exit_code == 3
