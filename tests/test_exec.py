from typer.testing import CliRunner

from rag_skill.cli import app, derive_name, _shim_argv

runner = CliRunner()


def test_derive_name_from_urls():
    assert derive_name("https://www.asaas.com/desenvolvedores") == "more-us-asaas"
    assert derive_name("https://docs.synctera.com/v2/reference/introduction") == "more-us-synctera"
    assert derive_name("https://hyperliquid.gitbook.io/hyperliquid-docs") == "more-us-hyperliquid"
    assert derive_name("https://codeconnect.fisglobal.com/app/apigroup/X:Cat/abc") == "more-us-codeconnect"


def test_derive_name_from_files():
    assert derive_name("specs/mini_synctera.json") == "more-us-mini-synctera"
    assert derive_name("/tmp/manual.pdf") == "more-us-manual"


def test_shim_argv_routes_bare_source_to_exec():
    assert _shim_argv(["rag-skill", "https://x.com/docs"]) == \
        ["rag-skill", "exec", "https://x.com/docs"]
    assert _shim_argv(["rag-skill", "build", "x"]) == ["rag-skill", "build", "x"]
    assert _shim_argv(["rag-skill", "--help"]) == ["rag-skill", "--help"]
    assert _shim_argv(["rag-skill"]) == ["rag-skill"]


def test_exec_defaults_to_skills_dir_under_cwd(mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.delenv("RAGSKILL_HOME", raising=False)
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["exec", str(mini_spec_path), "--no-llm", "--no-install"])
    assert result.exit_code == 0, result.output
    skill = tmp_path / "skills" / "more-us-mini-synctera"
    assert (skill / "SKILL.md").exists()
    assert (skill / "INDEX.md").exists()
    assert (skill / "ragskill.lock.json").exists()
    assert "skill pronta" in result.output


def test_exec_ragskill_home_overrides_output_dir(mini_spec_path, tmp_path, monkeypatch):
    monkeypatch.setenv("RAGSKILL_HOME", str(tmp_path / "dev"))
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["exec", str(mini_spec_path), "--no-llm", "--no-install"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "dev" / "more-us-mini-synctera" / "SKILL.md").exists()
    assert not (tmp_path / "skills").exists()


def test_derive_name_skips_generic_docs_subdomains():
    # The brand is never the "api-docs"/"platform"/"developers" prefix.
    assert derive_name("https://api-docs.deepseek.com/") == "more-us-deepseek"
    assert derive_name("https://platform.openai.com/docs/api-reference") == "more-us-openai"
    assert derive_name("https://developers.celcoin.com.br/reference") == "more-us-celcoin"
    assert derive_name("https://api.slack.com/methods") == "more-us-slack"


def test_derive_name_ignores_public_suffix_labels():
    assert derive_name("https://docs.hetzner.cloud/") == "more-us-hetzner"
    assert derive_name("https://shopify.dev/docs/api") == "more-us-shopify"
    assert derive_name("https://openrouter.ai/docs") == "more-us-openrouter"
    assert derive_name("https://dev.efipay.com.br/docs") == "more-us-efipay"
