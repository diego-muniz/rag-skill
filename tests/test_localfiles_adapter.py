import json
import shutil
from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.localfiles import LocalFilesAdapter

FIXTURES = Path(__file__).parent / "fixtures"


def _folder(tmp_path) -> Path:
    d = tmp_path / "docs-folder"
    d.mkdir()
    shutil.copy(FIXTURES / "mini_synctera.json", d / "spec.json")
    (d / "notes.md").write_text("# Ops Notes\n\nHow we operate.\n")
    (d / "page.html").write_text(
        "<html><head><title>Fees</title></head><body><article><h1>Fees</h1>"
        "<p>" + "Fee schedule details for the platform. " * 10 + "</p></article></body></html>")
    (d / "random.json").write_text(json.dumps({"not": "a spec"}))
    (d / ".hidden.md").write_text("ignore me")
    return d


def test_probe(tmp_path):
    d = _folder(tmp_path)
    r = LocalFilesAdapter().probe(Source(id="s1", location=str(d), adapter="localfiles"))
    assert r.score == 1.0 and r.metadata["md"] == 1


def test_ingest_mixed(tmp_path):
    d = _folder(tmp_path)
    ws = Workspace(root=tmp_path / ".r")
    docs = LocalFilesAdapter().ingest(Source(id="s1", location=str(d), adapter="localfiles"), ws)
    kinds = {}
    for doc in docs:
        kinds.setdefault(doc.raw_type, 0)
        kinds[doc.raw_type] += 1
    assert kinds["openapi-operation"] == 4          # spec.json ingerido
    assert kinds["md-file"] == 1 and kinds["html-page"] == 1
    md = next(d_ for d_ in docs if d_.raw_type == "md-file")
    assert md.metadata["title"] == "Ops Notes"
    assert any("random.json" in n for n in ws.report.notes)   # não-spec anotado
