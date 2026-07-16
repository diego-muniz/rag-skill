from __future__ import annotations

import re
from pathlib import Path

_META_FILES = {"SKILL.md", "INDEX.md", "README.md", "REGENERATE.md"}
_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_LINK_RE = re.compile(r"\]\((?!https?://)([^)#]+)\)")


def _front_matter_block(text: str) -> str | None:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    return m.group(1) if m else None


def validate_skill(skill_dir: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return (["SKILL.md missing"], [])
    text = skill_md.read_text(encoding="utf-8")
    fm = _front_matter_block(text)
    if fm is None:
        errors.append("SKILL.md: missing front matter")
    else:
        name_m = re.search(r"^name:\s*(.+)$", fm, re.M)
        name = name_m.group(1).strip().strip('"') if name_m else ""
        if not name or not _NAME_RE.match(name) or len(name) > 64:
            errors.append(f"SKILL.md: invalid name {name!r} (must be [a-z0-9-], <=64)")
        elif name != skill_dir.name:
            errors.append(f"SKILL.md: name {name!r} != folder {skill_dir.name!r}")
        desc_m = re.search(r"^description:\s*(.+)$", fm, re.M)
        desc = desc_m.group(1).strip().strip('"') if desc_m else ""
        desc = re.sub(r"\\(.)", r"\1", desc)  # undo front-matter escaping before measuring
        if not desc or len(desc) > 1024:
            errors.append("SKILL.md: description missing or >1024 chars")
        elif "Use when" not in desc:
            errors.append("SKILL.md: description must contain 'Use when'")
    if "<!-- TODO: refine description -->" in text:
        warnings.append("SKILL.md: fallback TODO marker present — refine description")

    index_path = skill_dir / "INDEX.md"
    index_text = index_path.read_text(encoding="utf-8") if index_path.exists() else ""
    if not index_text:
        errors.append("INDEX.md missing")
    indexed_targets = set(_LINK_RE.findall(index_text))

    content_files = [
        p for p in skill_dir.rglob("*.md")
        if p.name not in _META_FILES
    ]
    for p in content_files:
        rel = p.relative_to(skill_dir).as_posix()
        body = p.read_text(encoding="utf-8")
        fm_block = _front_matter_block(body)
        if fm_block is None or "sourceUrl:" not in fm_block:
            errors.append(f"{rel}: missing sourceUrl in front matter")
        if "## Source" not in body:
            errors.append(f"{rel}: missing '## Source' section")
        if p.stat().st_size > 512 * 1024:
            warnings.append(f"{rel}: file larger than 512 KB")
        if rel not in indexed_targets:
            errors.append(f"{rel}: not referenced by INDEX.md (orphan)")

    for target in _LINK_RE.findall(index_text):
        if not (skill_dir / target).exists():
            errors.append(f"INDEX.md: broken link to {target}")

    return errors, warnings
