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
| `exec <fonte>...` | Build + instalação em um passo. `--name`, `--no-llm`, `--no-install` |
| `build <fonte>...` | Build completo. Exige `--name`; `--out`, `--adapter`, `--api-version`, `--require-llm`, `--refresh`, `--browser`, `--pdf-engine`, `--include`, `--ignore-robots`, `--yes` |
| `detect <url>` | Sonda o site e imprime o plano de extração (plataforma, specs, nº de páginas) |
| `validate <dir>` | Verifica uma skill emitida contra as regras estruturais |
| `install <dir>` | Copia ou linka a skill. `--target repo\|repo-claude\|copilot\|claude\|all` |
| `update <dir>` | Reconstrói incrementalmente a partir do lockfile. `--force`, `--reorganize` |
| `setup pdf` | Baixa os modelos do docling |

Códigos de saída: `0` sucesso, `1` falha estrutural (nada extraível), `3` falha de validação, `4` erro de uso.

## Fontes suportadas

| Fonte | Detecção |
|---|---|
| OpenAPI / Swagger | Arquivo ou URL direta, ou descoberta a partir do site de docs |
| Mintlify, ReadMe.io, Docusaurus, GitBook | Fingerprint da plataforma → variantes markdown, specs embutidas |
| `llms.txt` | Preferido quando publicado — markdown limpo, sem scraping |
| Sites genéricos | Sitemap + crawl, conteúdo extraído com trafilatura |
| SPAs JavaScript | Renderização com Playwright (`--browser on`) |
| PDF | docling quando instalado, pdfplumber caso contrário |
| Repositórios Git / pastas locais | Globs via `--include` |
| FIS Code Connect | Adapter dedicado às páginas de API group daquele portal |

Quando várias versões da API são encontradas, a mais nova é escolhida; selecione explicitamente com `--api-version v2 | legacy | all`.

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

## Desenvolvimento

```bash
uv run pytest    # a suíte inteira roda offline, contra fixtures locais
```

As notas de design e os planos de implementação estão em [`docs/`](docs/) — [`docs/COMO-FUNCIONA.md`](docs/COMO-FUNCIONA.md) tem os diagramas do pipeline.

## Licença

[MIT](LICENSE) — use, modifique, faça fork e redistribua livremente, inclusive comercialmente.
