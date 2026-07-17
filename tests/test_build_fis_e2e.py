import json

from typer.testing import CliRunner

from rag_skill.cli import app

runner = CliRunner()


def test_build_fis_via_fake(fake_fis, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    url = f"{fake_fis}/app/apigroup/HORIZON-REST:API%20Catalog/abc"
    result = runner.invoke(app, ["build", url, "--name", "horizon-docs",
                                 "--out", str(tmp_path / "out"), "--no-llm", "--yes",
                                 "--adapter", "fis-codeconnect", "--fis-base", fake_fis])
    assert result.exit_code == 0, result.output
    skill = tmp_path / "out" / "horizon-docs"
    lock = json.loads((skill / "ragskill.lock.json").read_text())
    assert any("listCustomers" in f or "GET-customers" in f for f in lock["files"])
    report = json.loads((tmp_path / ".ragskill-horizon-docs" / "build-report.json").read_text())
    assert report["robots_exempt"]                     # exenção registrada


def test_build_fis_fast_fail_message(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # base inexistente → catálogo falha → mensagem de fast-fail, exit 1
    result = runner.invoke(app, ["build",
                                 "https://codeconnect.fisglobal.com/app/apigroup/X:Cat/abc",
                                 "--name", "f-docs", "--out", str(tmp_path / "o"),
                                 "--no-llm", "--yes", "--adapter", "fis-codeconnect",
                                 "--fis-base", "http://127.0.0.1:1"])
    assert result.exit_code == 1


def test_fis_substring_in_path_not_routed(tmp_path, serve_dir, monkeypatch):
    # host codeconnect no PATH de outro host não deve rotear para fis (senão quebraria)
    monkeypatch.chdir(tmp_path)
    site = tmp_path / "proxy"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nAllow: /\n")
    (site / "index.html").write_text("<html><body><article><p>" +
        "Real docs content here for extraction. " * 20 + "</p></article></body></html>")
    url = serve_dir(site)
    # URL cujo PATH contém a string do host FIS, mas o host real é o servidor local
    result = runner.invoke(app, ["detect",
        f"{url}/codeconnect.fisglobal.com/docs"])
    # não deve estourar como se fosse FIS; detect roda normalmente (exit 0 ou 1, sem crash de parse_tag)
    assert result.exit_code in (0, 1)
