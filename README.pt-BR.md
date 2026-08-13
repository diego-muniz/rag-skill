# rag-skill

[English](README.md) · [Português](README.pt-BR.md)

Transforma documentação de qualquer formato — sites de docs, specs OpenAPI, PDFs, repositórios Git, pastas locais — em uma **Agent Skill**: uma pasta que o GitHub Copilot e o Claude Code carregam automaticamente para responder e gerar código fiel àquela documentação.

```bash
uv run rag-skill https://docs.example.com/api
# → skills/more-us-example/  (gerada, validada e instalada no Copilot e no Claude)
```

A skill gerada é um espelho fiel da fonte: cada documento carrega seu `sourceUrl` canônico no front matter e numa seção `## Source`, então o agente cita links reais em vez de inventá-los.

## Por quê

Apontar um agente para uma URL de documentação significa que ele ou chuta pela memória de treino ou queima contexto rebaixando páginas. Uma skill transforma essa documentação num corpus local, indexado e com atribuição de fonte, que o agente carrega sob demanda — organizado por módulo e com um lockfile para reconstruir quando a doc mudar.

## Instalação

Requer Python 3.11+. Com [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/diego-muniz/rag-skill.git
cd rag-skill
uv sync
```

### Sem uv

`venv` + `pip` puro também funciona — o uv é conveniência, não requisito. No Windows (PowerShell):

```bash
py -m venv .venv
.venv\Scripts\activate
pip install -e .
```

No macOS/Linux, use `python3 -m venv .venv` e `source .venv/bin/activate`.

De qualquer forma você fica com dois pontos de entrada equivalentes — o comando `rag-skill` e o `python -m rag_skill`, que funciona sem ativar a venv (`.venv\Scripts\python -m rag_skill <url>`). Basta tirar o prefixo `uv run` de todos os exemplos abaixo.

Vale notar que o pip resolve as dependências direto do PyPI e ignora o `uv.lock`, então você pode receber versões mais novas que as travadas.

### Comando global

Como o `exec` grava em `./skills` do diretório atual, na prática você vai querer chamar o `rag-skill` de dentro de outros projetos. Instale como ferramenta, com [pipx](https://pipx.pypa.io):

```bash
pipx install --editable .
```

Ou, com uv, `uv tool install --editable .`. Depois disso é só `rag-skill <url>` de qualquer pasta — sem venv e sem prefixo. O `--editable` faz um `git pull` já refletir no comando instalado.

Extras opcionais (com uv):

```bash
uv sync --extra pdf                  # docling — extração de layout de PDF melhor
uv run rag-skill setup pdf           # baixa os modelos do docling antecipadamente

uv sync --extra browser              # playwright — renderização de SPA JavaScript
uv run playwright install chromium
```

Com pip, os equivalentes são `pip install -e '.[pdf]'` e `pip install -e '.[browser]'`.

Sem os extras, PDF continua funcionando via `pdfplumber` e sites estáticos via HTTP puro.

## Começando

Modo one-shot — deriva o nome, constrói, valida e instala:

```bash
uv run rag-skill https://docs.synctera.com/reference
```

A saída vai para `./skills/<nome>/` e é copiada para `~/.copilot/skills/` e `~/.claude/skills/`. Mude o destino com `RAGSKILL_HOME` e o nome derivado com `--name`.

Controle total:

```bash
uv run rag-skill build https://docs.example.com/api \
  --name example-docs --out skills/ --require-llm --yes
```

Ver o que seria extraído, sem construir:

```bash
uv run rag-skill detect https://docs.example.com/api
```

## Comandos

| Comando | O que faz |
|---|---|
| `rag-skill <fonte>` | Atalho para `exec` — deriva o nome, constrói com defaults e instala |
| `exec <fonte>...` | Build + instalação em um passo. `--name`, `--spec`, `--max-pages`, `--no-llm`, `--no-install` |
| `build <fonte>...` | Build completo. Exige `--name`; `--out`, `--adapter`, `--spec`, `--api-version`, `--max-pages`, `--require-llm`, `--refresh`, `--browser`, `--pdf-engine`, `--include`, `--ignore-robots`, `--yes` |
| `detect <url>` | Sonda o site e imprime o plano de extração — plataforma, cada spec encontrada e por qual caminho, nº de páginas. `--spec`, `--api-version` |
| `validate <dir>` | Verifica uma skill emitida contra as regras estruturais |
| `install <dir>` | Copia ou linka a skill. `--target repo\|repo-claude\|copilot\|claude\|all` |
| `update <dir>` | Reconstrói incrementalmente a partir do lockfile. `--force`, `--reorganize` |
| `setup pdf` | Baixa os modelos do docling |

Códigos de saída: `0` sucesso, `1` falha estrutural (nada extraível), `3` falha de validação, `4` erro de uso.

## Fontes suportadas

| Fonte | Detecção |
|---|---|
| OpenAPI / Swagger | Arquivo ou URL direta, ou encontrada num site de docs — veja abaixo |
| Mintlify, ReadMe.io, Docusaurus, GitBook | Fingerprint da plataforma → variantes markdown, specs embutidas |
| `llms.txt` | Preferido quando publicado — markdown limpo, sem scraping |
| Sites genéricos | Sitemap + crawl, conteúdo extraído com trafilatura |
| SPAs JavaScript | Renderização com Playwright (`--browser on`) |
| PDF | docling quando instalado, pdfplumber caso contrário |
| Repositórios Git / pastas locais | Globs via `--include` |
| FIS Code Connect | Adapter dedicado às páginas de API group daquele portal |

### Como a API é encontrada

A maioria dos fornecedores renderiza a referência a partir de um documento OpenAPI, mas não
o serve em `/openapi.json`. O `rag-skill` procura onde eles de fato o colocam, do mais
barato ao mais caro:

1. `--spec <url>`, e qualquer spec linkada no `llms.txt` do site
2. O que a página anuncia — `spec-url` do Redoc/RapiDoc, `data-url` do Scalar, `url:` do Swagger UI, links de download
3. A config da plataforma de docs (`docs.json` / `mint.json` do Mintlify), inclusive specs por seção
4. Caminhos convencionais, na origem *e* sob o caminho da própria URL informada (`/docs/openapi.json`)
5. Uma spec embutida na página (`__NEXT_DATA__`, blocos JSON em `<script>`)
6. Um *catálogo* de specs publicado, quando o fornecedor lista várias APIs num endpoint só
7. Uma localização registrada, para APIs que publicam a spec fora do site de docs
   (veja [`rag_skill/known_specs.py`](rag_skill/known_specs.py) — cada entrada foi baixada
   e parseada antes de ser adicionada)
8. Os bundles JS da própria página, lidos em busca de um caminho de spec

Quando aparecem várias specs, as que descrevem APIs *diferentes* são todas mantidas (o caso
do fornecedor com uma spec por produto), enquanto várias versões ou formatos da *mesma* API
colapsam para a mais nova. Force a escolha com `--api-version v2 | legacy | all`.

**Nenhuma spec?** As páginas de referência ainda declaram a operação, então o `rag-skill`
recupera método e caminho da própria página e emite essas páginas como endpoints com front
matter `method`/`path`, em vez de prosa indistinta. Isso é parsing puro: nenhum modelo
envolvido.

A evidência é **pesada**, não apenas casada por padrão, porque as mesmas formas aparecem em
tutoriais que só *chamam* a API:

| Evidência | Exemplo | Vale sozinha |
|---|---|---|
| Título | `## POST /v2/payments` | sim |
| Declaração de abertura | página começa com `**POST /v1/conta-simplificada**` | sim |
| Request line em fence | ```` ```\nGET /me/messages\n``` ```` | sim |
| Verbo e depois URL | `POST` e `` `https://api.vercel.com/v13/deployments` `` | em seção de referência |
| Célula de tabela / inline | `` `POST /v3/smtp/email` `` | em seção de referência |
| Exemplo cURL | `curl -X GET …` | só se os exemplos concordarem |

Uma página que documenta *várias* operações — o Stark Bank coloca 143 numa página só — é
dividida em um documento por operação, usando os títulos de seção. Um tutorial cujos passos
mostram requisições não é dividido, e uma página de endpoint único fica intacta.

## Estrutura gerada

```
<nome-da-skill>/
├── SKILL.md              # front matter (name, description) — o que o agente lê primeiro
├── INDEX.md              # todos os documentos, plano, com links de origem
├── README.md             # porta de entrada humana
├── REGENERATE.md         # como esta skill foi construída
├── ragskill.lock.json    # fontes + hashes, usado pelo `update`
└── <módulo>/             # uma pasta por tema
    ├── README.md         # endpoints por tag + guias
    ├── endpoints/
    └── guides/
```

## Como funciona

1. **Ingest** — detecta a plataforma, escolhe o adapter, baixa com cache HTTP em disco (`robots.txt` respeitado, salvo `--ignore-robots`).
2. **Normalize** — tudo vira um `DocSet`: endpoints, guias, conceitos, mais os fatos extraídos (esquemas de auth, servers, tags).
3. **Organize** — agrupa os documentos em módulos e escreve a description da skill.
4. **Emit** — renderiza o markdown, escreve o lockfile, valida.

O passo 3 usa o [GitHub Copilot CLI](https://github.com/github/copilot-cli) (`copilot` no `PATH`) quando disponível; a saída do modelo é validada por schema e confrontada com os fatos extraídos — um esquema de auth que ele mencione precisa existir de fato na spec, senão ele tenta de novo. Sem o CLI, roda um organizador determinístico de fallback e a skill sai com um marcador `TODO: refine description`.

- `--no-llm` — sempre usa o fallback
- `--require-llm` — falha em vez de cair no fallback (use nas skills que você vai publicar)
- `--model <id>` — repassa um modelo para o CLI

## Configuração

| Variável | Default | Para quê |
|---|---|---|
| `RAGSKILL_HOME` | `./skills` | Onde o `exec` grava as skills geradas |
| `RAGSKILL_LLM_TIMEOUT` | `180` | Segundos por chamada de LLM |

## Mantendo uma skill atualizada

O `ragskill.lock.json` registra cada fonte e o hash do seu conteúdo. Basta rodar:

```bash
uv run rag-skill update skills/example-docs
```

Documentos alterados são reescritos, novos são adicionados, removidos são apagados. Arquivos que você editou à mão são preservados e reportados, a menos que use `--force`.

## Sobre as skills geradas

`skills/` está no `.gitignore` de propósito. Uma skill gerada é uma cópia da documentação de outra pessoa — redistribuí-la é uma decisão sua, contra os termos e o copyright daquela fonte, e conteúdo de portal atrás de login normalmente não pode ser republicado. Gere localmente; publique deliberadamente.

O `robots.txt` é respeitado por padrão. `--ignore-robots` existe para fontes que você possui ou tem licença para baixar.

Há uma exceção estreita embutida: quando a URL da spec vem do registro embarcado ou do
catálogo de specs do próprio fornecedor, aquele documento específico é baixado mesmo se o
`robots.txt` do host de API proibir crawlers — vários fornecedores (a HubSpot entre eles)
servem um `Disallow: /` geral do mesmo host que publica seus descritores OpenAPI públicos.
Vale para um documento nomeado, nunca para um crawl, e cada uso aparece em `robotsExempt`
no `build-report.json`.

## Desenvolvimento

```bash
uv run pytest    # a suíte inteira roda offline, contra fixtures locais
```

As notas de design e os planos de implementação estão em [`docs/`](docs/) — [`docs/COMO-FUNCIONA.md`](docs/COMO-FUNCIONA.md) tem os diagramas do pipeline.

## Licença

[MIT](LICENSE) — use, modifique, faça fork e redistribua livremente, inclusive comercialmente.
