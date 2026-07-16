from __future__ import annotations

import re
from pathlib import Path

import typer

app = typer.Typer(help="Turn documentation sources into Agent Skills.", no_args_is_help=True)

_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

EXIT_STRUCTURAL = 1
EXIT_PARTIAL = 2
EXIT_VALIDATION = 3
EXIT_USAGE = 4


@app.callback()
def main() -> None:
    """rag-skill: documentation → Agent Skill."""


@app.command()
def build(
    sources: list[str] = typer.Argument(..., help="Documentation sources (OpenAPI file/URL)"),
    name: str = typer.Option(..., "--name", help="Skill name (kebab-case, <=64 chars)"),
    out: Path = typer.Option(Path("."), "--out", help="Output directory"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Skip LLM organization (fallback only)"),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation"),
) -> None:
    """Build an Agent Skill from documentation sources."""
    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.openapi import OpenAPIAdapter
    from rag_skill.emit.skill import emit_skill
    from rag_skill.emit.validate import validate_skill
    from rag_skill.normalize import normalize
    from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta

    if not _NAME_RE.match(name) or len(name) > 64:
        typer.secho(f"invalid --name {name!r}: must be kebab-case [a-z0-9-], <=64 chars", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    adapter = OpenAPIAdapter()
    srcs = [Source(id=f"s{i+1}", location=loc, adapter=adapter.name)
            for i, loc in enumerate(sources)]

    ws = Workspace(root=Path(f".ragskill-{name}"))
    raw_docs = []
    for src in srcs:
        probe = adapter.probe(src)
        if probe.score == 0.0:
            typer.secho(f"structural failure: {src.location} is not a parseable OpenAPI spec "
                        f"(other adapters land in later releases)", err=True, fg="red")
            raise typer.Exit(EXIT_STRUCTURAL)
        typer.echo(f"[{src.id}] {probe.metadata.get('title', '')} — "
                   f"{probe.metadata.get('operations', 0)} operations")
        raw_docs.extend(adapter.ingest(src, ws))

    ds = normalize(raw_docs, srcs, name=name, ws=ws)
    counts = ds.facts["counts"]
    typer.echo(f"normalized: {counts['endpoint']} endpoints, "
               f"{counts['guide']} guides, {counts['concept']} concepts")

    mm = fallback_module_map(ds)
    meta = fallback_skill_meta(ds, name)
    if not no_llm:
        typer.secho("note: LLM organize not available yet — using deterministic fallback",
                    fg="yellow")

    skill_dir = emit_skill(ds, mm, meta, ws, out)
    errors, warnings = validate_skill(skill_dir)
    for w in warnings:
        typer.secho(f"warning: {w}", fg="yellow")
    if errors:
        for e in errors:
            typer.secho(f"error: {e}", err=True, fg="red")
        raise typer.Exit(EXIT_VALIDATION)
    typer.secho(f"skill written to {skill_dir}", fg="green")


@app.command()
def validate(skill_dir: Path = typer.Argument(..., help="Skill directory")) -> None:
    """Validate an emitted skill."""
    from rag_skill.emit.validate import validate_skill

    errors, warnings = validate_skill(skill_dir)
    for w in warnings:
        typer.secho(f"warning: {w}", fg="yellow")
    for e in errors:
        typer.secho(f"error: {e}", err=True, fg="red")
    if errors:
        raise typer.Exit(EXIT_VALIDATION)
    typer.secho("valid", fg="green")


@app.command()
def detect(
    url: str = typer.Argument(..., help="Documentation site URL"),
    api_version: str = typer.Option(None, "--api-version", help="vN | legacy | all"),
    refresh: bool = typer.Option(False, "--refresh", help="Bypass HTTP cache"),
    ignore_robots: bool = typer.Option(False, "--ignore-robots", help="Skip robots.txt checks"),
) -> None:
    """Probe a documentation site and print the extraction plan (no build)."""
    from pathlib import Path as _Path

    from rag_skill.detect import detect as run_detect
    from rag_skill.net import FetchSession

    with FetchSession(cache_dir=_Path(".ragskill-detect-cache"), refresh=refresh,
                      respect_robots=not ignore_robots) as session:
        plan = run_detect(url, session, api_version)
    typer.echo(f"seed:     {plan.seed}")
    typer.echo(f"platform: {plan.platform or '-'} (score {plan.platform_score})")
    for c in plan.specs:
        marker = "*" if c in plan.chosen_specs else " "
        typer.echo(f"  spec {marker} {c.version_token or 'legacy':7} {c.operations:4} ops  {c.url}")
    typer.echo(f"content:  {plan.content_adapter or '-'} ({plan.content_pages} pages)")
    for note in plan.notes:
        typer.secho(f"note: {note}", fg="yellow")
    if not plan.chosen_specs and plan.content_adapter is None:
        raise typer.Exit(EXIT_STRUCTURAL)


if __name__ == "__main__":
    app()
