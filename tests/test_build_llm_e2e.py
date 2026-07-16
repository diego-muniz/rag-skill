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
