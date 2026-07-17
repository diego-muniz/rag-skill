from typer.testing import CliRunner

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.pdf import PdfAdapter
from rag_skill.cli import app

runner = CliRunner()


def _src(path):
    return Source(id="s1", location=str(path), adapter="pdf")


def test_probe_pdf(make_pdf, tmp_path):
    r = PdfAdapter().probe(_src(make_pdf()))
    assert r.score == 1.0 and r.metadata["pages"] >= 2


def test_probe_non_pdf(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_text("not a pdf")
    assert PdfAdapter().probe(_src(f)).score == 0.0


def test_ingest_sections(make_pdf, tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    src = _src(make_pdf())
    docs = PdfAdapter(engine="poppler").ingest(src, ws)
    assert all(d.raw_type == "pdf-section" for d in docs)
    titles = {d.metadata["title"] for d in docs}
    assert "1. Introducao" in titles and "2.1. Cobranca" in titles
    cob = next(d for d in docs if d.metadata["title"] == "2.1. Cobranca")
    assert cob.metadata["section"] == "anexo-i-conceitos-de-negocio"
    assert "#page=" in cob.source_url
    assert (ws.raw_dir / "s1.pdf").exists()
    assert "pin_version" in src.options


def test_auto_engine_falls_back_without_docling(make_pdf, tmp_path):
    ws = Workspace(root=tmp_path / ".r")
    docs = PdfAdapter(engine="auto").ingest(_src(make_pdf()), ws)
    assert docs                                     # CI não tem docling: caiu no plumber
    assert any("engine" in n for n in ws.report.notes)


def test_setup_pdf_without_docling_exits_4():
    result = runner.invoke(app, ["setup", "pdf"])
    assert result.exit_code == 4
    assert "rag-skill[pdf]" in result.output
