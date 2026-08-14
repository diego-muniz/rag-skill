# Fluxo técnico

Como uma URL de documentação vira uma Agent Skill. Complementa a
[apresentação](apresentacao.html), que cobre o mesmo assunto sem os detalhes de
implementação.

Cada caixa cita o módulo e a função reais, então dá para pular do diagrama para
o código.

---

## 1. Visão geral

```mermaid
flowchart LR
    SRC[Fonte<br/>URL, arquivo, pasta] --> D[1 · Detect<br/>rag_skill/detect.py]
    D --> I[2 · Ingest<br/>adapters/]
    I --> N[3 · Normalize<br/>rag_skill/normalize.py]
    N --> E[4 · Emit<br/>emit/skill.py]
    E --> V{validate_skill}
    V -->|erros| FAIL[exit 3]
    V -->|ok| OUT[skills/nome/]

    style D fill:#dceae5,stroke:#1f6a5c
    style I fill:#dceae5,stroke:#1f6a5c
    style N fill:#dceae5,stroke:#1f6a5c
    style E fill:#dceae5,stroke:#1f6a5c
```

Códigos de saída: `0` sucesso · `1` nada extraível · `3` falha de validação ·
`4` erro de uso.

---

## 2. Roteamento da fonte

Antes do detect, a CLI decide que tipo de fonte recebeu — só URL de site chega
ao detect.

```mermaid
flowchart TD
    A[loc] --> B{termina em .pdf?}
    B -->|sim| PDF[PdfAdapter<br/>docling ou pdfplumber]
    B -->|não| C{é diretório?}
    C -->|sim| D{tem .git?}
    D -->|sim| GIT[GitRepoAdapter]
    D -->|não| LOC[LocalFilesAdapter]
    C -->|não| E{git+ ou URL de forge?<br/>_is_repo_url}
    E -->|sim| GIT
    E -->|não| F{codeconnect.fisglobal.com?}
    F -->|sim| FIS[FisCodeConnectAdapter]
    F -->|não| G{openapi.probe == 1.0?<br/>parseia como spec?}
    G -->|sim| OA[OpenAPIAdapter direto]
    G -->|não| H{é URL http?}
    H -->|não| ERR[exit 1<br/>não é spec, PDF, pasta nem repo]
    H -->|sim| DET[detect]

    style DET fill:#dceae5,stroke:#1f6a5c
```

`_is_repo_url` exige host de forge **e** dono/repo no caminho — `docs.github.com/en/rest`
é site de documentação, não repositório. Transportes `ext::` e `file::` são
recusados em `gitrepo.check_transport`, porque executam comando em vez de buscar.

---

## 3. Detect

```mermaid
flowchart TD
    S[GET seed] --> S0{status}
    S0 -->|0| E0[nota: motivo real<br/>DNS / timeout / TLS]
    S0 -->|429, 503| E1[nota: rate limit]
    S0 -->|200| SPA{is_probably_spa?}
    SPA -->|sim, e --browser| REN[PlaywrightRenderer.render<br/>captura XHR JSON]
    SPA -->|não| FP
    REN --> FP[fingerprint<br/>mintlify / readme / docusaurus / gitbook]

    FP --> P1[LlmsTxtAdapter.probe]
    FP --> P2[CrawlAdapter.probe]
    P1 --> CH{escolha da rota}
    P2 --> CH
    CH -->|llms.txt cobre a doc| L[content = llmstxt]
    CH -->|llms.txt é toco<br/>_llms_is_a_stub| C[content = crawl<br/>fallback = llmstxt]

    L --> DS[discover_specs]
    C --> DS
    DS --> SEL[select_specs]

    style DS fill:#dceae5,stroke:#1f6a5c
```

**`_llms_is_a_stub`** — o `llms.txt` da Netlify indexa 5 páginas de um sitemap
com 417, e o da Intercom 6 de 6737. Regra: sitemap ≥ 20 páginas **e** > 5× as
entradas do índice. Se a rota escolhida não ingerir nada, a CLI tenta a outra
antes de desistir.

