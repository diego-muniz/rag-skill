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


@pytest.fixture
def make_pdf(tmp_path):
    def _make() -> Path:
        from fpdf import FPDF

        pdf = FPDF()
        pdf.add_page()
        pdf.set_margins(15, 15, 15)

        def h1(t):
            pdf.set_font("Courier", "B", 16)
            pdf.cell(0, 10, t, new_x="LMARGIN", new_y="NEXT")

        def h2(t):
            pdf.set_font("Courier", "B", 13)
            pdf.cell(0, 8, t, new_x="LMARGIN", new_y="NEXT")

        def body(t):
            pdf.set_font("Courier", "", 11)
            pdf.multi_cell(0, 6, t)

        h1("1. Introducao")
        body("Este manual descreve os padroes de iniciacao do pagamento instantaneo. " * 2)
        h2("1.1. Escopo")
        body("O escopo cobre QR Codes, payloads e fluxos de cobranca imediata. " * 2)
        pdf.add_page()
        h1("ANEXO I - Conceitos de Negocio")
        body("Conceitos fundamentais do arranjo de pagamentos e seus participantes. " * 2)
        h2("2.1. Cobranca")
        body("A cobranca imediata possui campos obrigatorios como txid e valor. " * 2)
        out = tmp_path / "manual.pdf"
        pdf.output(str(out))
        return out

    return _make


@pytest.fixture
def make_git_repo(tmp_path):
    def _make() -> Path:
        import subprocess

        repo = tmp_path / "srcrepo"
        repo.mkdir()
        (repo / "openapi.yaml").write_text(
            "openapi: 3.0.3\n"
            "info: {title: Pix API, version: '2.0'}\n"
            "servers: [{url: 'https://pix.example.com/api/v2'}]\n"
            "paths:\n"
            "  /cob/{txid}:\n"
            "    put:\n"
            "      operationId: putCob\n"
            "      summary: Criar cobranca\n"
            "      tags: [Cob]\n"
            "      parameters: [{name: txid, in: path, required: true, schema: {type: string}}]\n"
            "      responses: {'201': {description: Created}}\n")
        (repo / "docs").mkdir()
        (repo / "docs" / "intro.md").write_text("# Pix API Intro\n\nHow the API works.\n")
        for cmd in (["git", "init", "-q"], ["git", "add", "."],
                    ["git", "-c", "user.email=t@t", "-c", "user.name=t",
                     "commit", "-qm", "init"]):
            subprocess.run(cmd, cwd=repo, check=True, capture_output=True)
        return repo

    return _make


@pytest.fixture
def fake_fis():
    import json as _json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    SWAGGERS = {
        "guid-cust": {"openapi": "3.0.3", "info": {"title": "Customer", "version": "v2"},
                      "servers": [{"url": "https://acc.example.com/rest/horizon/customer/v2"}],
                      "paths": {"/customers": {"get": {"operationId": "listCustomers",
                                "summary": "List customers", "tags": ["Customer"],
                                "responses": {"200": {"description": "OK"}}}}}},
    }
    # espelha o shape REAL de /fisccp/apisbytag/multiplegroups
    CATALOG = {"productApiModelList": [{"productName": "Core Banking", "tagName": "HORIZON-REST",
        "apiList": {"list": [{"id": "guid-cust", "name": "HORIZON-Customer", "version": "v2",
                              "context": "/rest/horizon/customer", "availableVersions": []}]}}]}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _auth_ok(self):
            return "CC-MARKETPLACE-UI" in _decode(
                self.headers.get("x-anonymous-authorization", ""))

        def _send(self, body):
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            self.rfile.read(length)
            if not self._auth_ok():
                self.send_response(401); self.end_headers(); return
            if self.path.startswith("/fisccp/apisbytag/multiplegroups"):
                self._send(_json.dumps(CATALOG).encode())
            else:
                self.send_response(404); self.end_headers()

        def do_GET(self):
            if not self._auth_ok():
                self.send_response(401); self.end_headers(); return
            if self.path.startswith("/fisccp/api/swagger/"):
                guid = self.path.split("/fisccp/api/swagger/")[1].split("?")[0]
                self._send(_json.dumps(SWAGGERS.get(guid, {})).encode())
            else:
                self.send_response(404); self.end_headers()

    def _decode(auth: str) -> str:
        import base64
        tok = auth.replace("Bearer ", "").strip()
        try:
            return base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4)).decode()
        except Exception:
            return ""

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
