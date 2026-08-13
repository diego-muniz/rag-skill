# rag-skill

[English](README.md) · [Português](README.pt-BR.md)

Turn heterogeneous documentation — doc sites, OpenAPI specs, PDFs, Git repos, local folders — into an **Agent Skill**: a folder that GitHub Copilot and Claude Code load automatically to answer questions and generate code faithful to that documentation.

```bash
uv run rag-skill https://docs.example.com/api
# → skills/more-us-example/  (built, validated, installed for Copilot and Claude)
```

The generated skill is a faithful mirror of the source: every document carries its canonical `sourceUrl` in front matter and in a `## Source` section, so the agent cites real links instead of inventing them.

## Why

Pointing an agent at a documentation URL means it either guesses from training data or burns context re-fetching pages. A skill turns that documentation into a local, indexed, source-attributed corpus the agent loads on demand — organized by module, with a lockfile so it can be rebuilt when the docs change.

## Install

Requires Python 3.11+. With [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/diego-muniz/rag-skill.git
cd rag-skill
uv sync
```

### Without uv

Plain `venv` + `pip` works too — uv is a convenience, not a requirement. On Windows (PowerShell):

```bash
py -m venv .venv
.venv\Scripts\activate
pip install -e .
```

On macOS/Linux, use `python3 -m venv .venv` and `source .venv/bin/activate`.

Either way you then have two equivalent entry points — the `rag-skill` command, and `python -m rag_skill`, which works without activating the venv (`.venv\Scripts\python -m rag_skill <url>`). Drop the `uv run` prefix from every example below.

Note that pip resolves dependencies fresh from PyPI and ignores `uv.lock`, so you may get newer versions than the locked set.

### As a global command

Since `exec` writes to `./skills` in the current directory, you will usually want to call `rag-skill` from inside other projects. Install it as a tool with [pipx](https://pipx.pypa.io):

```bash
pipx install --editable .
```

Or, with uv, `uv tool install --editable .`. From then on it is just `rag-skill <url>` from any folder — no venv, no prefix. `--editable` means a `git pull` is picked up by the installed command without reinstalling.

Optional extras (with uv):

```bash
uv sync --extra pdf                  # docling — better PDF layout extraction
uv run rag-skill setup pdf           # pre-download docling models

uv sync --extra browser              # playwright — JavaScript SPA rendering
uv run playwright install chromium
```

With pip, the equivalents are `pip install -e '.[pdf]'` and `pip install -e '.[browser]'`.

Without the extras, PDFs still work via `pdfplumber` and static sites via plain HTTP.

## Quick start

One-shot mode — derive the name, build, validate and install:

```bash
uv run rag-skill https://docs.synctera.com/reference
```

Output goes to `./skills/<name>/` and is copied into `~/.copilot/skills/` and `~/.claude/skills/`. Override the destination with `RAGSKILL_HOME`, and the derived name with `--name`.

Full control:

```bash
uv run rag-skill build https://docs.example.com/api \
  --name example-docs --out skills/ --require-llm --yes
```

Inspect what would be extracted, without building:

```bash
uv run rag-skill detect https://docs.example.com/api
```

## Commands

| Command | What it does |
|---|---|
| `rag-skill <source>` | Alias for `exec` — derive name, build with defaults, install |
| `exec <source>...` | One-shot build + install. `--name`, `--spec`, `--max-pages`, `--no-llm`, `--no-install` |
| `build <source>...` | Full build. Requires `--name`; `--out`, `--adapter`, `--spec`, `--api-version`, `--max-pages`, `--require-llm`, `--refresh`, `--browser`, `--pdf-engine`, `--include`, `--ignore-robots`, `--yes` |
| `detect <url>` | Probe a site and print the extraction plan — platform, every spec found and how, page count. `--spec`, `--api-version` |
| `validate <skill-dir>` | Check an emitted skill against the structural rules |
| `install <skill-dir>` | Copy or symlink a skill. `--target repo\|repo-claude\|copilot\|claude\|all` |
| `update <skill-dir>` | Incrementally rebuild from the lockfile. `--force`, `--reorganize` |
| `setup pdf` | Pre-download docling models |

Exit codes: `0` success, `1` structural failure (nothing extractable), `3` validation failure, `4` usage error.

## Sources it handles

| Source | Detection |
|---|---|
| OpenAPI / Swagger | Direct file or URL, or found on a docs site — see below |
| Mintlify, ReadMe.io, Docusaurus, GitBook | Platform fingerprint → markdown variants, embedded specs |
| `llms.txt` | Preferred when published — clean markdown, no scraping |
| Generic sites | Sitemap + crawl, content extracted with trafilatura |
| JavaScript SPAs | Playwright rendering (`--browser on`) |
| PDF | docling when installed, pdfplumber otherwise |
| Git repos / local folders | `--include` globs |
| FIS Code Connect | Dedicated adapter for that portal's API group pages |

### Finding the API

Most vendors render their reference from an OpenAPI document but do not serve it at
`/openapi.json`. `rag-skill` looks in the places they actually put it, cheapest first:

1. `--spec <url>`, and any spec linked from the site's `llms.txt`
2. What the page advertises — Redoc/RapiDoc `spec-url`, Scalar `data-url`, Swagger UI `url:`, download links
3. The docs-platform config (Mintlify `docs.json` / `mint.json`), including per-section specs
4. Conventional paths, at the origin *and* under the seed's own path (`/docs/openapi.json`)
5. A spec inlined in the page (`__NEXT_DATA__`, JSON script blocks)
6. A published spec *catalog*, when the vendor lists many APIs at one endpoint
7. A recorded location, for APIs that publish the spec away from the docs site
   (see [`rag_skill/known_specs.py`](rag_skill/known_specs.py) — every entry was fetched
   and parsed before being added)
8. The page's own JS bundles, read for a spec path

When several specs turn up, ones describing *different* APIs are all kept (a vendor with
one spec per product), while several versions or formats of the *same* API collapse to the
newest. Force a choice with `--api-version v2 | legacy | all`.

**No spec at all?** The reference pages still state the operation, so `rag-skill` recovers
the method and path from the page itself and emits those pages as endpoints with
`method`/`path` front matter instead of as undifferentiated prose. This is plain parsing:
no model is involved.

Evidence is weighed rather than pattern-matched, because the same page shapes appear in
tutorials that merely *call* an API:

| Evidence | Example | Counts on its own |
|---|---|---|
| Heading | `## POST /v2/payments` | yes |
| Opening declaration | page begins `**POST /v1/conta-simplificada**` | yes |
| Fenced request line | ```` ```\nGET /me/messages\n``` ```` | yes |
| Verb then URL | `POST` then `` `https://api.vercel.com/v13/deployments` `` | in a reference section |
| Table cell / inline | `` `POST /v3/smtp/email` `` | in a reference section |
| cURL sample | `curl -X GET …` | only when the samples agree |

A page that documents *many* operations — Stark Bank puts 143 on one page — is split into
one document per operation, using the section headings. A tutorial whose steps each show a
request is not split, and a single-endpoint page is left whole.

## Output layout

```
<skill-name>/
├── SKILL.md              # front matter (name, description) — what the agent loads first
├── INDEX.md              # every document, flat, with source links
├── README.md             # human entry point
├── REGENERATE.md         # how this skill was built
├── ragskill.lock.json    # sources + hashes, used by `update`
└── <module>/             # one folder per theme
    ├── README.md         # endpoints by tag + guides
    ├── endpoints/
    └── guides/
```

## How it works

1. **Ingest** — detect the platform, pick the right adapter, fetch with an on-disk HTTP cache (`robots.txt` respected unless `--ignore-robots`).
2. **Normalize** — everything becomes a `DocSet`: endpoints, guides, concepts, plus extracted facts (auth schemes, servers, tags).
3. **Organize** — group documents into modules and write the skill description.
4. **Emit** — render markdown, write the lockfile, validate.

Step 3 uses the [GitHub Copilot CLI](https://github.com/github/copilot-cli) (`copilot` on `PATH`) when available; the model's output is schema-validated and checked against the extracted facts — an auth scheme it mentions must actually exist in the spec, or it retries. When the CLI is missing, a deterministic fallback organizer runs instead and the skill is emitted with a `TODO: refine description` marker.

- `--no-llm` — always use the fallback
- `--require-llm` — fail instead of falling back (use this for skills you ship)
- `--model <id>` — pass a model through to the CLI

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `RAGSKILL_HOME` | `./skills` | Where `exec` writes generated skills |
| `RAGSKILL_LLM_TIMEOUT` | `180` | Seconds per LLM call |

## Keeping a skill current

`ragskill.lock.json` records every source and its content hash. Re-run:

```bash
uv run rag-skill update skills/example-docs
```

Changed documents are rewritten, new ones added, removed ones deleted. Files you edited by hand are preserved and reported unless you pass `--force`.

## Note on generated skills

`skills/` is gitignored on purpose. A generated skill is a copy of someone else's documentation — redistributing it is your call to make against that source's terms and copyright, and portal content behind a login usually cannot be republished at all. Generate locally; publish deliberately.

`robots.txt` is honored by default. `--ignore-robots` exists for sources you own or are licensed to fetch.

One narrow exception is built in: when a spec URL comes from the shipped registry or a
vendor's own spec catalog, that single document is fetched even if the API host's
`robots.txt` disallows crawlers — several vendors (HubSpot among them) serve a blanket
`Disallow: /` from the host that also serves their public OpenAPI descriptors. It applies
to one named document, never to a crawl, and every such fetch is listed under
`robotsExempt` in `build-report.json`.

## Development

```bash
uv run pytest    # the whole suite runs offline, against local fixtures
```

Design notes and the implementation plans live in [`docs/`](docs/) (Portuguese) — [`docs/COMO-FUNCIONA.md`](docs/COMO-FUNCIONA.md) has diagrams of the pipeline.

## License

[MIT](LICENSE) — use, modify, fork and redistribute freely, including commercially.
