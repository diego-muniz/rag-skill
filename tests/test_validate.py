from rag_skill.adapters.base import Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter
from rag_skill.emit.skill import emit_skill
from rag_skill.emit.validate import validate_skill
from rag_skill.normalize import normalize
from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta


def _build(mini_spec_path, tmp_path):
    ws = Workspace(root=tmp_path / ".ragskill")
    src = Source(id="s1", location=str(mini_spec_path), adapter="openapi")
    raw = OpenAPIAdapter().ingest(src, ws)
    ds = normalize(raw, [src], name="mini-docs", ws=ws)
    return emit_skill(ds, fallback_module_map(ds), fallback_skill_meta(ds, "mini-docs"),
                      ws, tmp_path / "out")


def test_valid_skill_passes(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    errors, warnings = validate_skill(skill)
    assert errors == []
    assert any("TODO" in w for w in warnings)  # fallback deixa o marcador


def test_orphan_file_is_error(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    (skill / "accounts" / "rogue.md").write_text("---\nsourceUrl: https://x\n---\n\n## Source\nx\n")
    errors, _ = validate_skill(skill)
    assert any("rogue.md" in e and "INDEX" in e for e in errors)


def test_missing_source_is_error(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    f = skill / "accounts" / "POST-accounts.md"
    f.write_text(f.read_text().replace("## Source", "## Fonte"))
    errors, _ = validate_skill(skill)
    assert any("POST-accounts.md" in e and "Source" in e for e in errors)


def test_bad_name_is_error(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    sk = skill / "SKILL.md"
    sk.write_text(sk.read_text().replace("name: mini-docs", "name: Mini Docs!"))
    errors, _ = validate_skill(skill)
    assert any("name" in e for e in errors)


def test_orphan_substring_name_still_flagged(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    (skill / "accounts" / "T-accounts.md").write_text(
        "---\nsourceUrl: https://x\n---\n\n## Source\nx\n")
    errors, _ = validate_skill(skill)
    assert any("T-accounts.md" in e and "INDEX" in e for e in errors)


def test_orphan_duplicate_basename_across_modules(mini_spec_path, tmp_path):
    skill = _build(mini_spec_path, tmp_path)
    (skill / "accounts" / "GET-cards-card-id.md").write_text(
        "---\nsourceUrl: https://x\n---\n\n## Source\nx\n")
    errors, _ = validate_skill(skill)
    assert any(e.startswith("accounts/GET-cards-card-id.md") for e in errors)


def test_description_with_quotes_measured_unescaped(mini_spec_path, tmp_path):
    from rag_skill.textutil import set_front_matter_field

    skill = _build(mini_spec_path, tmp_path)
    desc = ('Use when x "q" ' + "a" * 2000)[:1024]
    sk = skill / "SKILL.md"
    sk.write_text(set_front_matter_field(sk.read_text(), "description", desc))
    errors, _ = validate_skill(skill)
    assert not any("description" in e for e in errors)
