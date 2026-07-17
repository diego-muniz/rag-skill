from rag_skill.adapters.pdf_engine import docling_available, plumber_to_markdown


def test_plumber_headings_and_body(make_pdf):
    md, meta = plumber_to_markdown(make_pdf())
    assert meta["pages"] >= 2
    assert "# 1. Introducao" in md
    assert "## 1.1. Escopo" in md
    assert "# ANEXO I - Conceitos de Negocio" in md
    assert "## 2.1. Cobranca" in md
    assert "padroes de iniciacao" in md          # corpo preservado
    assert "<!-- page:1 -->" in md and "<!-- page:2 -->" in md


def test_docling_available_is_bool():
    assert docling_available() in (True, False)   # sem docling instalado: False, sem crash