---

## 4. Descoberta de spec

Nove fontes, da mais barata à mais cara. Todas contribuem — um fornecedor com
uma spec por produto rende várias candidatas.

```mermaid
flowchart TD
    START[discover_specs] --> S1[1 · explicit<br/>--spec e specs do llms.txt]
    S1 --> S2[2 · page<br/>spec-url, data-url, SwaggerUIBundle]
    S2 --> S3[3 · docs-config<br/>docs.json / mint.json]
    S3 --> CA{_is_catch_all?<br/>host responde 200 a tudo}
    CA -->|sim| S5
    CA -->|não| S4[4 · well-known-path<br/>origem + caminho do seed]
    S4 --> S5[5 · embedded<br/>__NEXT_DATA__, script JSON]
    S5 --> S6[6a · api-catalog<br/>RFC 9727 .well-known]
    S6 --> S6B[6b · catalog<br/>catálogo registrado]
    S6B --> S7{achou algo?}
    S7 -->|não| S8[7 · known-spec<br/>known_specs.py]
    S7 -->|sim| SEL
    S8 --> S9{achou algo?}
    S9 -->|não| S10[8 · js-bundle<br/>lê os chunks da página]
    S9 -->|sim| SEL
    S10 --> S11[9 · xhr<br/>capturado pelo browser]
    S11 --> SEL[select_specs]

    style S1 fill:#dceae5,stroke:#1f6a5c
    style SEL fill:#dceae5,stroke:#1f6a5c
```

Cada candidata é **baixada e parseada** antes de contar — não basta a URL existir.

**Proteção contra SSRF:** uma URL descoberta na página de terceiro que resolva
para endereço privado, loopback ou link-local é recusada e reportada — salvo se
o próprio seed já for privado, caso em que o operador escolheu o alvo.

### Seleção entre candidatas

```mermaid
flowchart LR
    A[candidatas] --> B{--api-version?}
    B -->|all| ALL[todas]
    B -->|vN / legacy| ONE[a que casar]
    B -->|não informado| G[agrupa por título<br/>_group_key]
    G --> H{quantos grupos?}
    H -->|> 1| MULTI[uma por grupo<br/>produtos diferentes]
    H -->|1| NEW[a mais nova<br/>_newest]
```

Título igual = mesma API em versões ou formatos diferentes. Títulos distintos =
produtos distintos, e todos entram.

---

## 5. Ingest de spec

```mermaid
flowchart TD
    A[texto da spec] --> B[_parse_spec<br/>JSON, senão YAML seguro]
    B --> C[_cyclic_pointers<br/>grafo de refs, acha os ciclos]
    C --> D[_resolve_local_refs<br/>expande cada ponteiro uma vez]
    D --> E{ref externo?}
    E -->|sim| F[mantém como $ref<br/>e reporta]
    E -->|não| G[RawDoc por operação]
```

Expandir `$ref` com `jsonref` não termina em spec grande: seus proxies devolvem
objeto novo a cada acesso, então a detecção de ciclo por identidade nunca
dispara. Achar os ciclos **antes** permite expandir cada ponteiro uma vez e
compartilhar o resultado — a spec da Stripe sai de "não termina" para 0,7 s nas
589 operações.

Um schema recursivo é desdobrado **um nível**, com os próprios membros mantidos
como ponteiro: o endpoint documenta seus campos sem a expansão perseguir um
ponto fixo que não existe.

---

## 6. Ingest de página

O que acontece com cada página baixada pelo `llmstxt` ou pelo `crawl`.

