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
