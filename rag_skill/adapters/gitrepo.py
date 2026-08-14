from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from rag_skill.adapters.base import ProbeResult, RawDoc, Source, Workspace
from rag_skill.adapters.openapi import OpenAPIAdapter

DEFAULT_GLOBS = ["openapi*.json", "openapi*.yaml", "openapi*.yml", "*/openapi*.yaml",
                 "swagger*.json", "swagger*.yaml", "docs/**/*.md"]

_GITHUB_RE = re.compile(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$")


def _blob_base(location: str, commit: str) -> str | None:
    m = _GITHUB_RE.search(location)
    if not m:
        return None
    return f"https://github.com/{m.group(1)}/{m.group(2)}/blob/{commit}/"


def _md_title(text: str, fallback: str) -> str:
    m = re.search(r"^#\s+(.+)$", text, re.M)
    return m.group(1).strip() if m else fallback


# Git transports that run a command instead of speaking a network protocol.
# `git clone "ext::sh -c id"` executes that shell, so a repository location is
# only ever accepted over a transport that fetches.
_SAFE_SCHEMES = ("https://", "http://", "git://", "ssh://", "git@")


def check_transport(location: str) -> None:
    """Reject a git location whose transport would execute a command."""
    if location.startswith(_SAFE_SCHEMES):
        return
    if "::" in location.split("/", 1)[0]:
        raise ValueError(
            f"refusing the git transport in {location!r}: transports like ext:: and "
            "file:: run a command rather than fetching. Use https://, ssh:// or a path.")


class GitRepoAdapter:
    name = "gitrepo"
    robots_policy = "honor"

    def probe(self, source: Source) -> ProbeResult:
        try:
            check_transport(source.location)
        except ValueError:
            return ProbeResult(adapter=self.name, score=0.0)
        try:
            proc = subprocess.run(["git", "ls-remote", source.location],
                                  capture_output=True, timeout=30)
        except (subprocess.SubprocessError, FileNotFoundError, OSError):
            return ProbeResult(adapter=self.name, score=0.0)
        return ProbeResult(adapter=self.name, score=0.9 if proc.returncode == 0 else 0.0)

    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]:
        check_transport(source.location)
        dest = ws.raw_dir / f"{source.id}-repo"
        if dest.exists():
            shutil.rmtree(dest)
        proc = subprocess.run(["git", "clone", "--depth", "1", source.location, str(dest)],
                              capture_output=True, timeout=300)
        if proc.returncode != 0:
            raise ValueError(f"git clone failed: {proc.stderr.decode(errors='replace')[-300:]}")
        commit = subprocess.run(["git", "-C", str(dest), "rev-parse", "HEAD"],
                                capture_output=True, timeout=30,
                                text=True).stdout.strip()
        source.options["pin_commit"] = commit
        blob = _blob_base(source.location, commit)

        def url_for(f: Path) -> str:
            rel = f.relative_to(dest).as_posix()
            return f"{blob}{rel}" if blob else f"{source.location.rstrip('/')}/{rel}"

        globs = source.options.get("include") or DEFAULT_GLOBS
        files = sorted({f for g in globs for f in dest.glob(g) if f.is_file()})
        openapi = OpenAPIAdapter()
        docs: list[RawDoc] = []
        for f in files:
            if f.suffix in {".json", ".yaml", ".yml"}:
                sub = Source(id=source.id, location=str(f), adapter="openapi")
                try:
                    raw = openapi.ingest(sub, ws)
                except ValueError:
                    ws.report.notes.append(f"skipped non-OpenAPI file in repo: {f.name}")
                    continue
                for d in raw:
                    d.source_url = d.source_url.replace(str(f), url_for(f))
                docs.extend(raw)
            elif f.suffix == ".md":
                text = f.read_text(encoding="utf-8", errors="replace")
                docs.append(RawDoc(raw_type="md-file", source_id=source.id,
                                   source_url=url_for(f), content=text,
                                   metadata={"title": _md_title(text, f.stem)}))
        return docs
