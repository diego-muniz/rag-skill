from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

from rag_skill import __version__
from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet, DocumentMeta, sha256_text
from rag_skill.organize.fallback import ModuleMap, SkillMeta
from rag_skill.textutil import front_matter, set_front_matter_field

RULE_ONE = (
    "## Rule #1 — always return the source link\n\n"
    "Every content file carries the canonical link in its front matter (`sourceUrl`) and in a "
    "`## Source` section. When asked where information came from, return that exact URL — "
    "never invent documentation links. [`INDEX.md`](INDEX.md) lists every document with its source.\n"
)

HOW_TO_NAVIGATE = (
    "## How to navigate\n\n"
    "1. **By module:** open `<module>/README.md` (endpoints by tag + guides, with source links).\n"
    "2. **Flat search:** [`INDEX.md`](INDEX.md) lists everything.\n"
    "3. **By endpoint:** grep the front matter — e.g. `grep -r \"operationId: createAccount\"`.\n"
)


def _servers_table(ds: DocSet) -> str:
    servers = ds.facts.get("servers", [])
    if not servers:
        return ""
    rows = [f"| {s.get('description') or s.get('sourceId', '')} | `{s.get('url', '')}` |"
            for s in servers]
    return ("## Environments\n\n| Environment | Base URL |\n|---|---|\n"
            + "\n".join(rows) + "\n")


def _skill_md(ds: DocSet, mm: ModuleMap, meta: SkillMeta) -> str:
    by_module: dict[str, int] = defaultdict(int)
    for slug in mm.assignments.values():
        by_module[slug] += 1
    module_rows = [
        f"| [{m.slug}]({m.slug}/README.md) | {m.title} | {by_module.get(m.slug, 0)} |"
        for m in mm.modules
    ]
    parts = [
        front_matter({"name": ds.name, "description": meta.description}),
        f"\n# {ds.name}\n\n{meta.overview_md}\n\n",
        RULE_ONE, "\n",
        "## Authentication\n\n" + meta.auth_md + "\n",
        _servers_table(ds), "\n" if _servers_table(ds) else "",
        "## Modules\n\n| Module | Covers | Docs |\n|---|---|---|\n" + "\n".join(module_rows) + "\n\n",
        HOW_TO_NAVIGATE, "\n",
        "## Code generation (faithful-first)\n\n" + "\n".join(f"- {r}" for r in meta.rules) + "\n\n",
        "## Anti-patterns\n\n" + "\n".join(f"- ❌ {a}" for a in meta.anti_patterns) + "\n\n",
        "## Regeneration\n\nBuilt by rag-skill. Sources and pins live in "
        "[`ragskill.lock.json`](ragskill.lock.json); rebuild with `rag-skill update <this-dir>`.\n",
    ]
    return "".join(parts)


def _doc_link(doc: DocumentMeta, module: str, from_root: bool) -> str:
    sub = "" if doc.kind == "endpoint" or module == "guides" else "guides/"
    prefix = f"{module}/{sub}" if from_root else sub
    return f"{prefix}{doc.filename}"


def _module_readme(ds: DocSet, module_slug: str, title: str, docs: list[DocumentMeta]) -> str:
    eps = [d for d in docs if d.kind == "endpoint"]
    others = [d for d in docs if d.kind != "endpoint"]
    parts = [f"# {title}\n\n**{len(eps)} endpoints · {len(others)} guides.** "
             f"Part of the `{ds.name}` skill.\n"]
    by_tag: dict[str, list[DocumentMeta]] = defaultdict(list)
    for d in eps:
        by_tag[d.tag or "misc"].append(d)
    if eps:
        parts.append("\n## Endpoints\n")
        for tag in sorted(by_tag):
            parts.append(f"\n### {tag}\n\n| Method | Path | Summary | Doc | Source |\n"
                         "|--------|------|---------|-----|--------|")
            for d in sorted(by_tag[tag], key=lambda x: (x.path or "", x.method or "")):
                parts.append(f"| `{d.method}` | `{d.path}` | {d.title} "
                             f"| [📄]({_doc_link(d, module_slug, False)}) | [↗]({d.source_url}) |")
    if others:
        parts.append("\n## Guides\n")
        for d in sorted(others, key=lambda x: x.title):
            parts.append(f"- [{d.title}]({_doc_link(d, module_slug, False)}) · [source]({d.source_url})")
    return "\n".join(parts) + "\n"


def _index_md(ds: DocSet, mm: ModuleMap) -> str:
    eps = [d for d in ds.documents if d.kind == "endpoint"]
    others = [d for d in ds.documents if d.kind != "endpoint"]
    parts = [f"# {ds.name} — Master Index\n\n**{len(eps)} endpoints + {len(others)} content docs.**\n"]
    if eps:
        parts.append("\n## Endpoints\n\n| Module | Tag | Method | Path | operationId | Summary | File | Source |\n"
                     "|--------|-----|--------|------|-------------|---------|------|--------|")
        for d in sorted(eps, key=lambda x: (mm.assignments[x.id], x.path or "", x.method or "")):
            mod = mm.assignments[d.id]
            parts.append(f"| {mod} | `{d.tag or ''}` | `{d.method}` | `{d.path}` "
                         f"| `{d.operation_id or ''}` | {d.title} "
                         f"| [📄]({_doc_link(d, mod, True)}) | [↗]({d.source_url}) |")
    if others:
        parts.append("\n## Guides & Concepts\n\n| Module | Title | File | Source |\n"
                     "|--------|-------|------|--------|")
        for d in sorted(others, key=lambda x: (mm.assignments[x.id], x.title)):
            mod = mm.assignments[d.id]
            parts.append(f"| {mod} | {d.title} | [📄]({_doc_link(d, mod, True)}) | [↗]({d.source_url}) |")
    return "\n".join(parts) + "\n"


