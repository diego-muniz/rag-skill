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


def _tiny_docset(tmp_path, doc_ids):
    """A DocSet with one guide per id, with its body already in the workspace."""
    from rag_skill.adapters.base import Workspace
    from rag_skill.docset import DocSet, DocumentMeta
    from rag_skill.organize.fallback import Module, ModuleMap, SkillMeta

    ws = Workspace(root=tmp_path / "ws")
    docs = []
    for doc_id in doc_ids:
        docs.append(DocumentMeta(id=doc_id, kind="guide", title=doc_id, source_id="s1",
                                 source_url=f"https://x.dev/{doc_id}",
                                 filename=f"{doc_id}.md"))
        (ws.documents_dir / f"{doc_id}.md").write_text(
            f"---\ntitle: {doc_id}\nkind: guide\n---\n\nbody\n", encoding="utf-8")
    ds = DocSet(name="x", created_at="now", sources=[],
                facts={"counts": {"endpoint": 0, "guide": len(docs), "concept": 0}},
                documents=docs)
    mm = ModuleMap(modules=[Module(slug="misc", title="Misc")],
                   assignments={d.id: "misc" for d in docs})
    meta = SkillMeta(description="d", overview_md="o", auth_md="a", rules=[], anti_patterns=[])
    return ds, mm, meta, ws


def test_rebuild_removes_documents_that_are_gone(tmp_path):
    from rag_skill.emit.skill import emit_skill

    ds, mm, meta, ws = _tiny_docset(tmp_path, ["alpha", "beta"])
    skill_dir = emit_skill(ds, mm, meta, ws, tmp_path / "out")
    assert (skill_dir / "misc" / "guides" / "beta.md").exists()

    ds2, mm2, meta2, ws2 = _tiny_docset(tmp_path / "second", ["alpha"])
    emit_skill(ds2, mm2, meta2, ws2, tmp_path / "out")

    assert (skill_dir / "misc" / "guides" / "alpha.md").exists()
    assert not (skill_dir / "misc" / "guides" / "beta.md").exists()
    assert "misc/guides/beta.md" in ws2.report.removed


def test_rebuild_keeps_a_hand_edited_file(tmp_path):
    from rag_skill.emit.skill import emit_skill

    ds, mm, meta, ws = _tiny_docset(tmp_path, ["alpha", "beta"])
    skill_dir = emit_skill(ds, mm, meta, ws, tmp_path / "out")
    (skill_dir / "misc" / "guides" / "beta.md").write_text("my own notes\n", encoding="utf-8")

    ds2, mm2, meta2, ws2 = _tiny_docset(tmp_path / "second", ["alpha"])
    emit_skill(ds2, mm2, meta2, ws2, tmp_path / "out")

    assert (skill_dir / "misc" / "guides" / "beta.md").read_text() == "my own notes\n"
    assert any("hand-edited" in n for n in ws2.report.notes)


def test_rebuild_cleans_up_after_an_interrupted_build(tmp_path):
    """A killed build writes documents but no lockfile; validate then flags orphans."""
    from rag_skill.emit.skill import emit_skill

    ds, mm, meta, ws = _tiny_docset(tmp_path, ["alpha"])
    skill_dir = emit_skill(ds, mm, meta, ws, tmp_path / "out")
    orphan = skill_dir / "misc" / "guides" / "ghost.md"
    orphan.write_text("---\ntitle: Ghost\nkind: guide\ncontentHash: sha256:abc\n---\n\nx\n",
                      encoding="utf-8")

    ds2, mm2, meta2, ws2 = _tiny_docset(tmp_path / "second", ["alpha"])
    emit_skill(ds2, mm2, meta2, ws2, tmp_path / "out")

    assert not orphan.exists()
    assert "misc/guides/ghost.md" in ws2.report.removed


def test_rebuild_leaves_files_it_never_wrote_alone(tmp_path):
    from rag_skill.emit.skill import emit_skill

    ds, mm, meta, ws = _tiny_docset(tmp_path, ["alpha"])
    skill_dir = emit_skill(ds, mm, meta, ws, tmp_path / "out")
    mine = skill_dir / "NOTES.md"
    mine.write_text("# my own notes\n", encoding="utf-8")

    ds2, mm2, meta2, ws2 = _tiny_docset(tmp_path / "second", ["alpha"])
    emit_skill(ds2, mm2, meta2, ws2, tmp_path / "out")

    assert mine.read_text() == "# my own notes\n"
