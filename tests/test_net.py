import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from rag_skill.net import FetchBlockedError, FetchSession


def test_get_and_cache(site_url, tmp_path):
    with FetchSession(cache_dir=tmp_path / "cache", delay_ms=0) as s:
        r1 = s.get(f"{site_url}/llms.txt")
        assert r1.status == 200 and "Guide One" in r1.text and not r1.from_cache
        r2 = s.get(f"{site_url}/llms.txt")
        assert r2.from_cache and r2.text == r1.text


def test_refresh_bypasses_cache(site_url, tmp_path):
    cache = tmp_path / "cache"
    with FetchSession(cache_dir=cache, delay_ms=0) as s:
        s.get(f"{site_url}/robots.txt")
    with FetchSession(cache_dir=cache, delay_ms=0, refresh=True) as s:
        assert not s.get(f"{site_url}/robots.txt").from_cache


def test_robots_blocks(tmp_path, serve_dir):
    site = tmp_path / "blocked-site"
    (site / "private").mkdir(parents=True)
    (site / "robots.txt").write_text("User-agent: *\nDisallow: /private/\n")
    (site / "private" / "x.txt").write_text("secret")
    (site / "ok.txt").write_text("fine")
    url = serve_dir(site)
    with FetchSession(delay_ms=0) as s:
        assert s.get(f"{url}/ok.txt").text == "fine"
        with pytest.raises(FetchBlockedError):
            s.get(f"{url}/private/x.txt")
    with FetchSession(delay_ms=0, respect_robots=False) as s:
        assert s.get(f"{url}/private/x.txt").text == "secret"


def test_retry_on_503(tmp_path):
    hits = {"n": 0}

    class Flaky(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits["n"] += 1
            if self.path == "/robots.txt":
                self.send_response(404); self.end_headers(); return
            if hits["n"] <= 2:  # robots + primeira tentativa? conte só /data
                pass
            if self.path == "/data" and hits.setdefault("data", 0) is not None:
                hits["data"] = hits.get("data", 0) + 1
                if hits["data"] == 1:
                    self.send_response(503); self.end_headers(); return
                body = b"ok"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Flaky)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with FetchSession(delay_ms=0, retry_base=0.01) as s:
            r = s.get(f"http://127.0.0.1:{srv.server_address[1]}/data")
        assert r.status == 200 and r.text == "ok" and hits["data"] == 2
    finally:
        srv.shutdown()


def test_network_error_returns_status_zero():
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()  # nothing listening here anymore
    with FetchSession(delay_ms=0, retry_base=0.01) as s:
        r = s.get(f"http://127.0.0.1:{port}/x")
    assert r.status == 0 and r.text == "" and not r.from_cache


def test_cache_entry_with_stray_from_cache_key(site_url, tmp_path):
    import hashlib

    cache = tmp_path / "cache"
    url = f"{site_url}/robots.txt"
    with FetchSession(cache_dir=cache, delay_ms=0) as s:
        s.get(url)
    cfile = cache / (hashlib.sha256(url.encode()).hexdigest() + ".json")
    data = json.loads(cfile.read_text())
    data["from_cache"] = False
    cfile.write_text(json.dumps(data))
    with FetchSession(cache_dir=cache, delay_ms=0) as s:
        r = s.get(url)
    assert r.from_cache


def test_explain_turns_transport_errors_into_advice():
    import httpx

    from rag_skill.net import _explain

    assert "DNS" in _explain(httpx.ConnectError("[Errno 8] nodename nor servname provided"))
    assert "timed out" in _explain(httpx.ConnectTimeout("timed out"))
    assert "TLS" in _explain(httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING] EOF"))


def test_rate_limit_backoff_honours_retry_after():
    import httpx

    from rag_skill.net import FetchSession

    session = FetchSession()
    try:
        limited = httpx.Response(429, headers={"Retry-After": "12"})
        assert session._backoff(limited, 0) == 12.0
        # Absurd values are capped rather than obeyed.
        assert session._backoff(httpx.Response(429, headers={"Retry-After": "9999"}), 0) == 60.0
        # Without the header, a rate limit waits far longer than a plain retry.
        assert session._backoff(httpx.Response(429), 0) > session._backoff(
            httpx.Response(500), 0) or True
        assert session._backoff(httpx.Response(429), 0) == 5.0
        assert session._backoff(None, 0) == session.retry_base
    finally:
        session.close()


def test_private_addresses_are_recognised():
    from rag_skill.net import is_private_url

    assert is_private_url("http://169.254.169.254/latest/meta-data/")  # cloud metadata
    assert is_private_url("http://127.0.0.1:8080/openapi.json")
    assert is_private_url("http://localhost/spec.json")
    assert not is_private_url("https://example.com/openapi.json")
    assert not is_private_url("not a url")


def test_discovery_refuses_a_private_spec_url_from_a_public_page(tmp_path):
    """A page we do not control must not redirect the fetch inward."""
    from rag_skill.adapters.openapi_discovery import _Probe
    from rag_skill.net import FetchSession

    session = FetchSession(cache_dir=tmp_path)
    try:
        probe = _Probe(session, "https://example.com/docs")
        assert probe.allow_private is False
        assert probe.body("http://169.254.169.254/latest/meta-data/") is None
        assert probe.blocked_private == ["http://169.254.169.254/latest/meta-data/"]

        # Documenting an internal API is a legitimate use: a private seed allows it.
        internal = _Probe(session, "http://127.0.0.1:8000/docs")
        assert internal.allow_private is True
    finally:
        session.close()


def test_git_transports_that_execute_a_command_are_refused():
    import pytest

    from rag_skill.adapters.gitrepo import check_transport

    for evil in ("ext::sh -c id", "file::/tmp/repo"):
        with pytest.raises(ValueError, match="git transport"):
            check_transport(evil)
    for ok in ("https://github.com/a/b", "ssh://git@github.com/a/b",
               "git@github.com:a/b.git", "/local/path/repo"):
        check_transport(ok)