def emit_skill(ds: DocSet, mm: ModuleMap, meta: SkillMeta, ws: Workspace, out_dir: Path,
               organize_info: dict | None = None) -> Path:
    skill_dir = out_dir if out_dir.name == ds.name else out_dir / ds.name
    skill_dir.mkdir(parents=True, exist_ok=True)
    previous = _previous_files(skill_dir)
    files: dict[str, str] = {}

    def write(rel: str, text: str) -> None:
        p = skill_dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        files[rel] = sha256_text(text)

    docs_by_module: dict[str, list[DocumentMeta]] = defaultdict(list)
    for doc in ds.documents:
        docs_by_module[mm.assignments[doc.id]].append(doc)

    for doc in ds.documents:
        mod = mm.assignments[doc.id]
        text = (ws.documents_dir / doc.filename).read_text(encoding="utf-8")
        text = set_front_matter_field(text, "module", mod, first=True)
        write(_doc_link(doc, mod, True), text)

    for module in mm.modules:
        docs = docs_by_module.get(module.slug, [])
        write(f"{module.slug}/README.md", _module_readme(ds, module.slug, module.title, docs))

    write("SKILL.md", _skill_md(ds, mm, meta))
    write("INDEX.md", _index_md(ds, mm))
    toc = "\n".join(
        f"- [{m.title}]({m.slug}/README.md) — {len(docs_by_module.get(m.slug, []))} docs"
        for m in mm.modules
    )
    write("README.md", f"# {ds.name}\n\nGenerated by rag-skill. Start at [SKILL.md](SKILL.md).\n\n{toc}\n")
    src_lines = "\n".join(f"- {p.adapter}: {p.location}" for p in ds.sources)
    write("REGENERATE.md",
          f"# Regenerating\n\nBuilt by rag-skill {__version__}. "
          f"Run: `rag-skill update <this-dir>`\n\nSources:\n{src_lines}\n")

    lock = {
        "ragskillVersion": __version__,
        "name": ds.name,
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "sources": [p.model_dump() for p in ds.sources],
        "organize": organize_info or {"provider": "fallback"},
        "moduleMap": mm.model_dump(),
        "files": files,
    }
    lock_text = json.dumps(lock, indent=2, ensure_ascii=False)
    (skill_dir / "ragskill.lock.json").write_text(lock_text, encoding="utf-8")
    _prune_stale(skill_dir, previous, files, ws)
    return skill_dir


def _previous_files(skill_dir: Path) -> dict[str, str]:
    """The rel→hash map the last build of this directory recorded, if any."""
    lock = skill_dir / "ragskill.lock.json"
    if not lock.exists():
        return {}
    try:
        return json.loads(lock.read_text(encoding="utf-8")).get("files", {}) or {}
    except (json.JSONDecodeError, OSError):
        return {}


def _generated_files(skill_dir: Path) -> set[str]:
    """Documents that carry rag-skill's own front matter.

    A build that was interrupted leaves files behind without ever writing a lockfile
    to record them, so they are invisible to the lock-based comparison and every
    later `validate` reports them as orphans. The `contentHash` line is the marker
    this tool stamps on everything it writes.
    """
    found = set()
    for path in skill_dir.rglob("*.md"):
        try:
            head = path.read_text(encoding="utf-8")[:600]
        except OSError:
            continue
        if head.startswith("---\n") and "\ncontentHash: sha256:" in head:
            found.add(str(path.relative_to(skill_dir)))
    return found


def _prune_stale(skill_dir: Path, previous: dict[str, str], written: dict[str, str],
                 ws: Workspace) -> None:
    """Remove documents a previous build produced that this one no longer produces.

    Rebuilding into an existing directory used to leave orphans behind, so a skill
    accumulated endpoints the documentation had dropped — exactly the sort of thing
    an agent would then cite. Only files this tool generated *and* nobody has edited
    since are removed; anything hand-edited is kept and reported.
    """
    for rel in sorted((set(previous) | _generated_files(skill_dir)) - set(written)):
        path = skill_dir / rel
        if not path.is_file():
            continue
        try:
            current = sha256_text(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if rel in previous and current != previous[rel]:
            ws.report.notes.append(f"kept hand-edited file no longer generated: {rel}")
            continue
        path.unlink()
        ws.report.removed.append(rel)
    for directory in sorted((p for p in skill_dir.rglob("*") if p.is_dir()),
                            key=lambda p: -len(p.parts)):
        if not any(directory.iterdir()):
            directory.rmdir()
