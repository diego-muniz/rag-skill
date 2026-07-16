import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.net import FetchSession

FIXTURES = Path(__file__).parent / "fixtures"


class _Counting(SimpleHTTPRequestHandler):
    counts: dict = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        type(self).counts[self.path] = type(self).counts.get(self.path, 0) + 1
        super().do_GET()


def test_probe_and_ingest_single_fetch_with_session(tmp_path):
    _Counting.counts = {}
    handler = partial(_Counting, directory=str(FIXTURES / "site"))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{srv.server_address[1]}/openapi-v2.json"
        with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
            adapter = OpenAPIAdapter(session=s)
            src = Source(id="s1", location=url, adapter="openapi")
            assert adapter.probe(src).score == 1.0
            docs = adapter.ingest(src, Workspace(root=tmp_path / ".r"))
        assert len([d for d in docs if d.raw_type == "openapi-operation"]) == 2
        assert _Counting.counts["/openapi-v2.json"] == 1     # cache absorveu o segundo fetch
    finally:
        srv.shutdown()


def test_without_session_still_works(mini_spec_path, tmp_path):
    adapter = OpenAPIAdapter()
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    assert adapter.probe(src).score == 1.0
    assert len(adapter.ingest(src, Workspace(root=tmp_path / ".r"))) == 5


def test_probe_robots_blocked_scores_zero(tmp_path, serve_dir):
    site = tmp_path / "blocked"
    site.mkdir()
    (site / "robots.txt").write_text("User-agent: *\nDisallow: /\n")
    (site / "spec.json").write_text('{"openapi": "3.0.3", "paths": {}}')
    url = serve_dir(site)
    with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
        r = OpenAPIAdapter(session=s).probe(
            Source(id="s1", location=f"{url}/spec.json", adapter="openapi"))
    assert r.score == 0.0
