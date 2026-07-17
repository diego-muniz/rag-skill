import functools
import os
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


FAKE_COPILOT_SCRIPT = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "fake-copilot 1.0"; exit 0; fi
case "${FAKE_COPILOT_MODE:-ok}" in
  ok)      mkdir -p out; cp "$FAKE_COPILOT_PAYLOAD" "out/${FAKE_COPILOT_OUT:?}";;
  stage-aware)
    mkdir -p out
    if [ -f inventory.json ]; then cp "$FAKE_COPILOT_PAYLOAD_MODULE_MAP" out/module-map.json
    elif [ -f facts.json ]; then cp "$FAKE_COPILOT_PAYLOAD_SKILL_META" out/skill-meta.json
    fi;;
  garbage) mkdir -p out; printf 'not json{' > "out/${FAKE_COPILOT_OUT:?}";;
  hang)    sleep 30;;
  fail)    exit 1;;
esac
"""


@pytest.fixture
def fake_copilot(tmp_path, monkeypatch):
    bin_dir = tmp_path / "fakebin"
    bin_dir.mkdir()
    script = bin_dir / "copilot"
    script.write_text(FAKE_COPILOT_SCRIPT)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")

    def set_mode(mode: str, payload: Path | None = None, out_name: str = "module-map.json"):
        monkeypatch.setenv("FAKE_COPILOT_MODE", mode)
        monkeypatch.setenv("FAKE_COPILOT_OUT", out_name)
        if payload is not None:
            monkeypatch.setenv("FAKE_COPILOT_PAYLOAD", str(payload))

    return set_mode


@pytest.fixture
def fake_renderer():
    from rag_skill.browser import RenderedPage

    class _Fake:
        def __init__(self, pages):
            self.pages = pages
            self.calls = []

        def render(self, url):
            self.calls.append(url)
            return self.pages.get(url, RenderedPage(url=url, html=""))

    def _make(pages):
        return _Fake(pages)

    return _make
