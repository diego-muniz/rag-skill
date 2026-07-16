from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_help_runs():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Agent Skills" in result.output
