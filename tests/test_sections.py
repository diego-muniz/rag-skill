from rag_skill.sections import split_markdown_sections

MD = """<!-- page:1 -->
# 1. Introducao

Body intro text.

## 1.1. Escopo

Scope body.

<!-- page:2 -->
# ANEXO I - Conceitos

Annex body.

## 2.1. Cobranca

Charge body.
"""


def test_split_levels_and_namespacing():
    secs = split_markdown_sections(MD)
    titles = [(s.level, s.title, s.section) for s in secs]
    assert (1, "1. Introducao", "1-introducao") in titles
    assert (2, "1.1. Escopo", "1-introducao") in titles           # H2 herda seção do H1
    assert (2, "2.1. Cobranca", "anexo-i-conceitos") in titles
    esc = next(s for s in secs if s.title == "1.1. Escopo")
    assert "Scope body." in esc.content and esc.content.startswith("## 1.1. Escopo")
    anexo = next(s for s in secs if s.title.startswith("ANEXO"))
    assert anexo.page_start == 2
    assert "<!-- page:" not in anexo.content


def test_preamble_rules():
    small = "tiny preamble\n\n# T\n\nbody"
    assert split_markdown_sections(small)[0].title == "T"
    big = ("x" * 250) + "\n\n# T\n\nbody"
    secs = split_markdown_sections(big)
    assert secs[0].title == "Overview" and secs[0].level == 1
