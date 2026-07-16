from __future__ import annotations

import json
from pathlib import Path

from rag_skill.adapters.base import Workspace
from rag_skill.docset import DocSet
from rag_skill.organize.fallback import Module, ModuleMap, SkillMeta
from rag_skill.organize.provider import LLMProvider, ProviderCallError

_SLUG_PATTERN = "^[a-z0-9]+(-[a-z0-9]+)*$"

MODULE_MAP_SCHEMA = {
    "type": "object",
    "required": ["modules", "assignments"],
    "properties": {
        "modules": {
            "type": "array", "minItems": 1, "maxItems": 20,
            "items": {
                "type": "object", "required": ["slug", "title"],
                "properties": {"slug": {"type": "string", "pattern": _SLUG_PATTERN},
                               "title": {"type": "string"},
                               "description": {"type": "string"}},
            },
        },
        "assignments": {"type": "object", "additionalProperties": {"type": "string"}},
    },
}

MODULE_MAP_PROMPT = """You are organizing an API documentation skill for coding agents.
Read ./inventory.json — a JSON list of documents with fields: id, title, kind
(endpoint|guide|concept), tag, method, path, url.

Group the documents into coherent modules that mirror how the official documentation
organizes content: group endpoints by their tag/resource, and guides/concepts by their
section or theme. Use at most 20 modules. Slugs must be kebab-case.

Write ONLY a JSON file at ./out/module-map.json with this exact shape:
{"modules": [{"slug": "...", "title": "...", "description": "..."}],
 "assignments": {"<document id>": "<module slug>"}}

Hard rules: every document id from inventory.json appears in assignments exactly once;
every assignment value is one of your module slugs. Do not write any other file.
Do not print JSON to stdout."""

_MAX_ATTEMPTS = 3


class OrganizeError(Exception):
    pass


def _inventory(ds: DocSet) -> list[dict]:
    return [{"id": d.id, "title": d.title[:120], "kind": d.kind, "tag": d.tag,
             "method": d.method, "path": d.path, "url": d.source_url}
            for d in ds.documents]


def _validate_module_map(data: dict, ids: set[str]) -> str | None:
    slugs = [m["slug"] for m in data["modules"]]
    if len(set(slugs)) != len(slugs):
        return "duplicate module slugs"
    assigned = set(data["assignments"].keys())
    if assigned != ids:
        missing, extra = ids - assigned, assigned - ids
        return f"assignments mismatch: missing={sorted(missing)[:5]} extra={sorted(extra)[:5]}"
    bad = {v for v in data["assignments"].values()} - set(slugs)
    if bad:
        return f"assignment values not in module slugs: {sorted(bad)[:5]}"
    return None


def _run_stage(provider: LLMProvider, ws: Workspace, stage: str, base_prompt: str,
               schema: dict, inputs: dict[str, str], semantic_check) -> dict:
    prompt = base_prompt
    last = "no attempts made"
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        call_dir = ws.root / "llm" / stage / f"attempt-{attempt}"
        call_dir.mkdir(parents=True, exist_ok=True)
        for fname, text in inputs.items():
            (call_dir / fname).parent.mkdir(parents=True, exist_ok=True)
            (call_dir / fname).write_text(text, encoding="utf-8")
        (call_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
        try:
            data = provider.complete(prompt, call_dir, call_dir / "out" / f"{stage}.json", schema)
        except ProviderCallError as exc:
            last = str(exc)
        else:
            reason = semantic_check(data)
            if reason is None:
                return data
            last = reason
        prompt = base_prompt + f"\n\nPrevious attempt failed validation: {last}"
    raise OrganizeError(last)


def llm_module_map(provider: LLMProvider, ds: DocSet, ws: Workspace) -> ModuleMap:
    inventory = _inventory(ds)
    ids = {d["id"] for d in inventory}
    data = _run_stage(
        provider, ws, "module-map", MODULE_MAP_PROMPT, MODULE_MAP_SCHEMA,
        {"inventory.json": json.dumps(inventory, indent=2, ensure_ascii=False)},
        lambda d: _validate_module_map(d, ids),
    )
    return ModuleMap(
        modules=[Module(slug=m["slug"], title=m["title"],
                        description=m.get("description", "")) for m in data["modules"]],
        assignments=dict(data["assignments"]),
    )
