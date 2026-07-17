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
