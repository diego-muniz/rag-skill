import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_build_from_site_url(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", f"{site_url}/index.html", "--name", "mini-site-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    skill = tmp_path / "out" / "mini-site-docs"

    lock = json.loads((skill / "ragskill.lock.json").read_text())
    endpoint_files = [f for f in lock["files"] if "GET-accounts" in f or "POST-accounts" in f]
    assert len(endpoint_files) == 2                       # spec v2 (2 ops), não o v0

    index = (skill / "INDEX.md").read_text()
    assert "Guide One" in index and "Guide Two" in index  # guias do llms.txt
    # "List accounts" is also the GET /accounts operation's own `summary` text, so it
    # legitimately appears once in the Endpoints table; dedup means it must NOT also
    # appear as a second, separate Guides & Concepts row for the reference page.
    assert index.count("List accounts") == 1              # página de endpoint deduplicada

    guide_files = [f for f in lock["files"] if "/guides/" in f]
    assert len(guide_files) == 2
    assert all(f.startswith("docs/guides/") for f in guide_files)  # módulo vem da seção do llms.txt


def test_build_site_nothing_detected(tmp_path, serve_dir, monkeypatch):
    monkeypatch.chdir(tmp_path)
    empty = tmp_path / "void"
    empty.mkdir()
    (empty / "index.html").write_text("<html><body>x</body></html>")
    url = serve_dir(empty)
    result = runner.invoke(app, ["build", f"{url}/index.html", "--name", "x",
                                 "--out", str(tmp_path / "o"), "--no-llm", "--yes"])
    assert result.exit_code == 1


def test_build_direct_spec_url_still_works(site_url, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["build", f"{site_url}/openapi-v2.json", "--name", "direct",
                                 "--out", str(tmp_path / "out2"), "--no-llm", "--yes"])
    assert result.exit_code == 0, result.output
    lock = json.loads((tmp_path / "out2" / "direct" / "ragskill.lock.json").read_text())
    assert len([f for f in lock["files"] if "accounts" in f and f.endswith(".md")
                and "README" not in f]) >= 2
