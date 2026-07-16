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


SKILL_META_SCHEMA = {
    "type": "object",
    "required": ["description", "overviewMd", "authMd", "rules", "antiPatterns"],
    "properties": {
        "description": {"type": "string", "minLength": 50, "maxLength": 1024},
        "overviewMd": {"type": "string"},
        "authMd": {"type": "string"},
        "rules": {"type": "array", "minItems": 1, "items": {"type": "string"}},
        "antiPatterns": {"type": "array", "minItems": 1, "items": {"type": "string"}},
    },
}

SKILL_META_PROMPT = """You are writing the SKILL.md metadata for an Agent Skill that mirrors
API documentation. Read ./facts.json (auth schemes, servers, API versions, document counts)
and the sample documents under ./samples/.

Write ONLY a JSON file at ./out/skill-meta.json with this exact shape:
{"description": "...", "overviewMd": "...", "authMd": "...",
 "rules": ["..."], "antiPatterns": ["..."]}

Hard rules:
- description: starts with "Use when", max 1024 characters, written in English, and ends
  with a list of trigger keywords in BOTH English and Portuguese (integration terms,
  resource names, common phrasings a developer would type).
- authMd: describe ONLY the authentication schemes present in facts.json — never mention
  schemes that are not there.
- overviewMd: 2-4 sentences, English.
- rules and antiPatterns: 3-6 short imperative items each, faithful-first (copy schemas
  exactly, always cite sourceUrl, never invent endpoints).
Do not write any other file. Do not print JSON to stdout."""

_AUTH_FACT_TYPES = {
    ("http", "bearer"): "bearer",
    ("http", "basic"): "basic",
    ("oauth2", ""): "oauth",
    ("apikey", ""): "api key",
}
_AUTH_MENTIONS = {"bearer": ["bearer"], "oauth": ["oauth"], "api key": ["api key", "apikey"],
                  "basic": ["basic auth", "http basic", "basic authentication"]}


def _auth_types_in_facts(facts: dict) -> set[str]:
    types: set[str] = set()
    for scheme in facts.get("authSchemes", []):
        stype = str(scheme.get("type", "")).lower()
        sub = str(scheme.get("scheme", "")).lower()
        for (t, s), label in _AUTH_FACT_TYPES.items():
            if stype == t and (s == "" or sub == s):
                types.add(label)
    return types


def _validate_skill_meta(data: dict, facts: dict) -> str | None:
    if "Use when" not in data["description"]:
        return 'description must contain "Use when"'
    allowed = _auth_types_in_facts(facts)
    mentioned = {label for label, needles in _AUTH_MENTIONS.items()
                 if any(n in data["authMd"].lower() for n in needles)}
    orphan = mentioned - allowed
    if orphan:
        return (f"authMd mentions schemes not present in facts.json: {sorted(orphan)}; "
                f"allowed: {sorted(allowed) or 'none'}")
    return None


def llm_skill_meta(provider: LLMProvider, ds: DocSet, ws: Workspace) -> SkillMeta:
    inputs = {"facts.json": json.dumps(ds.facts, indent=2, ensure_ascii=False)}
    for doc in ds.documents[:6]:
        path = ws.documents_dir / doc.filename
        if path.exists():
            inputs[f"samples/{doc.filename}"] = path.read_text(encoding="utf-8")[:2000]
    data = _run_stage(provider, ws, "skill-meta", SKILL_META_PROMPT, SKILL_META_SCHEMA,
                      inputs, lambda d: _validate_skill_meta(d, ds.facts))
    return SkillMeta(description=data["description"], overview_md=data["overviewMd"],
                     auth_md=data["authMd"], rules=list(data["rules"]),
                     anti_patterns=list(data["antiPatterns"]))
