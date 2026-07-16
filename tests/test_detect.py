from typer.testing import CliRunner

from rag_skill.cli import app
from rag_skill.detect import detect
from rag_skill.net import FetchSession

runner = CliRunner()


def test_detect_full_site(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        plan = detect(f"{site_url}/index.html", s)
    assert plan.platform == "mintlify"
    assert {c.version_token for c in plan.specs} == {None, "v2"}
    assert [c.version_token for c in plan.chosen_specs] == ["v2"]
    assert plan.content_adapter == "llmstxt"
    assert plan.content_pages == 3


def test_detect_nothing(tmp_path, serve_dir):
    empty = tmp_path / "void"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>hi</body></html>")
    url = serve_dir(empty)
    with FetchSession(delay_ms=0) as s:
        plan = detect(f"{url}/index.html", s)
    assert plan.chosen_specs == [] and plan.content_adapter is None
    assert any("--adapter" in n for n in plan.notes)


def test_detect_cli(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["detect", f"{site_url}/index.html"])
    assert result.exit_code == 0
    assert "v2" in result.output and "llmstxt" in result.output


def test_detect_cli_nothing(tmp_path, serve_dir, monkeypatch):
    monkeypatch.chdir(tmp_path)
    empty = tmp_path / "void2"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(empty)
    result = runner.invoke(app, ["detect", f"{url}/index.html"])
    assert result.exit_code == 1
