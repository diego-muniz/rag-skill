from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_help_runs():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Agent Skills" in result.output


def test_docs_sites_on_forge_domains_are_not_treated_as_repos():
    from rag_skill.cli import _is_repo_url

    # Documentation sites that merely live on a forge-adjacent host.
    assert not _is_repo_url("https://docs.github.com/en/rest")
    assert not _is_repo_url("https://docs.gitlab.com/ee/api/")
    assert not _is_repo_url("https://github.com/")
    # Actual repositories.
    assert _is_repo_url("https://github.com/stripe/openapi")
    assert _is_repo_url("https://gitlab.com/gitlab-org/gitlab")
    assert _is_repo_url("https://example.com/team/thing.git")