```mermaid
flowchart TD
    U[URL da página] --> M{plataforma serve .md?<br/>mintlify, readme}
    M -->|sim| MD[busca URL + .md<br/>valida contra o HTML]
    M -->|não| HT[html_to_markdown<br/>trafilatura → markitdown]
    MD --> R
    HT --> R{readme_page_rawdocs<br/>tem OpenAPI embutido?}
    R -->|sim| STRUCT[endpoints estruturados<br/>+ prosa na descrição]
    R -->|não| SP{split_operations<br/>≥ 2 seções declaram operação?}
    SP -->|sim| MANY[um documento por seção]
    SP -->|não| PO{primary_operation}
    PO -->|achou| EP[endpoint<br/>method + path no front matter]
    PO -->|não| GD[guide]

    style STRUCT fill:#dceae5,stroke:#1f6a5c
    style MANY fill:#dceae5,stroke:#1f6a5c
    style EP fill:#dceae5,stroke:#1f6a5c
```

### Hierarquia de evidência

Quando não há spec, método e caminho são recuperados da própria página. As
mesmas formas aparecem em tutoriais que só *chamam* a API, então cada tipo de
evidência vale conforme o quanto se sustenta sozinho.

| Evidência | Exemplo | Confiança | Vale sozinha |
|---|---|---|---|
| `heading` | `## POST /v2/payments` | 1.00 | sim |
| `lead` | página abre com `**POST /v1/conta**` | 0.95 | sim |
| `request-line` | `GET /me/messages` dentro de fence | 0.90 | sim |
| `curl` com `-X` | `curl -X GET …` | 0.90 | em referência, ou título casa |
| `block` | verbo, e a URL na linha seguinte | 0.85 | em referência |
| `line` | `` `POST /v3/smtp/email` `` | 0.80 | em referência |
| `curl` implícito | `curl …` sem `-X` | 0.50–0.60 | só se os exemplos concordarem |

Regras que evitam falso positivo:

- Fences são retirados antes da varredura de linha — código de exemplo não conta.
  A exceção é a linha que é *exatamente* `MÉTODO /caminho`: essa é a request line.
- `curl … | sh` é instalação de software, não chamada de API.
- Barras duplicadas colapsam: `/v1//payments` e `/v1/payments` são a mesma rota.
- Página fora da árvore de referência só vira endpoint se o título nomear a rota.

---

## 7. Normalize e Emit

```mermaid
flowchart TD
    A[RawDocs] --> B{raw_type}
    B -->|openapi-facts| F[auth, servers, versões]
    B -->|openapi-operation| EM[_endpoint_meta<br/>render_endpoint]
    B -->|md-file, html-page| GM[_guide_meta<br/>endpoint se tiver operation]
    EM --> U[ensure_unique<br/>resolve colisão de nome]
    GM --> U
    U --> L[_absolutize_links<br/>links relativos → doc oficial]
    L --> H[contentHash sha256]
    H --> W[escreve em documents/]
    W --> EMIT[emit_skill]
    EMIT --> PRUNE[_prune_stale<br/>remove o que sumiu da fonte]
    PRUNE --> LOCK[ragskill.lock.json]
```

**`_prune_stale`** compara com o lockfile anterior e apaga o que este build não
produziu — sem isso a skill acumula endpoints que a documentação já removeu.
Arquivo editado à mão é preservado e reportado.

**`ensure_unique`** desempata nome por tag, depois por `source_id`, depois por
contador. Nomes são limitados a 100 caracteres: título longo demais não é nome
de arquivo válido em lugar nenhum.

---

## 8. Saída

```
more-us-stripe/
├── SKILL.md              front matter + auth + servers + módulos
├── INDEX.md              todos os documentos, com link de origem
├── README.md
├── REGENERATE.md
├── ragskill.lock.json    fontes, hashes, moduleMap — usado pelo update
└── payments/
    ├── README.md         endpoints por tag + guias
    ├── POST-v1-charges.md
    └── guides/
```

Front matter de um endpoint:

```yaml
---
module: payments
tag: Payments
method: POST
path: "/v1/charges"
operationId: PostCharges
kind: endpoint
sourceUrl: "https://…/spec3.json#operation/PostCharges"
prodUrl: "https://api.stripe.com/v1/charges"
contentHash: sha256:aab198…
---
```

`rag-skill update <dir>` relê o lockfile, reconstrói o que mudou e preserva o
que você editou — a menos que passe `--force`.
