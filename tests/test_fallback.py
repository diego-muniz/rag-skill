from rag_skill.docset import DocSet, DocumentMeta
from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta


def _ep(id_, tag, source_id="s1"):
    return DocumentMeta(id=id_, kind="endpoint", title=id_, source_id=source_id,
                        source_url="https://x", tag=tag, filename=f"{id_}.md")


def _guide(id_, section=None):
    return DocumentMeta(id=id_, kind="guide", title=id_, source_id="s1",
                        source_url="https://x", section=section, filename=f"{id_}.md")


def test_module_map_by_tag_and_section():
    ds = DocSet(name="t", documents=[
        _ep("GET-a", "Accounts"), _ep("POST-a", "Accounts"), _ep("GET-c", "Cards"),
        _guide("intro"), _guide("pix-rules", section="anexo-iv"),
    ])
    mm = fallback_module_map(ds)
    slugs = {m.slug for m in mm.modules}
    assert slugs == {"accounts", "cards", "guides", "anexo-iv"}
    assert mm.assignments["GET-a"] == "accounts"
    assert mm.assignments["pix-rules"] == "anexo-iv"
    assert set(mm.assignments) == {d.id for d in ds.documents}  # todos atribuídos


def test_module_slug_collision_across_sources():
    ds = DocSet(name="t", documents=[_ep("GET-a", "Intro"), _ep("GET-b", "Intro", source_id="s2")])
    mm = fallback_module_map(ds)
    assert len({m.slug for m in mm.modules}) == 2


def test_skill_meta_fallback():
    ds = DocSet(name="t", facts={
        "authSchemes": [{"type": "http", "scheme": "bearer", "name": "bearerAuth", "sourceId": "s1"}],
        "counts": {"endpoint": 3, "guide": 1, "concept": 0}, "servers": [], "apiVersions": []},
        documents=[])
    meta = fallback_skill_meta(ds, "mini-docs")
    assert "Use when" in meta.description
    assert "<!-- TODO: refine description -->" in meta.description
    assert len(meta.description) <= 1024
    assert "Bearer" in meta.auth_md or "bearer" in meta.auth_md
    assert meta.rules and meta.anti_patterns


def test_skill_meta_description_keeps_todo_marker_when_long():
    ds = DocSet(name="t", facts={"authSchemes": [], "servers": [], "apiVersions": [],
                                 "counts": {"endpoint": 1, "guide": 0, "concept": 0}},
                documents=[])
    meta = fallback_skill_meta(ds, "x" * 700)
    assert len(meta.description) <= 1024
    assert meta.description.endswith("<!-- TODO: refine description -->")


def test_module_slug_chained_collision_not_merged():
    ds = DocSet(name="t", documents=[
        _ep("GET-x", "Accounts s2", source_id="s9"),
        _ep("GET-a", "Accounts", source_id="s1"),
        _ep("GET-b", "Accounts", source_id="s2"),
    ])
    mm = fallback_module_map(ds)
    assert len({m.slug for m in mm.modules}) == 3
    assert mm.assignments["GET-x"] != mm.assignments["GET-b"]
