import json

from typer.testing import CliRunner

from rag_skill.cli import app
from rag_skill.report import BuildReport

runner = CliRunner()


def test_report_model_roundtrip(tmp_path):
    r = BuildReport()
    r.dedup_skipped.append("https://x/reference/listaccounts")
    r.write(tmp_path / "r.json")
    data = json.loads((tmp_path / "r.json").read_text())
    assert data["dedup_skipped"] == ["https://x/reference/listaccounts"]
    assert data["organize"]["provider"] == "fallback"


def test_build_writes_report_with_dedup(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", f"{site_url}/index.html", "--name", "rep-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    report = json.loads((tmp_path / ".ragskill-rep-docs" / "build-report.json").read_text())
    assert any("listaccounts" in u for u in report["dedup_skipped"])
    assert report["counts"]["endpoint"] == 2


def test_build_writes_report_even_on_failure(tmp_path, serve_dir, monkeypatch):
    monkeypatch.chdir(tmp_path)
    empty = tmp_path / "void"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(empty)
    result = runner.invoke(app, ["build", f"{url}/index.html", "--name", "failrep",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes"])
    assert result.exit_code == 1
    assert (tmp_path / ".ragskill-failrep" / "build-report.json").exists()
