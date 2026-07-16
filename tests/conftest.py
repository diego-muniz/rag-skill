import functools
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def mini_spec_path() -> Path:
    return FIXTURES / "mini_synctera.json"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # silence test output
        pass


@pytest.fixture
def serve_dir():
    servers = []

    def _serve(directory) -> str:
        handler = functools.partial(_QuietHandler, directory=str(directory))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    yield _serve
    for s in servers:
        s.shutdown()


@pytest.fixture
def site_url(serve_dir) -> str:
    return serve_dir(FIXTURES / "site")
