def test_pdf_fixture_generates(make_pdf):
    import pdfplumber

    path = make_pdf()
    with pdfplumber.open(path) as pdf:
        assert len(pdf.pages) >= 2
        text = pdf.pages[0].extract_text()
    assert "Introducao" in text
