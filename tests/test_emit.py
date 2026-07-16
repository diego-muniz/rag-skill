import json

from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.docset import DocumentMeta, sha256_text
from rag_skill.emit.skill import emit_skill
from rag_skill.normalize import normalize
from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta


def _build(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    raw = OpenAPIAdapter().ingest(src, ws)
    ds = normalize(raw, [src], name="mini-docs", ws=ws)
    mm = fallback_module_map(ds)
    meta = fallback_skill_meta(ds, "mini-docs")
    return emit_skill(ds, mm, meta, ws, tmp_path / "out")


def test_emit_layout(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    assert skill.name == "mini-docs"
    for p in ("SKILL.md", "INDEX.md", "README.md", "REGENERATE.md", "ragskill.lock.json",
              "accounts/README.md", "accounts/POST-accounts.md",
              "cards/GET-cards-card-id.md"):
        assert (skill / p).exists(), p


def test_skill_md_structure(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    text = (skill / "SKILL.md").read_text()
    assert text.startswith("---\n")
    assert "name: mini-docs" in text
    assert "description:" in text and "Use when" in text
    assert "always return" in text.lower() and "sourceUrl".lower() in text.lower()
    assert "## Authentication" in text
    assert "[accounts]" in text  # tabela de módulos com link


def test_emitted_docs_have_module(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    text = (skill / "accounts" / "POST-accounts.md").read_text()
    assert "module: accounts" in text
    assert text.startswith("---\nmodule: accounts\n")


def test_index_covers_all(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    index = (skill / "INDEX.md").read_text()
    for fname in ("POST-accounts.md", "GET-accounts.md", "GET-cards-card-id.md",
                  "DELETE-cards-card-id.md"):
        assert fname in index, fname


def test_lockfile_hashes_match(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    lock = json.loads((skill / "ragskill.lock.json").read_text())
    assert lock["organize"]["provider"] == "fallback"
    for rel, digest in lock["files"].items():
        assert sha256_text((skill / rel).read_text()) == digest
    assert "SKILL.md" in lock["files"] and "accounts/POST-accounts.md" in lock["files"]


def test_doc_link_no_double_guides_path():
    from rag_skill.emit.skill import _doc_link

    d = DocumentMeta(id="g", kind="guide", title="G", source_id="s1",
                     source_url="https://x", filename="g.md")
    assert _doc_link(d, "guides", True) == "guides/g.md"
    assert _doc_link(d, "docs", True) == "docs/guides/g.md"
