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


def test_detect_dead_host_short_circuits():
    import socket
    import time

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # nothing listening anymore
    t0 = time.monotonic()
    with FetchSession(delay_ms=0, retry_base=0.01) as s:
        plan = detect(f"http://127.0.0.1:{port}/docs", s)
    assert time.monotonic() - t0 < 2.0
    assert plan.chosen_specs == [] and plan.content_adapter is None
    note = next(n for n in plan.notes if "could not reach" in n)
    assert "connection refused" in note or "timed out" in note


def test_llms_stub_detection():
    from rag_skill.detect import _llms_is_a_stub

    # Netlify: 5 indexed pages, 417 in the sitemap. Intercom: 6 of 6737.
    assert _llms_is_a_stub(5, 417)
    assert _llms_is_a_stub(6, 6737)
    # Comparable coverage, or a small site: llms.txt is the better source.
    assert not _llms_is_a_stub(20, 16)
    assert not _llms_is_a_stub(8, 17)
    assert not _llms_is_a_stub(10, 2)
    assert not _llms_is_a_stub(300, 900)


def test_plan_records_the_other_index_as_a_fallback():
    """Both indexes usable: the unchosen one is kept in case the chosen one is empty."""
    from rag_skill.detect import DetectPlan

    plan = DetectPlan(seed="https://x.dev", content_adapter="crawl",
                      fallback_adapter="llmstxt")
    assert plan.fallback_adapter == "llmstxt"
