from __future__ import annotations

import json
import shutil
from pathlib import Path

from rag_skill.adapters.base import Source, Workspace
from rag_skill.docset import sha256_text
from rag_skill.emit.skill import emit_skill
from rag_skill.normalize import normalize
from rag_skill.organize.fallback import Module, ModuleMap, fallback_module_map, fallback_skill_meta

_SPEC_ADAPTERS = {"openapi", "pdf", "gitrepo", "localfiles"}


def _hash_file(path: Path) -> str:
    return sha256_text(path.read_text(encoding="utf-8"))


def reconcile(new_dir: Path, skill_dir: Path, lock_files: dict[str, str], force: bool,
              allow_delete: bool = True) -> dict:
    result = {"added": [], "changed": [], "removed": [], "preserved": [], "warnings": []}
    new_files = {p.relative_to(new_dir).as_posix() for p in new_dir.rglob("*")
                 if p.is_file() and p.name != "ragskill.lock.json"}

    for rel in sorted(new_files):
        src, dst = new_dir / rel, skill_dir / rel
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            result["added"].append(rel)
            continue
        edited = _hash_file(dst) != lock_files.get(rel)
        if edited and not force:
            result["preserved"].append(rel)
            continue
        if _hash_file(dst) != _hash_file(src):
            shutil.copy2(src, dst)
            result["changed"].append(rel)

    for rel in sorted(lock_files):
        if rel == "ragskill.lock.json":
            continue
        if rel in new_files:
            continue
        dst = skill_dir / rel
        if not dst.exists():
            continue
        if _hash_file(dst) != lock_files[rel] and not force:
            result["preserved"].append(rel)
            continue
        if not allow_delete:
            continue
        dst.unlink()
        result["removed"].append(rel)
    return result


def update_skill(skill_dir: Path, force: bool = False, reorganize: bool = False) -> dict:
    lock = json.loads((skill_dir / "ragskill.lock.json").read_text(encoding="utf-8"))
    name = lock["name"]
    lock_adapters = {pin["adapter"] for pin in lock.get("sources", [])}
    has_unrebuilt = bool(lock_adapters - _SPEC_ADAPTERS)
    sources = []
    for pin in lock.get("sources", []):
        if pin["adapter"] not in _SPEC_ADAPTERS:
            continue
        opts = {}
        if pin.get("version"):
            opts["pin_version"] = pin["version"]
        if pin.get("recipe_version"):
            opts["recipe_version"] = pin["recipe_version"]
        if pin.get("include"):
            opts["include"] = pin["include"]
        sources.append(Source(id=pin["id"], location=pin["location"],
                              adapter=pin["adapter"], options=opts))

    ws = Workspace(root=skill_dir.parent / f".ragskill-update-{name}")
    from rag_skill.adapters.openapi import OpenAPIAdapter
    from rag_skill.adapters.gitrepo import GitRepoAdapter
    from rag_skill.adapters.localfiles import LocalFilesAdapter
    from rag_skill.adapters.pdf import PdfAdapter

    registry = {"openapi": OpenAPIAdapter(), "gitrepo": GitRepoAdapter(),
                "localfiles": LocalFilesAdapter(), "pdf": PdfAdapter()}
    raw_docs = []
    for src in sources:
        raw_docs.extend(registry[src.adapter].ingest(src, ws))

    ds = normalize(raw_docs, sources, name=name, ws=ws)
    if reorganize:
        mm = fallback_module_map(ds)
    else:
        lm = lock.get("moduleMap", {})
        mm = ModuleMap(
            modules=[Module(**m) for m in lm.get("modules", [])],
            assignments=dict(lm.get("assignments", {})),
        )
        # documentos novos (sem atribuição prévia) caem no fallback
        fallback = fallback_module_map(ds)
        for doc in ds.documents:
            if doc.id not in mm.assignments:
                slug = fallback.assignments[doc.id]
                mm.assignments[doc.id] = slug
                if slug not in {x.slug for x in mm.modules}:
                    mm.modules.append(next(x for x in fallback.modules if x.slug == slug))
    meta = fallback_skill_meta(ds, name)

    new_dir = ws.root / "emit" / name
    if new_dir.exists():
        shutil.rmtree(new_dir)
    emit_skill(ds, mm, meta, ws, ws.root / "emit",
               organize_info=lock.get("organize", {"provider": "fallback"}))

    result = reconcile(new_dir, skill_dir, lock.get("files", {}), force,
                       allow_delete=not has_unrebuilt)
    result.setdefault("warnings", [])
    if has_unrebuilt:
        unrebuilt = sorted(lock_adapters - _SPEC_ADAPTERS)
        result["warnings"].append(
            f"content sources ({unrebuilt}) were not rebuilt — their files are preserved "
            "as-is; run a full `build` to refresh them.")

    new_lock = json.loads((new_dir / "ragskill.lock.json").read_text(encoding="utf-8"))
    (skill_dir / "ragskill.lock.json").write_text(json.dumps(new_lock, indent=2, ensure_ascii=False),
                                                  encoding="utf-8")
    return result
