# rag-skill — Spec de Design

**Data:** 2026-07-16 · **Status:** aprovado (design) · **Autor:** Diego + Claude · **Rev.:** 2 (pós-review adversarial)

CLI em Python que transforma documentação heterogênea — sites de docs, specs OpenAPI, PDFs, HTML local, repositórios Git — em **Agent Skills** (pastas `SKILL.md` no padrão [agentskills.io](https://agentskills.io)) consumíveis pelo **GitHub Copilot** (CLI, VS Code/JetBrains agent mode, coding agent, code review — GA desde 18/dez/2025) e pelo **Claude Code**, sem mudança de formato.

Generaliza o que hoje são 4 pipelines artesanais (`synctera-docs`, `more-us-horizon-docs`, `more-us-fcm-docs`, `more-us-pershing-docs`): o layout de saída dessas skills é o **contrato de referência** desta ferramenta.

---

## 1. Objetivos

1. **Uma fonte qualquer → uma skill instalável** com um comando: `rag-skill build <fonte> --name x-docs`.
2. **Dinâmico por construção**: cascata de detecção automática + adapters plugáveis; layouts diferentes de site não exigem código novo nos casos comuns.
3. **Fidelidade à fonte**: todo arquivo gerado carrega `sourceUrl` canônico; schemas/exemplos copiados sem parafrasear; nada de conteúdo inventado.
4. **Reprodutível e incremental**: lockfile por skill; `rag-skill update` reconstrói só o que mudou. Substitui os `REGENERATE.md` manuais.
5. **LLM só onde há julgamento** (agrupamento em módulos, redação da SKILL.md): **2 chamadas fixas + 1 opcional** por build (§6.2), cada uma com até 2 retries — teto de 5 invocações de processo. Fallback determinístico sempre disponível: o build **nunca** falha por causa do LLM.

### Não-objetivos (v1)

- Login interativo genérico / automação de autenticação (fica em adapters nomeados escritos à mão; framework de auth é v2).
- OCR de PDF escaneado (a flag existe, mas depende do extra de OCR do Docling; não testado na v1).
- Web UI, busca semântica/embeddings dentro da skill, publicação em marketplace.
- Tradução de conteúdo: o conteúdo técnico é preservado no idioma original; o texto gerado (SKILL.md, READMEs) é **inglês** — com uma exceção: as keywords/triggers no final da `description` são **bilíngues PT/EN**, replicando o comportamento de acionamento das skills existentes.

---

## 2. Decisões fechadas

| Decisão | Escolha | Racional |
|---|---|---|
| Nome / CLI | `rag-skill` (pacote `rag_skill`) | nome do repo existente |
| Formato de saída | Agent Skills (`SKILL.md`, spec agentskills.io) | um output serve Copilot e Claude Code |
| Pipeline | Extração determinística + LLM só na organização | reprodutibilidade + custo |
| Motor LLM | GitHub Copilot CLI headless (`copilot -p`), atrás de interface `LLMProvider` | time já paga Copilot; interface permite trocar |
| Interface | CLI Python (Typer), instalável via `uv tool install` / `pipx` | roda local e em CI |
| Idioma da skill | Inglês (triggers bilíngues PT/EN na description) | portabilidade + acionamento |
| JS rendering | Playwright na v1, extra opcional `[browser]` | SPAs como FIS Code Connect |
| Motor PDF | Docling, extra opcional `[pdf]`; fallback embutido poppler/pdfplumber | markitdown não reconstrói headings de PDF; Docling pesa GBs (torch/modelos) e não pode ser dependência core |

---

## 3. Arquitetura

Formato pivô único (`DocSet`) entre duas metades independentes:

```
FONTES (heterogêneas)             IR (único)              SAÍDA (estável)
─────────────────────             ──────────              ────────────────
URL de site ─────┐
OpenAPI/Swagger ─┤   Source                                 Agent Skill
PDF ─────────────┼── Adapters ──►  DocSet  ──► Organize ──► (SKILL.md +
HTML/MD local ───┤   (plugáveis)  (.ragskill/)   (LLM)       módulos + INDEX
repo Git ────────┤                                           + lockfile)
FIS CodeConnect ─┘
     Estágio 1: Ingest      Estágio 2: Normalize   3: Organize   4: Emit
```

- Adicionar suporte a um site novo = escrever/ajustar um **adapter**; o emissor de skill nunca muda.
- Cada estágio lê/escreve apenas o diretório de trabalho `.ragskill/` — estágios são re-executáveis isoladamente via `build --from-stage` (§8).
- **Divisão de responsabilidade:** Ingest só coleta e anota metadados (inclusive hierarquia de seção de PDFs); **decisão de pasta/módulo é exclusiva do Organize/Emit**. Nenhum adapter decide layout final.

### 3.1 Módulos do código

```
rag_skill/
├── cli.py              # Typer: detect, build, update, install, init, validate, setup
├── detect.py           # cascata de detecção (§4.1) + rubrica de confiança por adapter
├── adapters/           # um arquivo por adapter; registrados por entry point (nomes kebab-case)
│   ├── base.py         # SourceAdapter (interface), FetchSession (httpx + cache/limites)
│   ├── openapi.py      # "openapi"
│   ├── llmstxt.py      # "llmstxt"
│   ├── platform.py     # "platform" + registry de fingerprints (Mintlify, ReadMe, …)
│   ├── crawl.py        # "crawl" (sitemap/links + trafilatura/markitdown)
│   ├── browser.py      # "browser" (Playwright; repete detecção no DOM + escuta XHR)
│   ├── pdf.py          # "pdf" (Docling se extra [pdf] presente; senão poppler+heurística)
│   ├── localfiles.py   # "localfiles" (pasta de html/md/json — caso Pershing)
│   ├── gitrepo.py      # "gitrepo" (clone raso + glob de specs + resolução $ref)
│   └── fis_codeconnect.py  # "fis-codeconnect" (receita do token anônimo do Horizon)
├── docset.py           # modelo do DocSet + classificador de kind + unicidade de ids + hashing
├── render/openapi_md.py# template endpoint→markdown (idêntico às skills atuais)
├── organize/
│   ├── provider.py     # LLMProvider (interface) + CopilotCLIProvider
│   ├── organizer.py    # 2 chamadas fixas (module-map, skill-meta) + 1 opcional (naming-review)
│   └── fallback.py     # organização determinística (sem LLM)
├── emit/
│   ├── skill.py        # monta SKILL.md, INDEX.md, READMEs, módulos, lockfile
│   └── validate.py     # validador de skill (§7.4)
└── install.py          # cópia/symlink para os alvos (§7.3)
```

**Interface `SourceAdapter`** (contrato central):

```python
class SourceAdapter(Protocol):
    name: str                # registrado em kebab-case: "openapi", "pdf", "fis-codeconnect"…
    robots_policy: str       # "honor" (default) | "exempt-api-recipe" (§4.3)
    def probe(self, source: Source) -> ProbeResult   # confiança 0–1 + metadados (versões de API etc.)
    def ingest(self, source: Source, ws: Workspace) -> list[RawDoc]
```

`RawDoc` = conteúdo + `sourceUrl` + tipo bruto (`openapi-operation`, `openapi-facts`, `html-page`, `pdf-section`, `md-file`) + metadados do adapter (ex.: `section` hierárquica no PDF). A conversão RawDoc→Document (markdown + front matter) é do estágio 2.

---

## 4. Estágio 1 — Ingest

### 4.1 Cascata de detecção (`rag-skill detect <url>`)

**Algoritmo explícito** (não “para no primeiro hit”):

1. **Sondas 1–3 sempre rodam** (são checagens HTTP baratas): OpenAPI, llms.txt, fingerprint de plataforma.
2. Fonte de **referência de API** = spec OpenAPI, se achado (nível 1).
3. Fonte de **conteúdo/guia** = primeiro hit na ordem **2 → 3 → 4**; **no máximo um adapter de conteúdo HTML por host** (nunca llms.txt *e* crawl ingerindo as mesmas páginas).
4. Níveis **5–6 só rodam se 1–4 falharem** todos.
5. “Confiança alta” = `ProbeResult.score ≥ 0.8`; a rubrica de score de cada adapter é documentada em `detect.py` (ex.: OpenAPI parseável com ≥1 operação = 1.0; llms.txt com ≥5 entradas válidas = 0.9; fingerprint Mintlify por header = 0.9, só por assets = 0.6).

| # | Sonda | Como | Adapter |
|---|-------|------|---------|
| 1 | **OpenAPI/Swagger** | (a) paths comuns na raiz: `/openapi.json\|yaml`, `/openapi-v*.json`, `/swagger.json`, `/api-docs`, `/v2/api-docs`; (b) links `*.json/yaml` e marcadores swagger-ui/redoc (`SwaggerUIBundle`, `spec-url=`) no HTML; (c) XHRs capturadas pelo BrowserAdapter | `openapi` |
| 2 | **llms.txt** | `GET /llms.txt`, `/llms-full.txt` na raiz do host (só raiz — `/v2/llms.txt` não existe em Mintlify) | `llmstxt` |
| 3 | **Plataforma conhecida** | registry de fingerprints → receita por plataforma. v1: **Mintlify** (header `x-mintlify-client-version`, assets `/mintlify-assets/`; receita: sufixo `.md` por página, com validação §4.2), **ReadMe.io**, **GitBook**, **Docusaurus** (meta `generator`; receitas: sitemap + extração de `article`/`main`) | `platform` |
| 4 | **Sitemap + HTML server-rendered** | `sitemap.xml`/`robots.txt`; teste de conteúdo real via curl (texto principal presente sem JS) | `crawl` |
| 5 | **SPA (shell vazio)** | heurística: HTML < 5 KB de texto útil após readability → renderiza com Playwright, repete sondas 1–4 no DOM renderizado, escuta respostas XHR `application/json` procurando specs/catálogos | `browser` |
| 6 | **Último recurso** | crawl de links same-origin com escopo por prefixo de path; conversão conforme regras do CrawlAdapter (§4.2) | `crawl` |

Fontes não-URL são roteadas por tipo: arquivo/URL `.pdf` → `pdf`; diretório local → `localfiles`; URL `github.com/...`/`git+https://` → `gitrepo`; `--adapter <nome>` força qualquer um.

`detect` imprime o plano (adapters escolhidos com scores, contagens estimadas, versões de API encontradas **com a versão default marcada**) e **não gera nada**. `build` roda o mesmo plano; `--yes` pula a confirmação.

### 4.2 Regras por adapter

**openapi** — baixa o(s) spec(s); resolve `$ref` (inclusive multi-arquivo, via bundler tipo `prance`/`jsonref`); 1 `RawDoc` por operação + 1 `openapi-facts` por spec (servers, securitySchemes, tags, versão). **Seleção de versão** (algoritmo do default “mais recente não-legada”): (1) se o path da URL semente contém `/v{N}/`, prefere essa versão; (2) senão, ordena pelo token de versão no path/nome do spec (`openapi-v2` > `openapi-v1` > sem versão), desempate por semver de `info.version`; (3) uma versão só é tratada como legada com sinal explícito (`info.title/description` contendo “deprecated”/“legacy”, extensão `x-*` de deprecação, ou 100% das operações `deprecated: true`). O caso Synctera é o teste canônico: `/openapi.json` é v0 legado; semente `/v2/reference/...` deve escolher `openapi-v2.json`. Versão escolhida + alternativas sempre logadas no plano do `detect`. `--api-version v2|v1|v0|all` sobrepõe; `all` gera sufixo `--v{n}` no nome do arquivo (padrão Pershing/Horizon).

**llmstxt** — parseia o índice (título + descrição + URL por linha); baixa cada página; se a página tiver variante `.md` validada (ver `platform`), usa; senão delega ao pipeline HTML. **Dedup contra o OpenAPI (regra exata):** uma entrada é duplicata sse sua URL casa com o padrão de página-de-endpoint da plataforma (ex.: Mintlify `/reference/<slug>`) **e** `<slug>` bate com o kebab-case de um `operationId` ou `summary` de operação já ingerida do spec. Entradas sem match são sempre mantidas como guias; descartes listados em `build-report.json`.

**crawl** — escopo: same-origin + prefixo de path da URL semente (ex.: semente `/v2/reference/` não sai de `/v2/`); profundidade máx. configurável (default 4); dedup por URL canônica; conversão HTML→MD: `trafilatura` (extração de conteúdo principal) com `markitdown` como fallback quando a extração vier vazia/curta.

**browser** — Playwright Chromium headless; espera `networkidle`; coleta XHRs JSON (candidatos a spec/catálogo). Expansão de navegação lateral **atrelada ao registry de fingerprints** (lista estática de seletores de nav por plataforma conhecida); sem fingerprint, não há expansão de sidebar na v1. Extra opcional (`rag-skill[browser]`); sem ele, nível 5 falha com mensagem clara de instalação.

**pdf** — com extra `[pdf]`: **Docling** (layout, reading order, tabelas via TableFormer, headings) → markdown estruturado, split em `RawDoc`s por heading nível 1–2. Sem o extra (ou `--pdf-engine poppler`): fallback embutido `pdftotext -layout` + detecção de headings **por fonte** (tamanho/peso via `pdfplumber`), com merge de headings quebrados em 2 linhas, filtro de rodapés/notas por tamanho de fonte, e parse do Sumário impresso quando existir (validado no manual do Pix: H1=16pt bold, H2=12.8pt bold, H3=11.2pt itálico; 0 bookmarks). Numeração que reinicia por seção/anexo: o adapter grava a hierarquia num campo `section` do metadado (ex.: `anexo-iv`) — **não decide pasta**; o fallback de module-map (§6.3) usa esse campo, reproduzindo o layout `anexo-iv/4-regras-de-negocio.md`. Registra `version`/`ModDate` do PDF no lockfile (BCB substitui o arquivo in-place). Imagens/diagramas: v1 só anota `> [figure omitted — see source PDF p.N]`. Primeira execução do Docling baixa ~0.5 GB de modelos: `rag-skill setup pdf` pré-baixa (respeita `HF_HOME` para cache offline/CI).

**localfiles** — varre a pasta: `.json`/`.yaml` que parseiem como OpenAPI → adapter `openapi`; `.html` → pipeline HTML; `.md` → passthrough. Cobre o fluxo Pershing (specs + HTML salvos à mão).

**gitrepo** — clone raso (`--depth 1`); `--include <glob>` seleciona arquivos (default: busca `openapi*.{json,yaml,yml}`, `swagger*`, `*.md` em `docs/`); specs vão ao adapter `openapi` com `$ref` resolvido relativo ao repo; `sourceUrl` = URL blob no host (ex.: `https://github.com/bacen/pix-api/blob/master/api/…`). Cobre o caso do manual Pix, cujo endpoint-level spec vive em `github.com/bacen/pix-api` (o PDF delega explicitamente).

**fis-codeconnect** (adapter nomeado; módulo `adapters/fis_codeconnect.py`) — porta a receita já validada no `more-us-horizon-docs/REGENERATE.md`: gera token anônimo local (base64 de JSON com `apiString: "CC-MARKETPLACE-UI"`, não assinado), envia `x-anonymous-authorization: Bearer <token>`, baixa catálogo de GUIDs + swaggers + details por grupo. Nenhum login real. **Fast-fail:** valida o shape do catálogo por schema; em 401 ou shape divergente, erro distinguível (“FIS Code Connect recipe outdated — the anonymous-token mechanism may have changed”) em vez de falha HTTP genérica; versão da receita gravada no lockfile para o `update` distinguir “fonte mudou” de “receita quebrou”. Serve de exemplo canônico de “adapter de portal proprietário”.

**Validação de receita de plataforma (anti soft-200):** toda receita de variante machine-readable (ex.: sufixo `.md` do Mintlify) valida **por página**: aceita sse o Content-Type indica markdown (ou o corpo parseia como markdown e não começa com `<!doctype`/`<html`) **e** o texto tem ≥ 70% do tamanho da extração trafilatura do HTML correspondente; senão, fallback por página ao pipeline HTML, com o miss contado no `build-report.json`. Receitas são versionadas no registry; o checklist de release (§10.3) inclui um canário live por receita (fixtures congeladas não detectam mudança da plataforma).

### 4.3 Rede: etiqueta e resiliência

- User-Agent `rag-skill/<versão> (+repo-url)`.
- **Escopo do robots.txt:** honrado por default pelos adapters que **crawleiam páginas** (`crawl`, `browser`, `platform`, `llmstxt`); adapters nomeados de API (ex.: `fis-codeconnect`) declaram `robots_policy: "exempt-api-recipe"` — emulam chamadas documentadas do próprio SPA do vendor, onde semântica de robots não se aplica — e **toda exenção é registrada** em `build-report.json` e impressa no build. `--ignore-robots` existe para docs internas (logado com aviso).
- Concorrência default 4; atraso 200 ms entre requests por host; backoff exponencial em 429/403/5xx (3 tentativas); timeout 30 s.
- Cache HTTP em `.ragskill/cache/` chaveado por URL, revalidado por ETag/Last-Modified; `--refresh` ignora o cache.
- Falha em documento individual **não aborta o build**: entra em `build-report.json` (url, erro, estágio); ver códigos de saída em §8.1.

---

## 5. Estágio 2 — Normalize: o DocSet

Diretório de trabalho `.ragskill/` (irmão do output, gitignorável):

```
.ragskill/
├── docset.json          # manifesto (schema §5.1)
├── documents/<id>.md    # 1 arquivo por unidade de conteúdo, front matter §5.2
├── cache/               # HTTP cache
├── raw/                 # specs/pdfs baixados como vieram
├── llm/<etapa>/         # prompts + respostas de cada chamada LLM (post-mortem)
└── build-report.json    # falhas, avisos, exenções, contagens
```

### 5.1 `docset.json` (manifesto)

```jsonc
{
  "ragskillVersion": "1.0.0",
  "name": "pix-docs",
  "createdAt": "2026-07-16T12:00:00Z",
  "sources": [
    { "id": "s1", "kind": "pdf", "location": "https://www.bcb.gov.br/…pdf",
      "adapter": "pdf", "version": "2.9.0", "etag": null, "fetchedAt": "…" },
    { "id": "s2", "kind": "git", "location": "https://github.com/bacen/pix-api",
      "adapter": "gitrepo", "commit": "abc123", "fetchedAt": "…" }
  ],
  "facts": {                       // extraídos deterministicamente; alimentam o Organize
    "authSchemes": [ { "type": "oauth2", "sourceId": "s2", "raw": { } } ],
    "servers": [ { "url": "https://pix.example/v2", "description": "prod", "sourceId": "s2" } ],
    "apiVersions": ["v2"],
    "counts": { "endpoint": 34, "guide": 12, "concept": 9 }
  },
  "documents": [
    { "id": "PUT-cob-txid", "kind": "endpoint", "title": "Criar cobrança",
      "sourceId": "s2", "sourceUrl": "https://github.com/bacen/pix-api/blob/…",
      "contentHash": "sha256:…", "method": "PUT", "path": "/cob/{txid}",
      "operationId": "putCob", "tag": "Cob" }
  ]
}
```

**Merge multi-fonte:** `facts` são **uniões** com atribuição por `sourceId` (dois specs com servers/auth diferentes coexistem, cada um rastreável); conflitos não são erro — a SKILL.md apresenta ambos por fonte.

### 5.2 Front matter de `Document` (contrato)

Todo documento **emitido** carrega: `module`, `title` (guias) ou `summary` (endpoints), `sourceUrl` — e endpoints adicionam `method`, `path`, `operationId`, `tag`, `deprecated`, mais URLs por ambiente (`sandboxUrl`/`prodUrl`) quando o spec tiver múltiplos servers. Este é o conjunto **compatível com as 4 skills existentes** (verificado nos arquivos artesanais). Os campos novos do rag-skill (`id`, `kind`, `contentHash`, `sourceId`) são **aditivos** — presentes no `docset.json`, e no front matter emitido apenas `kind` e `contentHash` (necessários ao `update`).

**Classificador de `kind` (determinístico, estágio 2 — o LLM nunca atribui nem altera):**

| Tipo bruto (RawDoc) | kind |
|---|---|
| `openapi-operation` | `endpoint` |
| `pdf-section` | `concept` |
| `html-page` / `md-file` | `guide` (default) |
| overrides | seção do llms.txt/plataforma chamada “Concepts”/“Core resources”, ou URL com `/concepts/`\|`/overview/` → `concept` |

**Unicidade de `id`/arquivo (invariante do estágio 2, resolvida ANTES do Organize):** em colisão de slug, desambiguação em ordem fixa — (1) sufixo do `tag`, (2) sufixo do `sourceId`, (3) contador `-2`/`-3`. Mesma operação em múltiplas versões de API mantém um id com o sufixo `--v{n}` no arquivo. `docset.json` com ids duplicados é **erro estrutural** (nunca sobrescrita silenciosa). A chamada naming-review do LLM é **cosmética** (títulos/slugs feios), nunca responsável por unicidade.

**Seção `## Source`:** o estágio 2 injeta em **todo** documento não-endpoint (guias, concepts, `.md` passthrough) uma seção `## Source` com o `sourceUrl` canônico — endpoints já a recebem do template §5.3. Garante a regra do validador §7.4 para 100% dos arquivos.

### 5.3 Render de endpoint (determinístico)

`render/openapi_md.py` produz o corpo idêntico ao padrão atual, seção por seção:

`# METHOD path` → citação do summary → linha Module/Tag/operationId → `## Description` → `## Source` → `## Endpoint` (todos os servers, comentados por ambiente) → `## Authentication` (derivada do securityScheme) → `## Headers` / `## Path Parameters` / `## Query Parameters` (tabelas: Name, Required, Type, Constraints, Description, Example) → `## Request Body` (exemplo JSON gerado do schema + tabela “Field reference” com `maxLength`/`pattern`/`enum`/`format`/`required`) → `## Responses` (por status, com schema) → `## cURL Example` (request completo montável).

Nomes de arquivo: `METHOD-<path-slug>.md`; sufixo `--v{n}` quando multi-versão (padrão Pershing). Slug: path com `/`→`-`, `{param}`→`param`, lowercase.

### 5.4 Incrementalidade e propriedade de arquivos

`contentHash` por documento + ETag/commit/versão por fonte. `rag-skill update <skill-dir>`:

- Workspace: `.ragskill/` criado como irmão do `<skill-dir>` (override `--workdir`), reconstruído a partir dos pins do lockfile.
- Só documentos com hash alterado passam por normalize/emit; module-map do LLM **reaproveitado** do lockfile (novos documentos atribuídos pela heurística de fallback aos módulos existentes; LLM só re-roda com `--reorganize`).
- **Propriedade:** o emit é dono exatamente do conjunto de arquivos registrado nos hashes do lockfile. Arquivo no lockfile que deixou de ser emitido → **deletado**. Arquivo em disco com hash diferente do lockfile (editado à mão) ou ausente do lockfile (adicionado à mão) → **preservado com warning**; sobrescrever/deletar exige `--force`.
- Diff impresso no final (added/changed/removed/preserved).

---

## 6. Estágio 3 — Organize (LLM)

### 6.1 Provider

Interface mínima: `complete(prompt: str, expect_json_at: Path, schema: dict) -> dict`.

**CopilotCLIProvider (v1):** o Copilot CLI **não tem flag de saída JSON estruturada** — o contrato é “escreva o JSON neste arquivo”:

```bash
copilot -p "$PROMPT" -s --no-ask-user \
  --add-dir "$CALL_DIR" --allow-tool 'write' \
  [--model "$MODEL"]
```

Salvaguardas operacionais (todas obrigatórias):

- **CWD do subprocesso = workdir temporário descartável por chamada** (`$CALL_DIR`), contendo apenas os inputs da etapa (inventory/facts/amostras/template) — nunca o repo nem o diretório de saída. O Copilot enxerga o CWD além do `--add-dir`; isolar o CWD é a contenção.
- Pós-chamada: lê **somente** `$CALL_DIR/out/<etapa>.json`; qualquer outra escrita no workdir é descartada e conta como falha da tentativa.
- **Timeout duro por chamada: 180 s** (config/env `RAGSKILL_LLM_TIMEOUT`); processo morto ao estourar; stdin desanexado (fallback interativo nunca trava o build em não-TTY/CI). Exit ≠ 0 = tentativa falha.
- Pré-checagem no início do build: `copilot --version` comparado a uma faixa testada conhecida (warn fora dela) + verificação de auth. Ausente/inválido → modo fallback (§6.3) com warning; `--require-llm` transforma isso em erro (exit 4) para CI que exige qualidade LLM. CI deve escolher explicitamente entre `--no-llm` e `--require-llm`.
- Falha de validação (arquivo ausente, JSON inválido, schema/semântica violada): até **2 retries** com o erro anexado ao prompt; depois, fallback determinístico.
- Inputs (títulos de páginas etc.) são conteúdo não confiável; a validação por schema é a fronteira de confiança — nada do output do LLM vira comando/caminho sem validação.

### 6.2 As chamadas (2 fixas + 1 opcional)

| # | Etapa | Input (arquivos no workdir) | Output validado | Validação (essência) |
|---|-------|------------------------------|-----------------|----------------------|
| 1 | **module-map** (fixa) | `inventory.json`: lista de `{id, title, kind, tag, method, path, url}` (títulos truncados; sem corpo) | `modules.json` | `modules[] {slug, title, description}` + `assignments {docId→slug}`; **igualdade estrita de conjuntos**: chaves de `assignments` == ids do inventário, valores ⊆ slugs de `modules[]`; slugs únicos kebab-case; 3–20 módulos |
| 2 | **skill-meta** (fixa) | `facts.json` (§5.1) + 5–10 documentos de amostra + template comentado | `skill-meta.json` | `description` (≤1024 chars, contém “Use when”, triggers PT/EN no final), `overviewMd`, `authMd`, `rules[]`, `antiPatterns[]`. **Sem campo `name`** — o `--name` da CLI é a única autoridade, injetado no emit. Checagem semântica: todo tipo de auth citado em `authMd` deve existir em `facts.authSchemes`, senão retry com a discrepância anexada |
| 3 | **naming-review** (opcional) | documentos com título/slug marcados como feios/vazios pela heurística | `renames.json` | `{docId → novo título/slug}`; cosmético — unicidade já foi garantida no estágio 2 (§5.2) |

Custo: 2 chamadas fixas + no máx. 1 opcional; com retries, teto de 5 invocações por build — independe do nº de páginas. Inputs são inventários/amostras, nunca o corpus inteiro. Prompts e respostas persistidos em `.ragskill/llm/<etapa>/`.

### 6.3 Fallback determinístico (`organize/fallback.py`)

Sempre disponível (`--no-llm` usa direto): módulos = tags do OpenAPI (ou `x-tagGroups` se existir) / seções de 1º nível do llms.txt / prefixo de path do sitemap / campo `section` dos `pdf-section` (reproduz layout por anexo do PDF). **Colisão de slug de módulo entre fontes** (ex.: dois “introduction”): namespacing pelo `sourceId` ou kind (`manual-introduction`). SKILL.md de template com placeholders preenchidos pelos `facts` (auth, servers, contagens) e descrição funcional porém genérica, marcada com `<!-- TODO: refine description -->`. O provider usado (`copilot-cli` | `fallback` + razão) é gravado no lockfile e no build-report.

### 6.4 Corpo da SKILL.md (montagem determinística com blocos do LLM)

Estrutura fixa (espelha as skills atuais): título + parágrafo de missão (`overviewMd`) → **Regra nº 1: sempre retornar o `sourceUrl`** (hardcoded, inegociável) → seção de autenticação (`authMd`) → tabela de ambientes/servers (por fonte, quando multi-fonte) → tabela de módulos com links → “Como navegar” (INDEX, grep por operationId — hardcoded) → “Code generation (faithful-first)” (regras fixas + `rules[]`) → “Anti-patterns” (`antiPatterns[]`) → “Regeneration” (aponta o lockfile/comando).

---

## 7. Estágio 4 — Emit

### 7.1 Layout da skill gerada

```
<name>/
├── SKILL.md              # §6.4; front matter: name (= --name) + description (limites agentskills.io)
├── INDEX.md              # tabelas mestras (ver abaixo)
├── README.md             # TOC por módulo (para humanos)
├── REGENERATE.md         # curto: “rebuilt by rag-skill; run: rag-skill update <dir>” + fontes
├── ragskill.lock.json    # §7.2
└── <module>/
    ├── README.md         # endpoints por tag + guias, com Source links
    ├── METHOD-slug[--vN].md
    └── guides/<slug>.md
```

**INDEX.md por composição de kinds:** skills só-API → tabela `Module|Tag|Method|Path|operationId|Summary|File|Source`; skills só-conteúdo (PDF regulatório puro) → `Section|Title|File|Source`; **skills mistas → as duas tabelas** (Endpoints + Sections/Guides), no mesmo INDEX. Layout de pastas é o mesmo nos três casos.

### 7.2 `ragskill.lock.json`

Snapshot completo para rebuild: versão da ferramenta, fontes com pins (ETag/commit/versão de PDF/api-version escolhida/versão de receita de adapter nomeado), adapters usados e opções, module-map final (estabilidade entre updates), provider LLM usado (`copilot-cli`+modelo | `fallback`+razão), hashes de todos os arquivos emitidos (base da propriedade §5.4). `rag-skill update <dir>` opera só a partir dele.

### 7.3 `rag-skill install <dir> --target …`

| Target | Destino | Consumidor |
|---|---|---|
| `repo` | `.github/skills/<name>/` | Copilot (todas as superfícies) |
| `repo-claude` | `.claude/skills/<name>/` | Copilot **e** Claude Code |
| `copilot` | `~/.copilot/skills/<name>/` | Copilot pessoal |
| `claude` | `~/.claude/skills/<name>/` | Claude Code pessoal (VS Code também lê) |
| `all` | todos os acima | — |

Default: cópia (`--symlink` opcional). Se o destino existir com conteúdo não gerado pela ferramenta (sem `ragskill.lock.json`), aborta e pede `--force`.

### 7.4 Validador (`rag-skill validate <dir>`, roda automático pós-emit)

- Front matter: `name` = nome da pasta, `[a-z0-9-]`, ≤64; `description` 1–1024 chars, não vazia de conteúdo (contém “Use when”).
- 100% dos arquivos de conteúdo com `sourceUrl` no front matter **e** seção `## Source` (garantida pelo estágio 2, §5.2).
- Todos os links relativos internos resolvem; INDEX cobre todos os arquivos (sem órfãos nas duas direções).
- Warning se a SKILL.md ainda contém o marcador `<!-- TODO: refine description -->` do fallback.
- Sanidade: nenhum arquivo > 512 KB; aviso se skill > 30 MB ou > 2.000 arquivos.
- Exit code ≠ 0 em violação de front matter ou links quebrados (ver §8.1).

---

## 8. CLI e configuração

```bash
rag-skill detect <fonte>                      # plano de extração, sem gerar
rag-skill build <fonte...> --name <slug>      # pipeline completo
    [--out DIR] [--adapter NAME] [--api-version vN|all] [--include GLOB]
    [--no-llm | --require-llm] [--model M] [--pdf-engine docling|poppler]
    [--from-stage ingest|normalize|organize|emit]
    [--refresh] [--ignore-robots] [--workdir DIR] [--yes] [-v|-q]
rag-skill update <skill-dir> [--reorganize] [--force] [--workdir DIR]
rag-skill install <skill-dir> --target repo|repo-claude|copilot|claude|all [--symlink] [--force]
rag-skill validate <skill-dir>
rag-skill setup pdf                           # pré-baixa modelos do Docling (extra [pdf])
rag-skill init                                # gera rag-skill.yaml interativo
```

Default de `--out`: `./<name>` no CWD.

### 8.1 Comportamento de CLI (NFRs)

| Exit code | Significado |
|---|---|
| 0 | sucesso (warnings permitidos) |
| 1 | falha estrutural (spec principal ilegível, SKILL.md não gerável, ids duplicados) |
| 2 | falha parcial: > 10% dos documentos falharam |
| 3 | falha de validação (§7.4) |
| 4 | erro de uso/config (inclui `--require-llm` sem provider disponível) |

Logs humanos em stderr (`-v` debug, `-q` só erros); `build-report.json` sempre escrito; artefatos LLM em `.ragskill/llm/<etapa>/` para post-mortem de um `modules.json` ruim.

### 8.2 `rag-skill.yaml`

Para builds multi-fonte versionados no repo (`build` sem args o usa):

```yaml
name: pix-docs
output: ./skills/pix-docs
llm: { provider: copilot-cli, model: default }
sources:
  - location: https://www.bcb.gov.br/content/…/II_ManualdePadroesparaIniciacaodoPix.pdf
    adapter: pdf
  - location: https://github.com/bacen/pix-api
    adapter: gitrepo
    include: ["api/**/*.yaml"]
install: [repo-claude]
```

### 8.3 Stack e dependências

Python 3.11+; **core:** `typer`, `httpx`, `pydantic`, `markitdown` (**sem extras** — é só o fallback HTML→MD; PDF nunca roteia por ele), `trafilatura`, `pdfplumber` + poppler (fallback PDF embutido), `jsonref`/`prance`. **Extras:** `[pdf]` = Docling (torch/transformers/modelos — pesado demais para core); `[browser]` = Playwright. Empacotamento `pyproject.toml` com `uv.lock` commitado; CI roda resolução limpa + smoke de import em Python 3.11/3.12/3.13 para core e cada combinação de extras. Distribuição `uv tool install rag-skill` / `pipx`.

---

## 9. Segurança e conformidade

- Nunca automatiza login com credenciais reais; adapters nomeados só usam mecanismos anônimos documentados (caso FIS) ou tokens fornecidos via env var pelo usuário (`RAGSKILL_TOKEN_<ADAPTER>`), jamais gravados em lockfile/logs.
- `robots.txt` honrado por default nos adapters de crawling (escopo e exenções: §4.3). Receitas de adapters nomeados emulam o SPA do próprio vendor e são sensíveis a ToS — o build imprime aviso identificando o mecanismo usado; a decisão de uso é do usuário.
- `Content-Signal`-aware (registra no report quando o site declara política de uso por IA).
- Conteúdo extraído é espelho fiel para uso interno da equipe — a skill gerada inclui o aviso de fonte e links canônicos; a decisão de redistribuir é do usuário.
- Prompts ao LLM recebem inventários e amostras, nunca segredos; `--secret-env-vars` do Copilot CLI usado quando disponível; CWD isolado por chamada (§6.1).

---

## 10. Testes

1. **Golden tests offline (CI):** fixtures gravadas — `openapi-v2.json` reduzido da Synctera, 6 páginas `.md` Mintlify, subconjunto de páginas do PDF do Pix, snapshot HTML+JSON do FIS, pasta Pershing — cada adapter tem saída esperada versionada; diff estrutural falha o teste. Sem rede em CI; LLM mockado (fixtures de `modules.json`/`skill-meta.json`). Job do golden-test de PDF instala `[pdf]` com modelos em cache (`HF_HOME`).
2. **Regressão de paridade (offline):** regenerar `synctera-docs` a partir de um **snapshot do `/openapi.json` v0 commitado como fixture** com `--no-llm` + module-map fixo, e comparar com a skill artesanal: paridade medida **só no conjunto de campos compartilhado** (`method`, `path`, `operationId`, `tag`, `deprecated`, `sourceUrl`, `sandboxUrl`, `prodUrl`) — campos novos (`kind`, `contentHash`) são aditivos e ignorados; equivalência de corpo = mesma lista ordenada de headings `##` + tabelas comparadas célula a célula ignorando whitespace. Meta: ≥95% dos endpoints equivalentes, com whitelist auditada das divergências intencionais (curadoria manual da skill original).
3. **E2E manual (checklist de release):** os 3 exemplos do usuário de ponta a ponta — `docs.synctera.com/v2` (OpenAPI+llms.txt), FIS Code Connect (adapter nomeado; critério condicional à receita continuar viva), manual Pix (PDF+gitrepo) — instaláveis e carregáveis no Copilot CLI (`/skills list`) e Claude Code. Inclui os **canários de receita** de plataforma (§4.2).
4. **Unidade:** slugs + desambiguação de colisão, merge de headings de PDF, classificador de `kind`, resolução `$ref`, validador, parser de llms.txt + regra de dedup, retry/timeout/fallback do provider, seleção de versão de API.

## 11. Critérios de aceite (v1)

- [ ] `rag-skill build https://docs.synctera.com/v2/reference/introduction --name synctera-v2-docs` produz skill válida cobrindo **todas as operações do spec v2 pinado no momento do build** (346 no snapshot de 2026-07) + guias, sem intervenção manual — e escolhe o v2 automaticamente (não o `/openapi.json` v0).
- [ ] `rag-skill build <pdf-bcb> <repo-pix-api> --name pix-docs` produz skill única combinando manual (concepts) + spec (endpoints), com INDEX misto (§7.1).
- [ ] `rag-skill build --adapter fis-codeconnect <url-horizon> --name horizon-docs` reproduz cobertura equivalente à skill artesanal *(condicional: receita anônima ainda aceita no release)*.
- [ ] `update` com fontes inalteradas = zero mudanças (idempotente); com spec alterado = só arquivos afetados mudam; arquivos editados à mão preservados com warning.
- [ ] Skill gerada carrega no Copilot (VS Code + CLI) e no Claude Code; `validate` passa.
- [ ] Build completo da Synctera v2 ≤ 10 min em rede doméstica; ≤ 5 invocações LLM.
- [ ] Teste de paridade §10.2 ≥ 95% no conjunto de campos compartilhado.

## 12. Roadmap pós-v1

v1.x: fingerprints extras (Redocly, Stoplight, SwaggerHub), OCR (extra do Docling), export de imagens de PDF. v2: framework de auth plugável (cookies/login scriptável), watch mode/agendamento de update em CI, diff semântico entre versões de doc (“o que mudou no spec”), geração adicional de `copilot-instructions.md` como adaptador para superfícies sem skills.

---

## Apêndice A — Fatos de pesquisa que ancoram este design (2026-07)

- **Copilot Agent Skills GA** (changelog 18/dez/2025); superfícies: CLI, VS Code/JetBrains agent mode, cloud/coding agent, code review. Pastas de projeto: `.github/skills`, `.claude/skills`, `.agents/skills`; pessoais: `~/.copilot/skills`, `~/.agents/skills` (VS Code lê também `~/.claude/skills`). Limites (spec agentskills.io): `name` ≤64 (a-z0-9-), `description` ≤1024.
- **Copilot CLI headless:** `copilot -p "…" -s --no-ask-user`, permissões `--allow-tool 'write'`, `--add-dir`, `--model`; **sem flag de saída JSON** → contrato via arquivo (§6.1). CLI evolui rápido — daí a checagem de faixa de versão.
- **Synctera/Mintlify:** `/openapi.json`=v0 legado (261 ops), `/openapi-v1.json` (185), `/openapi-v2.json` (346); `llms.txt` 643 linhas; sufixo `.md` por página (com riscos de soft-200/perda de conteúdo MDX → validação §4.2); sitemap 1.120 URLs; server-rendered; MCP de docs não autenticado em `/.well-known/mcp/`.
- **PDF BCB Pix v2.9.0:** 125 pág., texto extraível, 0 bookmarks, headings por fonte (16/12.8/11.2pt), Sumário impresso pp.2–5, 97 tabelas, spec de API delegado a `github.com/bacen/pix-api`, substituído in-place na mesma URL.
- **markitdown 0.1.6:** HTML ok (markdownify; colspan degrada), PDF sem reconstrução de headings/OCR; **Docling:** layout+TableFormer+OCR opcional, export markdown, mas torre de dependências torch/transformers + ~0.5 GB de modelos → extra `[pdf]`; **trafilatura:** melhor extrator de conteúdo em benchmark independente; **Playwright:** padrão de facto para render JS em Python.
- **FIS Code Connect:** receita validada no `more-us-horizon-docs/REGENERATE.md` — token anônimo base64 não assinado com `apiString: CC-MARKETPLACE-UI` no header `x-anonymous-authorization`; catálogo por GUIDs; swagger + details por grupo. Mecanismo interno não versionado — pode quebrar a qualquer momento (mitigação: fast-fail + versão de receita no lockfile).
