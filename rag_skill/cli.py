from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

import httpx
import typer

app = typer.Typer(help="Turn documentation sources into Agent Skills.", no_args_is_help=True)

_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

EXIT_STRUCTURAL = 1
EXIT_PARTIAL = 2
EXIT_VALIDATION = 3
EXIT_USAGE = 4

_BROWSER_MODES = {"auto", "on", "off"}

_PDF_ENGINES = {"auto", "docling", "poppler"}


@app.callback()
def main() -> None:
    """rag-skill: documentation → Agent Skill."""


_KNOWN_COMMANDS = {"build", "detect", "validate", "setup", "install", "update", "exec"}

_COMMON_SUBDOMAINS = {"www", "docs", "doc", "documentation", "developer", "developers",
                      "dev", "api", "apis", "apidocs", "api-docs", "api-reference",
                      "reference", "platform", "portal", "help", "wiki", "support",
                      "learn", "guides", "cloud", "console", "app"}
# Labels that are part of the public suffix rather than the name: efipay.com.br.
_SUFFIX_LABELS = {"com", "co", "org", "net", "gov", "edu", "ac", "gob", "io", "ai",
                  "dev", "me", "app", "br", "uk", "us", "eu", "sh", "ly", "so", "xyz"}


def derive_name(source: str) -> str:
    """Auto-derive a skill name from a URL host or file/folder name (exec mode)."""
    from rag_skill.textutil import slugify

    if source.startswith(("http://", "https://")):
        base = _brand_label(urlparse(source).netloc.split(":")[0])
    else:
        base = Path(source).stem or "docs"
    base = slugify(base) or "docs"
    return base if base.startswith("more-us-") else f"more-us-{base}"


def _brand_label(host: str) -> str:
    """The vendor's name inside a docs hostname.

    The brand is the first label that is neither a generic docs subdomain nor part of
    the public suffix. That reads left to right, which is what docs hostnames do:
    hyperliquid.gitbook.io is hyperliquid and codeconnect.fisglobal.com is
    codeconnect, while api-docs.deepseek.com is deepseek and platform.openai.com is
    openai — the generic prefixes are skipped rather than mistaken for the name.
    """
    labels = [part.lower() for part in host.split(".") if part]
    meaningful = [label for label in labels
                  if label not in _COMMON_SUBDOMAINS and label not in _SUFFIX_LABELS]
    if meaningful:
        return meaningful[0]
    return next((label for label in labels if label not in _SUFFIX_LABELS), "docs")


_REPO_HOSTS = {"github.com", "www.github.com", "gitlab.com", "www.gitlab.com",
               "bitbucket.org", "codeberg.org"}


def _is_repo_url(loc: str) -> bool:
    """A clonable repository URL — not merely a URL that mentions a forge.

    `docs.github.com/en/rest` is GitHub's documentation *site*; cloning it is not a
    thing. A repo URL lives on the forge's own host and names an owner and a repo.
    """
    if loc.endswith(".git"):
        return True
    parsed = urlparse(loc)
    if parsed.netloc.lower() not in _REPO_HOSTS:
        return False
    segments = [s for s in parsed.path.split("/") if s]
    return len(segments) >= 2


def _shim_argv(argv: list[str]) -> list[str]:
    """`rag-skill <url>` == `rag-skill exec <url>`: insert 'exec' when the first
    argument is not a known command nor a flag."""
    if len(argv) > 1 and argv[1] not in _KNOWN_COMMANDS and not argv[1].startswith("-"):
        return [argv[0], "exec", *argv[1:]]
    return argv


def cli_main() -> None:
    """Console entry point with the bare-URL shim."""
    import sys

    sys.argv = _shim_argv(sys.argv)
    app()


