import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from rag_skill.net import FetchSession


def _slow_server(delay: float):
    class Slow(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/robots.txt":
                self.send_response(404)
                self.end_headers()
                return
            time.sleep(delay)
            body = self.path.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_prefetch_is_concurrent_and_warms_cache(tmp_path):
    srv, base = _slow_server(0.3)
    try:
        urls = [f"{base}/p{i}" for i in range(8)]
        with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
            t0 = time.monotonic()
            s.prefetch(urls, max_concurrency=4)
            elapsed = time.monotonic() - t0
            assert elapsed < 1.5          # sequencial seria >= 2.4s (8 x 0.3)
            r = s.get(urls[0])
            assert r.from_cache and r.text == "/p0"
    finally:
        srv.shutdown()


def test_prefetch_without_cache_dir_is_noop():
    with FetchSession(delay_ms=0) as s:
        s.prefetch(["http://127.0.0.1:1/x"])  # não pode levantar nem demorar


def test_throttle_thread_safe_still_spaces_same_host(tmp_path):
    srv, base = _slow_server(0.0)
    try:
        urls = [f"{base}/q{i}" for i in range(4)]
        with FetchSession(cache_dir=tmp_path / "c", delay_ms=150) as s:
            t0 = time.monotonic()
            s.prefetch(urls, max_concurrency=4)
            elapsed = time.monotonic() - t0
            assert elapsed >= 0.45        # 4 slots espaçados de 150ms = 3 gaps
    finally:
        srv.shutdown()


def test_same_url_hammer_no_torn_cache(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    srv, base = _slow_server(0.01)
    try:
        url = f"{base}/same"
        with FetchSession(cache_dir=tmp_path / "c", delay_ms=0) as s:
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: s.get(url), range(24)))
        assert all(r.status == 200 and r.text == "/same" for r in results)
    finally:
        srv.shutdown()


def test_corrupt_cache_entry_is_refetched(tmp_path):
    import hashlib

    srv, base = _slow_server(0.0)
    try:
        url = f"{base}/test-endpoint"
        cache = tmp_path / "c"
        with FetchSession(cache_dir=cache, delay_ms=0) as s:
            s.get(url)
            cfile = cache / (hashlib.sha256(url.encode()).hexdigest() + ".json")
            cfile.write_text("{torn")
            r = s.get(url)
        assert r.status == 200 and not r.from_cache
    finally:
        srv.shutdown()
