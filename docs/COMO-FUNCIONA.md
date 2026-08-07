# rag-skill — Como Funciona

> Material de apresentação. Os diagramas são [Mermaid](https://mermaid.js.org) —
> renderizam direto no VS Code (extensão *Markdown Preview Mermaid*), no GitHub,
> e podem ser colados em ferramentas de slides (Slidev, Marp, HackMD, Notion…).

---

## Em uma frase

**rag-skill** pega documentação de **qualquer formato** (site, spec OpenAPI, PDF, repositório Git, pasta local, SPA, portal FIS) e a transforma numa **Agent Skill** — uma pasta `SKILL.md` que o **GitHub Copilot** e o **Claude Code** carregam automaticamente para responder e gerar código fiel àquela documentação.

---

## 1. O mapa mental (visão geral)

> Renderizado como flowchart estilizado (não `mindmap` nativo) para garantir
> contraste: cada ramo tem cor saturada + texto branco, legível em fundo claro ou escuro.

```mermaid
flowchart LR
    ROOT(("rag-skill")):::root

    ROOT --- E["Entrada"]:::inp
    ROOT --- P["Pipeline"]:::pipe
    ROOT --- S["Saída"]:::out
    ROOT --- C["Consumo"]:::use
    ROOT --- K["Comandos"]:::cmd

    E --- E1["Spec OpenAPI / Swagger"]:::inp
    E --- E2["Sites: Mintlify · Docusaurus<br/>GitBook · ReadMe"]:::inp
    E --- E3["PDF"]:::inp
    E --- E4["Repositório Git"]:::inp
    E --- E5["Pasta local"]:::inp
    E --- E6["SPA JavaScript"]:::inp
    E --- E7["Portal FIS Code Connect"]:::inp

    P --- P1["① Ingest — detecta e baixa"]:::pipe
    P --- P2["② Normalize — vira DocSet"]:::pipe
    P --- P3["③ Organize — LLM ou fallback"]:::pipe
    P --- P4["④ Emit — gera e valida"]:::pipe

    S --- S1["SKILL.md"]:::out
    S --- S2["Módulos por tema"]:::out
    S --- S3["INDEX.md"]:::out
    S --- S4["ragskill.lock.json"]:::out

    C --- C1["GitHub Copilot"]:::use
    C --- C2["Claude Code"]:::use

    K --- K1["detect"]:::cmd
    K --- K2["build"]:::cmd
    K --- K3["validate"]:::cmd
    K --- K4["install"]:::cmd
    K --- K5["update"]:::cmd

    classDef root fill:#1a1a1a,color:#ffffff,stroke:#999,stroke-width:2px,font-weight:bold
    classDef inp  fill:#1b6e3c,color:#ffffff,stroke:#0d4022,font-weight:bold
    classDef pipe fill:#b5651d,color:#ffffff,stroke:#7a4212,font-weight:bold
    classDef out  fill:#b0322b,color:#ffffff,stroke:#75201b,font-weight:bold
    classDef use  fill:#6a3aa0,color:#ffffff,stroke:#45266b,font-weight:bold
    classDef cmd  fill:#1565c0,color:#ffffff,stroke:#0d3f7a,font-weight:bold
```

---

## 2. A ideia central: um formato-pivô

O truque que faz tudo funcionar: **não existe um pipeline por tipo de site**. Tudo converge para **um único formato intermediário** (o `DocSet`), com duas metades independentes:

```mermaid
flowchart LR
    subgraph FONTES["FONTES (heterogêneas)"]
        A1[Spec OpenAPI]
        A2[Site de docs]
        A3[PDF]
        A4[Repo Git]
        A5[SPA]
    end

    subgraph ADAPTERS["Source Adapters (plugáveis)"]
        B[cada fonte tem<br/>seu adapter]
    end

    IR[(DocSet<br/>formato único)]

    subgraph SAIDA["SAÍDA (estável)"]
        D[Agent Skill<br/>SKILL.md + módulos]
    end

    FONTES --> ADAPTERS --> IR
    IR -->|Organize + Emit| D

    style IR fill:#4a90d9,color:#fff
    style D fill:#3aa655,color:#fff
```

**Por que isso importa (fala para a plateia):** adicionar suporte a um site novo = escrever **um adapter**. O gerador de skill nunca muda. É isso que torna a ferramenta "dinâmica independente do layout do site".

---

## 3. Os 4 estágios do pipeline

```mermaid
flowchart TD
    START([fonte: URL, arquivo, pasta ou repo]) --> S1

    subgraph S1["① INGEST — detecta e baixa"]
        direction TB
        D1[cascata de detecção<br/>acha o tipo da fonte]
        D2[adapter baixa o conteúdo<br/>cache + robots + throttle]
        D1 --> D2
    end

    S1 --> S2

    subgraph S2["② NORMALIZE — vira DocSet"]
        direction TB
        N1[cada unidade → markdown<br/>com front matter + sourceUrl]
        N2[classifica: endpoint / guia / conceito]
        N3[garante IDs únicos + hash]
        N1 --> N2 --> N3
    end

    S2 --> S3

    subgraph S3["③ ORGANIZE — dá sentido"]
        direction TB
        O1{Copilot CLI<br/>disponível?}
        O1 -->|sim| O2[LLM agrupa em módulos<br/>+ escreve description/triggers]
        O1 -->|não / --no-llm| O3[fallback determinístico<br/>agrupa por tag/seção]
    end

    S3 --> S4

    subgraph S4["④ EMIT — gera a skill"]
        direction TB
        E1[SKILL.md + módulos + INDEX]
        E2[ragskill.lock.json<br/>para rebuild incremental]
        E3[valida: links, sourceUrl, front matter]
        E1 --> E2 --> E3
    end

    S4 --> DONE([skill instalável])

    style S1 fill:#e8f0fe,stroke:#4a90d9
    style S2 fill:#e8f5e9,stroke:#3aa655
    style S3 fill:#fff3e0,stroke:#f0993a
    style S4 fill:#f3e5f5,stroke:#9a4ad9
```

---

## 4. A cascata de detecção (o "cérebro" do Ingest)

Quando você passa uma URL, a ferramenta sonda em ordem até achar o melhor caminho:

```mermaid
flowchart TD
    URL([URL do site]) --> P1

    P1{Tem spec<br/>OpenAPI?} -->|sim| R1[✔ OpenAPIAdapter<br/>parse direto do contrato]
    P1 -->|não| P2

    P2{Tem<br/>llms.txt?} -->|sim| R2[✔ LlmsTxtAdapter<br/>índice pronto de páginas]
    P2 -->|não| P3

    P3{Plataforma<br/>conhecida?<br/>Mintlify, GitBook...} -->|sim| R3[✔ PlatformAdapter<br/>truque .md por página]
    P3 -->|não| P4

    P4{Tem<br/>sitemap.xml?} -->|sim| R4[✔ CrawlAdapter<br/>varre as páginas]
    P4 -->|não| P5

    P5{HTML vazio?<br/>SPA JavaScript} -->|sim| R5[✔ BrowserAdapter<br/>renderiza com Playwright]
    P5 -->|não| R6[último recurso:<br/>crawl bruto]

    style R1 fill:#1b6e3c,color:#fff,font-weight:bold
    style R2 fill:#1b6e3c,color:#fff,font-weight:bold
    style R3 fill:#1b6e3c,color:#fff,font-weight:bold
    style R4 fill:#1565c0,color:#fff,font-weight:bold
    style R5 fill:#b5651d,color:#fff,font-weight:bold
```

> **Fala:** as sondas de OpenAPI, llms.txt e plataforma são checagens HTTP baratas e rodam sempre; o browser (caro) só entra se o resto falhar. É a mesma URL da Synctera que detecta Mintlify + 350 endpoints + 630 guias sozinho.

---

## 5. Os adapters (uma fonte, um plugin)

| Adapter | Cobre | Como |
|---|---|---|
| `openapi` | Spec OpenAPI/Swagger (URL ou arquivo) | parse do contrato, resolve `$ref` |
| `llmstxt` | Sites com `/llms.txt` | índice pronto → baixa cada página |
| `platform` | Mintlify, Docusaurus, GitBook, ReadMe | fingerprint + truque `.md` por página |
| `crawl` | Sites com sitemap ou links | varre same-origin, trafilatura/markitdown |
| `browser` | **SPAs** (JS-pesado) | Playwright renderiza o DOM |
| `pdf` | PDF | Docling ou pdfplumber (headings por fonte) |
| `gitrepo` | Repositório Git | clone raso + globs + blob URLs |
| `localfiles` | Pasta local (specs + HTML + MD) | roteia por extensão |
| `fis-codeconnect` | Portal FIS Code Connect | token anônimo + API interna |

> **Prova real:** `--adapter fis-codeconnect` na URL do Horizon extraiu **331 endpoints** ao vivo; a Synctera gerou **350 endpoints + 629 guias**.

---

## 6. Os comandos

```mermaid
flowchart LR
    C1[detect<br/>o que ele encontra] --> C2[build<br/>gera a skill]
    C2 --> C3[validate<br/>checa integridade]
    C3 --> C4[install<br/>copia p/ Copilot/Claude]
    C4 --> C5[update<br/>rebuild incremental]

    style C2 fill:#3aa655,color:#fff
```

- **`detect <fonte>`** — mostra o plano de extração, sem gerar nada (instantâneo).
- **`build <fonte...> --name x`** — o pipeline completo. Aceita múltiplas fontes (ex.: PDF + repo Git numa skill só).
- **`validate <dir>`** — front matter, links internos, `sourceUrl` em 100% dos arquivos.
- **`install <dir> --target claude|copilot|repo|all`** — copia/symlink para os diretórios de skill.
- **`update <dir>`** — reconstrói do lockfile, **preservando suas edições à mão** (compara por hash).

---

## 7. O que sai (a Agent Skill)

```mermaid
flowchart TD
    ROOT[minha-skill/] --> SK[SKILL.md<br/>ponto de entrada: quando usar + auth + regras]
    ROOT --> IDX[INDEX.md<br/>tabela mestra de tudo]
    ROOT --> LOCK[ragskill.lock.json<br/>fontes + hashes p/ rebuild]
    ROOT --> M1[accounts/<br/>README + endpoints .md]
    ROOT --> M2[cards/<br/>README + endpoints .md]
    ROOT --> M3[.../guides/<br/>guias e conceitos]

    style SK fill:#3aa655,color:#fff
```

Cada arquivo de endpoint tem: front matter (`method`, `path`, `operationId`, `sourceUrl`...), descrição, autenticação, tabelas de parâmetros, corpo de exemplo, respostas e um **cURL montável**. Tudo com o **link de origem canônico** — a regra nº 1 da skill é *sempre citar o `sourceUrl`*.

---

## 8. Roteiro sugerido para a apresentação (5 min)

1. **O problema** (30s) — "cada API tem doc num formato diferente; queria que o Copilot/Claude soubessem responder sobre elas de forma fiel." → *slide do mapa mental (§1)*
2. **A sacada** (1min) — "um formato-pivô + adapters plugáveis: adicionar um site novo é escrever um adapter, o resto nunca muda." → *slide §2*
3. **Como funciona** (1.5min) — "4 estágios: detecta → normaliza → organiza (com LLM) → emite." → *slide §3*
4. **O pulo do gato** (1min) — "a cascata de detecção descobre sozinha se é OpenAPI, Mintlify, PDF ou SPA." → *slide §4*
5. **Prova** (1min) — "roda ao vivo: Synctera → 350 endpoints + 629 guias; Horizon (FIS, SPA protegido) → 331 endpoints." → *terminal ou §5*
6. **Fecho** — "resultado: uma pasta que Copilot e Claude carregam sozinhos e respondem citando a fonte."

---

## Como apresentar estes diagramas

- **VS Code:** instale a extensão *Markdown Preview Mermaid Support* → abra este arquivo → `Cmd+Shift+V`.
- **Slides:** cole cada bloco ` ```mermaid ` em [Slidev](https://sli.dev), [Marp](https://marp.app) ou [HackMD](https://hackmd.io) — todos renderizam Mermaid nativo.
- **Exportar imagem:** [mermaid.live](https://mermaid.live) — cole o bloco, exporte PNG/SVG para colar no PowerPoint/Keynote.