def _make_renderer(mode: str):
    """Build a Renderer per --browser mode, or None. Returns (renderer, error_msg)."""
    if mode not in _BROWSER_MODES:
        return None, f"invalid --browser {mode!r}: must be one of auto|on|off"
    from rag_skill.browser import PlaywrightRenderer, browser_available

    if mode == "off":
        return None, None
    if not browser_available():
        if mode == "on":
            return None, ("browser rendering requested but Playwright is not installed. "
                          "Install with: uv sync --extra browser && uv run playwright install chromium")
        return None, None  # auto: silently skip
    return PlaywrightRenderer(), None


@app.command()
def build(
    sources: list[str] = typer.Argument(..., help="Docs site URL, OpenAPI file/URL"),
    name: str = typer.Option(..., "--name", help="Skill name (kebab-case, <=64 chars)"),
    out: Path = typer.Option(Path("."), "--out", help="Output directory"),
    adapter: str = typer.Option(None, "--adapter", help="Force adapter: openapi|llmstxt|crawl"),
    spec: list[str] = typer.Option(None, "--spec",
                                   help="OpenAPI spec URL(s) to use for this site (repeatable)"),
    api_version: str = typer.Option(None, "--api-version", help="vN | legacy | all"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Skip LLM organization (fallback only)"),
    require_llm: bool = typer.Option(False, "--require-llm",
                                     help="Fail (exit 4) if the LLM provider is unavailable"),
    model: str = typer.Option(None, "--model", help="LLM model override"),
    max_pages: int = typer.Option(0, "--max-pages",
                                  help="Cap the number of documentation pages fetched (0 = no cap)"),
    refresh: bool = typer.Option(False, "--refresh", help="Bypass HTTP cache"),
    ignore_robots: bool = typer.Option(False, "--ignore-robots", help="Skip robots.txt checks"),
    browser: str = typer.Option("auto", "--browser", help="SPA rendering: auto|on|off"),
    pdf_engine: str = typer.Option("auto", "--pdf-engine", help="PDF engine: auto|docling|poppler"),
    include: list[str] = typer.Option(None, "--include", help="Glob(s) for git repo sources"),
    fis_base: str = typer.Option("https://codeconnect.fisglobal.com", "--fis-base",
                                 hidden=True, help="FIS Code Connect base URL (testing)"),
    yes: bool = typer.Option(False, "--yes", help="Skip confirmation"),
) -> None:
    """Build an Agent Skill from documentation sources."""
    import re as _re

    from rag_skill.adapters.base import Source, Workspace
    from rag_skill.adapters.crawl import CrawlAdapter
    from rag_skill.adapters.fis_codeconnect import FisCodeConnectAdapter
    from rag_skill.adapters.gitrepo import GitRepoAdapter
    from rag_skill.adapters.llmstxt import LlmsTxtAdapter
    from rag_skill.adapters.localfiles import LocalFilesAdapter
    from rag_skill.adapters.openapi import OpenAPIAdapter
    from rag_skill.adapters.pdf import PdfAdapter
    from rag_skill.detect import detect as run_detect
    from rag_skill.emit.skill import emit_skill
    from rag_skill.emit.validate import validate_skill
    from rag_skill.net import FetchSession
    from rag_skill.normalize import normalize

    if not _NAME_RE.match(name) or len(name) > 64:
        typer.secho(f"invalid --name {name!r}: must be kebab-case [a-z0-9-], <=64 chars",
                    err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    if no_llm and require_llm:
        typer.secho("--no-llm and --require-llm are mutually exclusive", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    renderer, browser_err = _make_renderer(browser)
    if browser_err is not None:
        typer.secho(f"error: {browser_err}", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    if pdf_engine not in _PDF_ENGINES:
        typer.secho(f"invalid --pdf-engine {pdf_engine!r}: must be one of auto|docling|poppler",
                    err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    from rag_skill.convert import converters_available

    if not converters_available():
        # Without a converter every HTML page silently extracts to nothing, and the
        # build fails later with an unrelated-looking "no documents ingested".
        typer.secho("error: no HTML→markdown converter available (trafilatura, markitdown "
                    "and markdownify all failed to import). Reinstall the dependencies: "
                    "uv sync  (or: pip install -e .)", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    ws = Workspace(root=Path(f".ragskill-{name}"))
    session = FetchSession(cache_dir=ws.cache_dir, refresh=refresh,
                           respect_robots=not ignore_robots)
    openapi = OpenAPIAdapter(session=session)

    spec_sources: list[Source] = []
    content_sources: list[Source] = []
    detected_pages = 0
    sid = 0

    def _next_id() -> str:
        nonlocal sid
        sid += 1
        return f"s{sid}"

    try:
        try:
            for loc in sources:
                path_like = Path(loc)
                if loc.lower().endswith(".pdf"):
                    spec_sources.append(Source(id=_next_id(), location=loc, adapter="pdf"))
                    continue
                if path_like.is_dir():
                    kind = "gitrepo" if (path_like / ".git").exists() else "localfiles"
                    spec_sources.append(Source(id=_next_id(), location=loc, adapter=kind,
                                               options={"include": list(include)} if include else {}))
                    continue
                if loc.startswith("git+") or _is_repo_url(loc):
                    spec_sources.append(Source(
                        id=_next_id(), location=loc.removeprefix("git+"), adapter="gitrepo",
                        options={"include": list(include)} if include else {}))
                    continue

                if adapter == "fis-codeconnect" or (
                        loc.startswith(("http://", "https://"))
                        and "codeconnect.fisglobal.com" in urlparse(loc).netloc):
                    import time as _time
                    spec_sources.append(Source(id=_next_id(), location=loc, adapter="fis-codeconnect",
                                               options={"now_ms": int(_time.time() * 1000)}))
                    continue

                is_url = loc.startswith(("http://", "https://"))
                if adapter in ("llmstxt", "crawl") and is_url:
                    content_sources.append(Source(id=_next_id(), location=loc, adapter=adapter,
                                                  options={"max_pages": max_pages}))
                    continue
                direct = openapi.probe(Source(id="probe", location=loc, adapter="openapi"))
                if direct.score == 1.0:
                    spec_sources.append(Source(id=_next_id(), location=loc, adapter="openapi"))
                    continue
                if not is_url:
                    typer.secho(f"structural failure: {loc} is not a parseable OpenAPI spec, "
                                f"PDF, directory or git repo", err=True, fg="red")
                    raise typer.Exit(EXIT_STRUCTURAL)

                plan = run_detect(loc, session, api_version, renderer=renderer,
                                  extra_specs=list(spec or []))
                typer.echo(f"[detect] platform={plan.platform or '-'} "
                           f"specs={len(plan.specs)} content={plan.content_adapter or '-'} "
                           f"({plan.content_pages} pages)")
                for note in plan.notes:
                    typer.secho(f"note: {note}", fg="yellow")
                if not plan.chosen_specs and plan.content_adapter is None:
                    typer.secho("structural failure: nothing extractable detected at "
                                f"{loc} — see notes above", err=True, fg="red")
                    raise typer.Exit(EXIT_STRUCTURAL)
                if not yes and not typer.confirm("Proceed with this plan?", default=True):
                    raise typer.Exit(EXIT_USAGE)
                for cand in plan.chosen_specs:
                    location = cand.url
                    if cand.inline is not None:
                        # The spec was inlined in the page; write it out so the normal
                        # OpenAPI adapter can ingest it like any other file.
                        import json as _json

                        stem = _re.sub(r"[^a-z0-9]+", "-", cand.url.lower())[-60:]
                        inline_path = ws.raw_dir / f"embedded{stem}.json"
                        inline_path.write_text(_json.dumps(cand.inline), encoding="utf-8")
                        location = str(inline_path)
                    spec_sources.append(Source(
                        id=_next_id(), location=location, adapter="openapi",
                        options={"robots_exempt": cand.origin in ("known-spec", "catalog")}))
                if plan.content_adapter:
                    content_sources.append(Source(
                        id=_next_id(), location=loc, adapter=plan.content_adapter,
                        options={"platform": plan.platform, "max_pages": max_pages,
                                 "fallback_adapter": plan.fallback_adapter}))
                    detected_pages += plan.content_pages

            spec_adapters = {
                "openapi": openapi,
                "pdf": PdfAdapter(session=session, engine=pdf_engine),
                "gitrepo": GitRepoAdapter(),
                "localfiles": LocalFilesAdapter(),
                "fis-codeconnect": FisCodeConnectAdapter(base_url=fis_base),
            }
            raw_docs = []
            for src in spec_sources:
                try:
                    raw_docs.extend(spec_adapters[src.adapter].ingest(src, ws))
                except (ValueError, OSError, httpx.HTTPError) as exc:
                    typer.secho(f"structural failure ingesting {src.location}: {exc}",
                                err=True, fg="red")
                    raise typer.Exit(EXIT_STRUCTURAL)

            skip_slugs = sorted({
                _re.sub(r"[^a-z0-9]", "", (d.content["operation"].get("operationId") or "").lower())
                for d in raw_docs
                if d.raw_type == "openapi-operation" and d.content["operation"].get("operationId")
            } - {""})

            content_adapters = {"llmstxt": LlmsTxtAdapter(session, renderer=renderer),
                                "crawl": CrawlAdapter(session, renderer=renderer)}
            for src in content_sources:
                src.options.setdefault("skip_slugs", skip_slugs)
                produced = content_adapters[src.adapter].ingest(src, ws)
                fallback = src.options.get("fallback_adapter")
                if not produced and fallback:
                    # The chosen index led nowhere — Netlify's sitemap lists 417 pages
                    # that are all empty JS shells, while its llms.txt serves real
                    # markdown. Try the other index before giving up on the source.
                    typer.secho(f"note: {src.adapter} ingested nothing from {src.location} "
                                f"— retrying with {fallback}", fg="yellow")
                    src.adapter = fallback
                    produced = content_adapters[fallback].ingest(src, ws)
                raw_docs.extend(produced)
        finally:
            for url in session.robots_exempt_used:
                if url not in ws.report.robots_exempt:
                    ws.report.robots_exempt.append(url)
            session.close()

        if not raw_docs:
            if renderer is None and browser != "on" and detected_pages:
                typer.secho(
                    f"structural failure: no documents ingested — the {detected_pages} pages "
                    "fetched appear to be a JavaScript-rendered SPA (empty HTML shells). Retry "
                    "with --browser on (needs: uv sync --extra browser && "
                    "playwright install chromium).",
                    err=True, fg="red")
            else:
                typer.secho("structural failure: no documents ingested", err=True, fg="red")
            raise typer.Exit(EXIT_STRUCTURAL)

        for u in ws.report.robots_exempt:
            typer.secho(f"note: robots.txt exemption applied (documented API recipe): {u}",
                        fg="yellow")

        ds = normalize(raw_docs, spec_sources + content_sources, name=name, ws=ws)
        counts = ds.facts["counts"]
        typer.echo(f"normalized: {counts['endpoint']} endpoints, "
                   f"{counts['guide']} guides, {counts['concept']} concepts")

        mm = meta = None
        organize_info: dict = {"provider": "fallback", "reason": "--no-llm"}
        if not no_llm:
            from rag_skill.organize.organizer import OrganizeError, llm_module_map, llm_skill_meta
            from rag_skill.organize.provider import CopilotCLIProvider

            provider = CopilotCLIProvider(model=model)
            if not provider.available():
                if require_llm:
                    typer.secho("error: --require-llm set but Copilot CLI is unavailable",
                                err=True, fg="red")
                    raise typer.Exit(EXIT_USAGE)
                typer.secho("note: Copilot CLI unavailable — using deterministic fallback", fg="yellow")
                organize_info = {"provider": "fallback", "reason": "copilot unavailable"}
            else:
                try:
                    mm = llm_module_map(provider, ds, ws)
                    meta = llm_skill_meta(provider, ds, ws)
                    organize_info = {"provider": provider.name, "model": model or "default"}
                except OrganizeError as exc:
                    if require_llm:
                        typer.secho(f"error: LLM organize failed: {exc}", err=True, fg="red")
                        raise typer.Exit(EXIT_USAGE)
                    typer.secho(f"note: LLM organize failed ({exc}) — using fallback", fg="yellow")
                    mm = meta = None
                    organize_info = {"provider": "fallback", "reason": str(exc)}

        from rag_skill.organize.fallback import fallback_module_map, fallback_skill_meta

        if mm is None:
            mm = fallback_module_map(ds)
        if meta is None:
            meta = fallback_skill_meta(ds, name)
        ws.report.organize = organize_info

        skill_dir = emit_skill(ds, mm, meta, ws, out, organize_info=organize_info)
        errors, warnings = validate_skill(skill_dir)
        for w in warnings:
            typer.secho(f"warning: {w}", fg="yellow")
        if errors:
            for e in errors:
                typer.secho(f"error: {e}", err=True, fg="red")
            raise typer.Exit(EXIT_VALIDATION)

        ws.report.counts = dict(ds.facts["counts"])
        typer.secho(f"skill written to {skill_dir}", fg="green")
    finally:
        ws.report.write(ws.root / "build-report.json")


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
    spec: list[str] = typer.Option(None, "--spec", help="OpenAPI spec URL(s) to consider"),
    api_version: str = typer.Option(None, "--api-version", help="vN | legacy | all"),
    refresh: bool = typer.Option(False, "--refresh", help="Bypass HTTP cache"),
    ignore_robots: bool = typer.Option(False, "--ignore-robots", help="Skip robots.txt checks"),
    browser: str = typer.Option("auto", "--browser", help="SPA rendering: auto|on|off"),
) -> None:
    """Probe a documentation site and print the extraction plan (no build)."""
    from pathlib import Path as _Path

    from rag_skill.detect import detect as run_detect
    from rag_skill.net import FetchSession

    renderer, browser_err = _make_renderer(browser)
    if browser_err is not None:
        typer.secho(f"error: {browser_err}", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)

    with FetchSession(cache_dir=_Path(".ragskill-detect-cache"), refresh=refresh,
                      respect_robots=not ignore_robots) as session:
        plan = run_detect(url, session, api_version, renderer=renderer,
                          extra_specs=list(spec or []))
    typer.echo(f"seed:     {plan.seed}")
    typer.echo(f"platform: {plan.platform or '-'} (score {plan.platform_score})")
    for c in plan.specs:
        marker = "*" if c in plan.chosen_specs else " "
        typer.echo(f"  spec {marker} {c.operations:5} ops  via {c.origin:16} {c.url}")
    typer.echo(f"content:  {plan.content_adapter or '-'} ({plan.content_pages} pages)")
    for note in plan.notes:
        typer.secho(f"note: {note}", fg="yellow")
    if not plan.chosen_specs and plan.content_adapter is None:
        raise typer.Exit(EXIT_STRUCTURAL)


@app.command()
def setup(component: str = typer.Argument(..., help="Component to set up: pdf")) -> None:
    """Pre-download optional components (docling models for PDF)."""
    if component != "pdf":
        typer.secho(f"unknown component {component!r} (available: pdf)", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    from rag_skill.adapters.pdf_engine import docling_available

    if not docling_available():
        typer.secho("docling is not installed. Install with: uv sync --extra pdf",
                    err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    from docling.document_converter import DocumentConverter

    DocumentConverter()  # triggers model download on first use
    typer.secho("docling ready (models cached)", fg="green")


@app.command()
def update(
    skill_dir: Path = typer.Argument(..., help="Installed skill directory to rebuild"),
    force: bool = typer.Option(False, "--force", help="Overwrite/delete hand-edited files"),
    reorganize: bool = typer.Option(False, "--reorganize", help="Recompute module map"),
) -> None:
    """Incrementally rebuild a skill from its lockfile sources."""
    from rag_skill.update import update_skill

    if not (skill_dir / "ragskill.lock.json").exists():
        typer.secho(f"error: {skill_dir} has no ragskill.lock.json", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    result = update_skill(skill_dir, force=force, reorganize=reorganize)
    for kind in ("added", "changed", "removed", "preserved"):
        for rel in result[kind]:
            color = {"added": "green", "changed": "cyan", "removed": "red",
                     "preserved": "yellow"}[kind]
            typer.secho(f"  {kind:9} {rel}", fg=color)
    for w in result.get("warnings", []):
        typer.secho(f"warning: {w}", fg="yellow")
    affected = sum(len(v) for k, v in result.items() if k != "warnings")
    typer.secho(f"update complete: {affected} files affected", fg="green")


@app.command()
def install(
    skill_dir: Path = typer.Argument(..., help="Skill directory to install"),
    target: str = typer.Option(..., "--target", help="repo|repo-claude|copilot|claude|all"),
    symlink: bool = typer.Option(False, "--symlink", help="Symlink instead of copy"),
    force: bool = typer.Option(False, "--force", help="Overwrite non-rag-skill destinations"),
) -> None:
    """Install a generated skill into Copilot/Claude skill directories."""
    from rag_skill.install import install_skill

    try:
        dests = install_skill(skill_dir, target, cwd=Path.cwd(), symlink=symlink, force=force)
    except ValueError as exc:
        typer.secho(f"error: {exc}", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    for dest in dests:
        typer.secho(f"installed → {dest}", fg="green")


@app.command(name="exec")
def exec_cmd(
    sources: list[str] = typer.Argument(..., help="Documentation URL(s), file(s) or folder"),
    name: str = typer.Option(None, "--name", help="Override the auto-derived skill name"),
    spec: list[str] = typer.Option(None, "--spec", help="OpenAPI spec URL(s) for this site"),
    max_pages: int = typer.Option(0, "--max-pages", help="Cap documentation pages fetched"),
    no_llm: bool = typer.Option(False, "--no-llm", help="Skip LLM organization"),
    no_install: bool = typer.Option(False, "--no-install", help="Build only, don't install"),
) -> None:
    """One-shot mode: build with all defaults and install for Copilot/Claude.

    `rag-skill exec <url>` (or simply `rag-skill <url>`) derives the skill name from
    the source, builds into $RAGSKILL_HOME/<name>/ (default ./skills/<name>/) and
    installs into ~/.copilot/skills + ~/.claude/skills.
    """
    import os

    skill_name = name or derive_name(sources[0])
    if not _NAME_RE.match(skill_name) or len(skill_name) > 64:
        typer.secho(f"error: derived name {skill_name!r} is invalid — pass --name", err=True, fg="red")
        raise typer.Exit(EXIT_USAGE)
    cwd = Path.cwd()
    out_root = Path(os.environ.get("RAGSKILL_HOME", str(cwd / "skills"))).expanduser()
    out_root.mkdir(parents=True, exist_ok=True)
    skill_dir = out_root / skill_name
    abs_sources = [s if s.startswith(("http://", "https://")) else str(Path(s).resolve())
                   for s in sources]

    typer.secho(f"→ {skill_name}: building into {skill_dir}", fg="cyan", bold=True)
    build(sources=abs_sources, name=skill_name, out=out_root, adapter=None,
          spec=list(spec or []), max_pages=max_pages,
          api_version=None, no_llm=no_llm, require_llm=False, model=None,
          refresh=False, ignore_robots=False, browser="auto", pdf_engine="auto",
          include=None, fis_base="https://codeconnect.fisglobal.com", yes=True)

    if not no_install:
        from rag_skill.install import install_skill

        for target in ("copilot", "claude"):
            try:
                for dest in install_skill(skill_dir, target, cwd=cwd):
                    typer.secho(f"→ installed {dest}", fg="green")
            except ValueError as exc:
                typer.secho(f"note: {target} skipped — {exc}", fg="yellow")

    typer.secho(f"\n✓ skill pronta: {skill_dir}", fg="green", bold=True)
    typer.echo("  Pergunte sobre essa API no Copilot Chat ou Claude Code — a skill carrega sozinha.")


if __name__ == "__main__":
    cli_main()
