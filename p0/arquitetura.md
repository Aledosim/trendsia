# Arquitetura do Sistema — Gerador Inteligente de Templates DOCX (P0)

Este documento descreve a arquitetura da aplicação CLI responsável por transformar um documento Word (`.docx`) base e uma planilha Excel (`.xlsx`) em um template Jinja pronto para renderização em lote com `python-docx-template` (`docxtpl`).

---

## Sumário

- [1. Visão Geral (Macro)](#1-visão-geral-macro)
- [2. Estrutura de Diretórios](#2-estrutura-de-diretórios)
- [3. Responsabilidades dos Módulos](#3-responsabilidades-dos-módulos)
- [4. Fluxo de Transformação (JSON → Template Jinja)](#4-fluxo-de-transformação-json--template-jinja)
  - [4.1 Fluxo de Execução e Protocolo entre `GeradorTemplates` e `RepositorioDocumentos`](#41-fluxo-de-execução-e-protocolo-entre-geradortemplates-e-repositoriodocumentos)
- [5. Desacoplamento com `Protocol`](#5-desacoplamento-com-protocol)
  - [5.1 Assinaturas, Fases (`EtapaGeracao`) e Tratamento dos Callbacks](#51-assinaturas-fases-etapageracao-e-tratamento-dos-callbacks)
    - [Fases de `EtapaGeracao` e momentos exatos de emissão em `GeradorTemplates.gerar`](#fases-de-etapageracao-e-momentos-exatos-de-emissão-em-geradortemplatesgerar)
- [6. Decisões de Validação, Erros, Retentativas e CLI](#6-decisões-de-validação-erros-retentativas-e-cli)
- [7. Estratégia de Testes (3 Camadas) e Ritmo TDD](#7-estratégia-de-testes-3-camadas-e-ritmo-tdd)
  - [Ritmo de Implementação (Inside-out com TDD a partir do núcleo)](#ritmo-de-implementação-inside-out-com-tdd-a-partir-do-núcleo)

---

## 1. Visão Geral (Macro)

O sistema é dividido em duas partes independentes:

1. **Gateway (`llm-proxy/`) — infraestrutura isolada:** container Nginx hospedado no Azure que expõe a LLM institucional (`qwen3.5:9b-q4_K_M`) como uma API compatível com o padrão OpenAI (`/v1/*`).
2. **Aplicação CLI (`cli.py` + `src/cli/` + `src/gerador_templates/`) — núcleo e interface do projeto:** executa localmente e se comunica com qualquer provedor OpenAI-compatível (LLM local como Ollama, API gratuita em nuvem ou o `llm-proxy` institucional) apenas alterando variáveis de ambiente (`.env`).

```mermaid
flowchart LR
    User["Usuária (CLI)"] --> CLI["cli.py / src/cli/app.py\nUI de terminal: argparse,\ncallbacks de print e exit code"]
    CLI --> Comp["composicao.py\nComposition Root:\nlê config e conecta objetos"]
    Comp --> Config["infra/config.py\nLê .env / env vars e\nretorna ConfiguracaoLLM"]
    Comp --> Gerador["nucleo/gerador.py\nGeradorTemplates\n(orquestrador fino)"]

    Gerador --> RepoPort["contratos.py\nProtocol RepositorioDocumentos"]
    Gerador --> ExtratorPort["contratos.py\nProtocol ExtratorMapeamento"]
    Gerador --> ValidadorPort["contratos.py\nProtocol ValidadorMapeamento"]

    RepoPort -. "implementado por" .- Docs["infra/documentos.py\nLê .docx/.xlsx e\nsalva .docx com {{ Coluna }}"]
    ExtratorPort -. "implementado por" .- Prompts["nucleo/prompts.py\nMonta prompts e\nchama LLMClient"]
    ValidadorPort -. "implementado por" .- Validador["nucleo/validador.py\nLimpa resposta, parseia\ne valida JSON"]

    Gerador --> Regras["nucleo/regras_template.py\nRegras compartilhadas:\ncolunas, regex e caminho de saída"]
    Validador --> Regras
    Docs --> Regras

    Prompts --> LLMPort["contratos.py\nProtocol LLMClient"]
    LLMPort -. "implementado por" .- Client["infra/openai_client.py\nOpenAILLMClient"]
    Config -.-> Client
    Client ==> LLM["LLM (OpenAI-compatível)\nLocal / Nuvem / llm-proxy"]
```

---

## 2. Estrutura de Diretórios

A aplicação separa explicitamente a **biblioteca reutilizável** (`src/gerador_templates/`, organizada em arquitetura hexagonal leve com `nucleo/`, `infra/` e `composicao.py`, sem dependência de UI) da **camada de entrega** (`src/cli/`, pacote irmão em `src/`). Assim, na integração futura com o renderizador de documentos em massa, uma interface unificada (CLI ou Web) poderá importar `gerador_templates` diretamente como biblioteca e substituir apenas `src/cli/` + `cli.py`.

```text
p0/
├── cli.py                                  # Entrypoint fino na raiz chamando cli.app:main
├── .env.example                            # Exemplo de configuração de acesso à LLM
├── pytest.ini                              # Configuração do pytest, pythonpath e marcadores (llm, e2e)
├── requirements.txt                        # Dependências de produção
├── requirements-dev.txt                    # Dependências de desenvolvimento e testes
├── llm-proxy/                              # Container proxy reverso para a LLM institucional
├── src/
│   ├── gerador_templates/                  # Biblioteca pura (agnóstica de UI)
│   │   ├── composicao.py                   # Composition Root: instancia infra + nucleo e conecta callbacks da UI
│   │   ├── nucleo/                         # Domínio e orquestração (zero SDK externo; único acesso ao FS é checagem de caminho de saída)
│   │   │   ├── _validacao_entrada.py       # Validações compartilhadas entre prompts.py e validador.py (texto_base e colunas)
│   │   │   ├── erros.py                    # Exceções de domínio (GeradorTemplatesError, ConfiguracaoError, LLMError, DocumentoError, ValidacaoMapeamentoError)
│   │   │   ├── contratos.py                # Protocols (LLMClient, RepositorioDocumentos, ExtratorMapeamento, ValidadorMapeamento) e dataclasses
│   │   │   ├── regras_template.py          # Regras compartilhadas: validação de colunas Jinja, regex/busca de trechos e caminho de saída
│   │   │   ├── prompts.py                  # Implementa ExtratorMapeamento: monta SYSTEM_PROMPT/user_prompt e chama Protocol LLMClient
│   │   │   ├── validador.py                # Implementa ValidadorMapeamento: limpeza (<think>/markdown), parse estrito e validação do JSON
│   │   │   └── gerador.py                  # Classe GeradorTemplates: orquestração, retentativa de validação e callback de progresso
│   │   └── infra/                          # Adaptadores de mundo externo (rede, .env, arquivos)
│   │       ├── _validacao_llm.py           # Validações compartilhadas entre config.py e openai_client.py (base_url, api_key, reasoning_effort)
│   │       ├── config.py                   # Lê .env (no CWD) / variáveis de ambiente e produz ConfiguracaoLLM
│   │       ├── openai_client.py            # OpenAILLMClient (SDK openai + retentativas HTTP explícitas e ciclo de vida close/with)
│   │       └── documentos.py               # Implementa RepositorioDocumentos: leitura .docx/.xlsx e substituição cirúrgica por {{ Coluna }}
│   └── cli/                                # Camada de entrega / UI de terminal, irmã de gerador_templates
│       └── app.py                          # argparse, callbacks de feedback no terminal e tradução de erros para exit code
└── tests/
    ├── conftest.py                         # Fixtures compartilhadas (caminhos de fixtures reais)
    ├── helpers.py                          # Utilitários de teste para .docx/.xlsx, Protocol e renderização docxtpl
    ├── fixtures/                           # Arquivos de exemplo (bilhete_base.docx, dados_alunos.xlsx, docx_esperado.docx)
    ├── unit/                               # Testes unitários rápidos (sem rede)
    │   ├── config/                         # Carregamento e validação de ConfiguracaoLLM (test_config_*.py)
    │   ├── gerador/                        # Fakes em memória, fluxo, erros e progresso de GeradorTemplates (test_gerador_*.py)
    │   ├── validador/                      # Limpeza, parse estrito e validação semântica de JSON (test_validador_*.py)
    │   ├── test_regras_template.py         # Regras compartilhadas de colunas, placeholders, fronteiras de palavra e caminho de saída
    │   ├── test_prompts.py                 # Montagem de prompts, validação fail-fast e delegação de ExtratorMapeamentoLLM
    │   ├── test_documentos.py              # Contrato, configuração (max_amostras) e validação de aba ativa (None/Chartsheet) de RepositorioDocumentosLocal
    │   ├── test_openai_client.py           # Validações de parâmetros e contrato do OpenAILLMClient
    │   ├── test_composicao.py              # Wiring, resolução de config, callbacks e ciclo de vida de criar_gerador
    │   └── test_cli.py                     # Parser argparse, callbacks de saída no terminal e exit codes de src/cli/app.py
    ├── integration/                        # Testes de integração (arquivos reais, HTTP mockado e @pytest.mark.llm)
    │   ├── conftest.py                     # ServidorMockLLM e fixtures HTTP locais compartilhadas (servidor_http, ambiente_sem_proxy)
    │   ├── documentos/                     # Leitura .docx/.xlsx, gravação atômica, hyperlinks/elementos XML e compatibilidade docxtpl
    │   ├── test_validador_documentos.py    # Integração offline entre GeradorTemplates, ValidadorMapeamentoJSON, Documentos reais e docxtpl
    │   ├── test_gerador_integracao.py      # Integração offline completa (GeradorTemplates + prompts + validador + documentos)
    │   ├── test_openai_client_http.py      # OpenAILLMClient contra servidor HTTP/HTTPS local mockado
    │   ├── test_composicao_integracao.py   # Integração offline de criar_gerador contra servidor HTTP local e docxtpl
    │   ├── test_cli_integracao.py          # Integração offline de cli.py via subprocesso contra servidor HTTP local e docxtpl
    │   └── test_llm_real.py                # Smoke test e fluxo completo do GeradorTemplates (@pytest.mark.llm) contra a LLM real do .env
    └── e2e/
        └── test_happy_path.py              # Teste E2E da estória de usuário (@pytest.mark.e2e)
```

---

## 3. Responsabilidades dos Módulos

Cada módulo possui uma única responsabilidade bem delimitada, com regra de dependência estrita: **nada em `nucleo/` importa `openai`, `httpx`, `dotenv`, `docx` ou `openpyxl`**.

| Módulo | Responsabilidade | Depende de HTTP/LLM? | Depende de `.docx`/`.xlsx`? |
| :--- | :--- | :---: | :---: |
| `nucleo/_validacao_entrada.py` | Módulo interno da camada `nucleo/` que centraliza as validações *fail-fast* de `texto_base` e `colunas` (`TypeError`/`ValueError`), reutilizado por `nucleo/prompts.py` e `nucleo/validador.py`. | Não | Não |
| `nucleo/erros.py` | Define a hierarquia de exceções de domínio (`GeradorTemplatesError` como classe base, e as subclasses `ConfiguracaoError`, `LLMError`, `DocumentoError`, `ValidacaoMapeamentoError`) com mensagens claras em português. | Não | Não |
| `nucleo/contratos.py` | Define os `Protocol`s do núcleo (`LLMClient`, `RepositorioDocumentos`, `ExtratorMapeamento`, `ValidadorMapeamento`), `EtapaGeracao`, `CallbackProgresso` e modelos de dados (`DadosPlanilha`, `ResultadoGeracao`) sem importar bibliotecas externas. | Não | Não |
| `nucleo/regras_template.py` | Concentra as regras de domínio compartilhadas entre validação e documentos: validação de nomes de colunas Jinja (`validar_nome_coluna`, `validar_colunas`), formatação de placeholders (`formatar_placeholder` e `formatar_placeholder_match` com tratamento de chaves `{`/`}` adjacentes), construção/compilação de regex com fronteiras de palavra e diacríticos Unicode (`montar_padrao_trecho`, `trecho_existe_no_texto`, `compilar_padrao_mapeamento`, `preparar_mapeamento_substituicao`), substituição textual pura (`substituir_trechos_texto`) e validação de caminho de saída (`validar_caminho_saida`, único ponto no núcleo que consulta `Path.is_dir()`/`resolve()`). | Não | Não |
| `nucleo/prompts.py` | Define `SYSTEM_PROMPT`, `montar_user_prompt` e `ExtratorMapeamentoLLM` (implementa `ExtratorMapeamento`): valida entradas em modo *fail-fast* (`texto_base`, `dados_planilha` com colunas únicas e amostras não vazias, e `erro_anterior`, apoiado em `nucleo/_validacao_entrada.py`), serializa tipos de planilha com segurança (`datetime`, `Decimal`, `NaN`/`Inf`, `None`, `bool`), inclui `<erro_anterior>` apenas em retentativas e delega a chamada ao `Protocol LLMClient` retornando a resposta bruta. Não manipula callbacks. | Só o `Protocol` (`LLMClient`) | Não |
| `nucleo/validador.py` | Classe `ValidadorMapeamentoJSON` (implementa `ValidadorMapeamento`) com validação estrita (*fail-fast*, apoiado em `nucleo/_validacao_entrada.py`): remove blocos `<think>...</think>` (incluindo aninhados e `</think>` órfão de *prefill*, rejeitando blocos abertos) e cercas Markdown (` ```json ` único), faz parse JSON estrito rejeitando chaves duplicadas e constantes não padrão (`NaN`/`Infinity`), normaliza comparações em Unicode `NFC`, proíbe quebras de linha (`\n`/`\r`) em trechos e rejeita (`ValidacaoMapeamentoError`) respostas vazias, colunas inexistentes, trechos ausentes ou trechos sombreados/sobrepostos na regex combinada de `regras_template.py`. | Não | Não |
| `nucleo/gerador.py` | Classe `GeradorTemplates` (orquestrador fino): depende apenas dos `Protocol`s `RepositorioDocumentos`, `ExtratorMapeamento` e `ValidadorMapeamento` (não recebe `LLMClient` diretamente). Valida `max_tentativas >= 1` e `on_progresso` no construtor, checa antecipadamente `validar_caminho_saida(docx_entrada, docx_saida)` antes de ler arquivos ou chamar a LLM, coordena leitura → extração → validação (retentando exclusivamente `ValidacaoMapeamentoError` com resumo de erro limitado a 400 caracteres) → geração do `.docx`, notifica cada etapa via `on_progresso` e devolve `ResultadoGeracao`. | Não (usa `ExtratorMapeamento`) | Não (usa `RepositorioDocumentos`) |
| `infra/_validacao_llm.py` | Módulo interno da camada `infra/` que centraliza as regras compartilhadas de validação de `base_url`, `api_key` e `reasoning_effort` (`ValueError`), reutilizado por `infra/config.py` e `infra/openai_client.py`. | Não | Não |
| `infra/config.py` | Carrega `.env` no diretório de trabalho atual (`Path(".env")`, UTF-8 via `dotenv_values(..., interpolate=False)` com resolução isolada de `${VAR}` via `parse_variables` sem mutar nem vazar `os.environ` quando `environ` é injetado) e variáveis de ambiente (`LLM_API_KEY`, `LLM_BASE_URL` ou `LLM_PROXY_PORT`, `LLM_MODEL`, `LLM_TIMEOUT`, `LLM_VERIFY_SSL`, `LLM_REASONING_EFFORT`), valida entradas em modo *fail-fast* (`ConfiguracaoError`, apoiado em `infra/_validacao_llm.py`) e devolve `ConfiguracaoLLM` imutável (com `api_key` oculto no `repr`). | Não | Não |
| `infra/openai_client.py` | Implementa `OpenAILLMClient` (SDK `openai` com `temperature=0.0` padrão até `2.0`, `reasoning_effort=None` opcional enviado no payload apenas quando configurado, `max_retries=0`, `close()` e *context manager* `__enter__`/`__exit__`), validando tipos/valores de todos os parâmetros em runtime (`base_url`, `api_key`, `model`, `timeout`, `temperature`, `reasoning_effort`, `max_tentativas`, `espera_entre_tentativas`, `verify_ssl`, `on_retentativa`, apoiado em `infra/_validacao_llm.py`), aplicando retentativas explícitas via `on_retentativa` para erros transitórios (HTTP 5xx, 408, 429, timeout e erro de conexão sem causa SSL), rejeitando truncamento (`finish_reason == "length"`) e traduzindo falhas para `LLMError`. | **Sim** | Não |
| `infra/documentos.py` | Classe `RepositorioDocumentosLocal` (implementa `RepositorioDocumentos`, com `max_amostras=5` validado) apoiada nas regras de `nucleo/regras_template.py`: lê `.docx` na ordem natural (`iter_inner_content()` sobre parágrafos do corpo e tabelas, deduplicando células mescladas via `_tc` e descendo em subtabelas aninhadas) e `.xlsx` (`openpyxl` em `data_only=True, read_only=True`, removendo `None` à direita no cabeçalho, ignorando linhas vazias ou só com espaços e normalizando linhas curtas/colunas extras), valida entradas (`DocumentoError` para arquivos ausentes/corrompidos, `.docx` vazio, `Chartsheet` ou planilha sem cabeçalho/dados), aplica substituições cirúrgicas em nós textuais (inclusive `<w:hyperlink>`) preservando formatação, `<w:drawing>`, `<w:br>` e `<w:tab>`, e grava o `.docx` de forma atômica (`NamedTemporaryFile` + `os.replace`) evitando sobrescrever a entrada. | Não | **Sim** |
| `composicao.py` | *Composition Root* compartilhado por qualquer UI externa (`src/cli/`, futura `web/` ou interface unificada com o renderizador em lote): expõe o *context manager* `criar_gerador(...)`, recebe a `ConfiguracaoLLM` (ou carrega via `infra/config.py`) e os callbacks fornecidos pela UI (`on_progresso`, `on_retentativa`), instancia `OpenAILLMClient`, `ExtratorMapeamento`, `ValidadorMapeamento` e `RepositorioDocumentos`, garante o fechamento do cliente HTTP e devolve `GeradorTemplates` pronto para uso. | Instancia | Instancia |
| `cli.py` / `src/cli/app.py` | Camada de UI de terminal, isolada em pacote irmão de `gerador_templates/`: interpreta argumentos com `argparse` (stdlib, subcomando `gerar-template <docx> <xlsx> --saida <out>`), cria os callbacks de impressão no terminal (`on_progresso` e `on_retentativa`), aciona `gerador_templates.composicao` → `GeradorTemplates.gerar(...)` passando os caminhos de arquivo e traduz `GeradorTemplatesError` em mensagem amigável + código de saída (`0`, `1`, `2`, `130`). | Não | Passa caminhos |

---

## 4. Fluxo de Transformação (JSON → Template Jinja)

Em vez de pedir para a LLM reescrever o documento inteiro, a LLM atua apenas como **extratora de mapeamento**, enquanto o Python aplica as substituições de forma determinística. Isso preserva o tom e o texto originais por construção, reduz o tempo de resposta e garante a padronização `{{ Nome_Coluna }}`.

1. **Entrada (`.docx` base):**
   > `Prezada Maria Silva, informamos que o aluno João Silva possui 5 faltas na disciplina de Matemática.`
2. **Entrada (`.xlsx`):**
   - Colunas: `Nome_Aluno`, `Nome_Responsavel`, `Faltas`, `Disciplina` (com linhas de amostra).
3. **Resposta da LLM (validada por `nucleo/validador.py`):**
   ```json
   {
     "Maria Silva": "Nome_Responsavel",
     "João Silva": "Nome_Aluno",
     "5": "Faltas",
     "Matemática": "Disciplina"
   }
   ```
4. **Substituição determinística (`nucleo/regras_template.py` + `infra/documentos.py`):**
   - Os trechos são ordenados do maior comprimento para o menor e substituídos por `{{ Coluna }}` em passagem única (sem cascata), aplicando fronteiras de palavra à esquerda (`(?<!\w)`) e à direita (`(?![\w\u0300-\u036f])`, considerando letras, dígitos e marcas diacríticas `M` em Unicode `NFD`) quando a extremidade do trecho é caractere de palavra ou marca (evitando substituições parciais acidentais como `"5"` dentro de `"15"`, mas preservando símbolos como `"5%"` ou `"[A+B]"`).
   - Quando há `{` imediatamente antes ou `}` imediatamente depois do trecho, `formatar_placeholder` gera ` {{- Coluna }}` / `{{ Coluna -}} ` para evitar `{{{` ou `}}}` no Jinja.
   - A edição no `.docx` percorre o corpo na ordem natural (`iter_inner_content()`), inclui parágrafos, tabelas, células mescladas, subtabelas aninhadas e `<w:hyperlink>`, suporta múltiplos `runs` (herdando a formatação do run inicial) e altera apenas os nós textuais atingidos sem descartar `<w:drawing>`, `<w:br>` ou `<w:tab>`.
5. **Saída (`.docx` template Jinja):**
   > `Prezada {{ Nome_Responsavel }}, informamos que o aluno {{ Nome_Aluno }} possui {{ Faltas }} faltas na disciplina de {{ Disciplina }}.`

### 4.1 Fluxo de Execução e Protocolo entre `GeradorTemplates` e `RepositorioDocumentos`

O `GeradorTemplates` **não recebe textos prontos da CLI** — ele recebe os caminhos (`docx_entrada`, `xlsx_entrada`, `docx_saida`), valida imediatamente o caminho de saída via `validar_caminho_saida(docx_entrada, docx_saida)` para falhar rápido antes de ler arquivos ou acionar a LLM, e usa o contrato `RepositorioDocumentos` para buscar os dados de entrada e, ao final, gravar o template gerado. Também **não** grava a resposta bruta da LLM em disco: o que vai para `salvar_template` é o dicionário `mapeamento` já validado (`dict[str, str]`), para que `infra/documentos.py` reabra o `.docx` original (`caminho_entrada`), faça as substituições determinísticas e grave o novo `.docx` de forma atômica em `caminho_saida`.

```mermaid
sequenceDiagram
    participant CLI as src/cli/app.py (UI)
    participant Comp as composicao.py
    participant Ger as GeradorTemplates (gerador.py)
    participant Regras as regras_template.py
    participant Docs as RepositorioDocumentos (documentos.py)
    participant Ext as ExtratorMapeamento (prompts.py)
    participant LLM as LLMClient (openai_client.py)
    participant Val as ValidadorMapeamento (validador.py)

    CLI->>Comp: with criar_gerador(config, on_progresso=..., on_retentativa=...)
    Comp-->>CLI: instancia de GeradorTemplates
    CLI->>Ger: gerar(docx_entrada, xlsx_entrada, docx_saida)
    Ger->>Regras: validar_caminho_saida(docx_entrada, docx_saida)

    Ger->>Docs: ler_docx(docx_entrada)
    Docs-->>Ger: texto_base (str)
    Ger->>Docs: ler_planilha(xlsx_entrada)
    Docs-->>Ger: dados_planilha (colunas + amostras)

    loop ate max_tentativas (enquanto houver ValidacaoMapeamentoError)
        Ger->>Ext: extrair(texto_base, dados_planilha, erro_anterior)
        Ext->>LLM: completar(system_prompt, user_prompt)
        LLM-->>Ext: resposta_bruta (str)
        Ext-->>Ger: resposta_bruta (str)
        Ger->>Val: validar(resposta_bruta, texto_base, colunas)
        alt valido
            Val-->>Ger: mapeamento (dict[str, str])
        else invalido
            Val-->>Ger: levanta ValidacaoMapeamentoError(motivo)
            Note over Ger: resume motivo (<= 400 chars) em erro_anterior e tenta novamente
        end
    end

    Ger->>Docs: salvar_template(docx_entrada, mapeamento, docx_saida)
    Note over Docs: abre docx_entrada, substitui trecho por "{{ Coluna }}" e grava docx_saida atomicamente
    Docs-->>Ger: None
    Ger-->>CLI: ResultadoGeracao(mapeamento, caminho_saida, tentativas_utilizadas)
    Note over Comp,LLM: ao sair do bloco with, composicao.py fecha o OpenAILLMClient
```

---

## 5. Desacoplamento com `Protocol`

O módulo [`nucleo/contratos.py`](src/gerador_templates/nucleo/contratos.py) (fonte da verdade das assinaturas abaixo) expõe `typing.Protocol`s (`@runtime_checkable`) e modelos de dados imutáveis para isolar completamente o núcleo de domínio de bibliotecas externas (`openai`, `python-docx`, `openpyxl`) e permitir testar cada módulo de `nucleo/` de forma independente:

```python
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol, runtime_checkable


class EtapaGeracao(Enum):
    LEITURA_DOCX = "leitura_docx"
    LEITURA_PLANILHA = "leitura_planilha"
    EXTRACAO_MAPEAMENTO = "extracao_mapeamento"
    RETENTATIVA_VALIDACAO = "retentativa_validacao"
    VALIDACAO_MAPEAMENTO = "validacao_mapeamento"
    GRAVACAO_TEMPLATE = "gravacao_template"


CallbackProgresso = Callable[[EtapaGeracao, str], None]


@dataclass(frozen=True)
class DadosPlanilha:
    colunas: tuple[str, ...]
    amostras: tuple[dict[str, object], ...]


@dataclass(frozen=True)
class ResultadoGeracao:
    mapeamento: dict[str, str]
    caminho_saida: Path
    tentativas_utilizadas: int


@runtime_checkable
class LLMClient(Protocol):
    def completar(self, system_prompt: str, user_prompt: str) -> str: ...


@runtime_checkable
class RepositorioDocumentos(Protocol):
    def ler_docx(self, caminho: Path) -> str: ...
    def ler_planilha(self, caminho: Path) -> DadosPlanilha: ...
    def salvar_template(
        self,
        caminho_entrada: Path,
        mapeamento: dict[str, str],
        caminho_saida: Path,
    ) -> None: ...


@runtime_checkable
class ExtratorMapeamento(Protocol):
    def extrair(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
        erro_anterior: str | None = None,
    ) -> str: ...


@runtime_checkable
class ValidadorMapeamento(Protocol):
    def validar(
        self,
        resposta_bruta: str,
        texto_base: str,
        colunas: tuple[str, ...],
    ) -> dict[str, str]: ...
```

- **Em produção (`composicao.py` — *composition root*):** lê `ConfiguracaoLLM` (carregada de `.env` / variáveis de ambiente por `infra/config.py`), instancia `OpenAILLMClient` (usando `with` / `close()` ao final do ciclo de vida) conectando o callback `on_retentativa` da UI, injeta-o no extrator de `nucleo/prompts.py`, instancia `ValidadorMapeamento` (`nucleo/validador.py`) e `RepositorioDocumentos` (`infra/documentos.py`), e devolve `GeradorTemplates` conectado ao callback `on_progresso` da UI. Assim, `GeradorTemplates` não conhece `LLMClient`, `ConfiguracaoLLM`, `system_prompt` nem bibliotecas de arquivos, e `src/cli/app.py` fica restrito à interface de terminal.
- **Nos testes unitários do núcleo:** cada módulo recebe fakes leves em memória (`FakeLLMClient`, `FakeRepositorioDocumentos`, `FakeExtratorMapeamento`, `FakeValidadorMapeamento`), sem rede, sem *monkeypatch* e sem importar bibliotecas externas (nos unitários de `infra/`, `monkeypatch` é utilizado apenas em `infra/config.py` para simular `os.environ`, `chdir` e falhas de I/O, e em `infra/documentos.py` para simular abas ativas inválidas em `openpyxl.load_workbook`).

### 5.1 Assinaturas, Fases (`EtapaGeracao`) e Tratamento dos Callbacks

Os dois callbacks de feedback possuem assinaturas explícitas e **são sempre tratados diretamente pela camada de UI** (`src/cli/app.py` no terminal, ou `web/` / interface unificada no futuro), sem atravessar camadas intermediárias:

```python
from collections.abc import Callable
from gerador_templates.nucleo.contratos import EtapaGeracao

# Definido em nucleo/contratos.py — progresso das fases do caso de uso:
# on_progresso(etapa: EtapaGeracao, mensagem: str) -> None
CallbackProgresso = Callable[[EtapaGeracao, str], None]

# Definido em infra/openai_client.py — aviso de retentativas transitórias de transporte/HTTP:
# on_retentativa(tentativa_atual: int, max_tentativas: int, motivo: str) -> None
CallbackRetentativa = Callable[[int, int, str], None]
```

| Callback | Quem define e trata a mensagem | Quem conecta na instanciação | Quem dispara em runtime |
| :--- | :--- | :--- | :--- |
| `on_progresso` | Camada de UI (`src/cli/app.py` imprime no terminal; `web/` pode atualizar etapa + log) | `composicao.py` injeta em `GeradorTemplates` | `GeradorTemplates` em cada fase de `EtapaGeracao` |
| `on_retentativa` | Camada de UI (`src/cli/app.py` formata e imprime o aviso de rede/HTTP) | `composicao.py` injeta diretamente em `OpenAILLMClient` | `OpenAILLMClient` (timeout, erro de conexão sem SSL, HTTP 408/429/5xx) — **não** passa por `prompts.py` nem por `GeradorTemplates` |

#### Fases de `EtapaGeracao` e momentos exatos de emissão em `GeradorTemplates.gerar`

| Fase (`EtapaGeracao`) | Momento exato em que o evento é emitido | Conteúdo da `mensagem` | Quando **não** é emitido |
| :--- | :--- | :--- | :--- |
| `LEITURA_DOCX` | **Imediatamente após** `documentos.ler_docx(docx_entrada)` concluir com sucesso. | Confirma a leitura do documento base (inclui `docx_entrada.name`). | Se `validar_caminho_saida` (checagem prévia) ou `ler_docx` lançar `DocumentoError`. |
| `LEITURA_PLANILHA` | **Imediatamente após** `documentos.ler_planilha(xlsx_entrada)` concluir com sucesso. | Confirma a leitura da planilha (inclui `xlsx_entrada.name`). | Se `validar_caminho_saida`, `ler_docx` ou `ler_planilha` lançar `DocumentoError`. |
| `EXTRACAO_MAPEAMENTO` | **Imediatamente antes** da 1ª chamada a `extrator.extrair(...)` (feedback imediato antes da espera da LLM). | Informa que o conteúdo está sendo analisado para geração do template (`"analis..."` / `"gerando..."`). | Se a checagem prévia de saída ou a leitura de entrada falhar. |
| `RETENTATIVA_VALIDACAO` | **Após** `validador.validar(...)` lançar `ValidacaoMapeamentoError` (enquanto `tentativa < max_tentativas`) e **antes** da nova chamada a `extrator.extrair(...)`. | Informa a tentativa/limite (`max_tentativas`) e o resumo do motivo da falha (até 400 caracteres) antes de pedir correção. | Se a validação passar de primeira, ou na última tentativa esgotada (`tentativa == max_tentativas`). |
| `VALIDACAO_MAPEAMENTO` | **Imediatamente após** `validador.validar(...)` aprovar o mapeamento (antes de gravar o arquivo). | Resumo dos campos mapeados associando cada trecho do texto à coluna correspondente da planilha. | Se `extrator.extrair` lançar `LLMError` ou todas as tentativas de validação falharem. |
| `GRAVACAO_TEMPLATE` | **Imediatamente após** `documentos.salvar_template(...)` concluir com sucesso. | Mensagem de conclusão indicando o caminho final onde o template foi salvo (`docx_saida`). | Se `salvar_template` lançar `DocumentoError` (ou se qualquer etapa anterior falhar). |

---

## 6. Decisões de Validação, Erros, Retentativas e CLI

- **Divisão de responsabilidades sobre erros (quem detecta vs. quem decide reagir):**
  - `nucleo/regras_template.py` define as regras compartilhadas de domínio (`DocumentoError` para nomes de colunas inválidos para Jinja — vazios, não textuais, com espaços internos, não ASCII, duplicados, não identificadores Python ou palavras reservadas como `true`, `false`, `none` e `self`; mapeamento/trechos vazios na substituição; e `caminho_saida` apontando para diretório ou igual a `caminho_entrada`).
  - `infra/documentos.py` aplica essas regras na borda de arquivos e detecta falhas de I/O e formato de entrada (`DocumentoError`: arquivos ausentes, diretórios ou corrompidos; `.docx` vazio; `Chartsheet`, planilha sem aba ativa, sem cabeçalho ou sem linhas de dados válidas; e falhas ao gravar atomicamente `caminho_saida`).
  - `infra/openai_client.py` detecta falhas de transporte/rede/HTTP, respostas truncadas (`finish_reason == "length"`), erros de SDK/JSON (`APIError`, `json.JSONDecodeError`) ou conteúdo vazio e traduz para `LLMError`.
  - `nucleo/validador.py` detecta falhas estruturais e semânticas na resposta da LLM (`ValidacaoMapeamentoError`: `<think>` não fechado, múltiplas cercas Markdown ou linguagem inválida, JSON inválido/não objeto, chaves duplicadas, constantes não padrão `NaN`/`Infinity`, mapeamento vazio `{}`, trechos vazios ou com quebra de linha, colunas inexistentes, trechos ausentes em `NFC` ou trechos sombreados/sobrepostos na substituição em passagem única).
  - `nucleo/gerador.py` (`GeradorTemplates`) **não** duplica essas lógicas de parsing ou validação semântica; ele garante a checagem prévia de `validar_caminho_saida(docx_entrada, docx_saida)` antes de consumir arquivos/LLM e decide a **política de orquestração diante de erros**: retenta exclusivamente `ValidacaoMapeamentoError` (até `max_tentativas`), propaga `DocumentoError` e `LLMError` imediatamente sem retentar, e garante que `salvar_template` nunca seja chamado se a validação falhar.
- **Configuração externa (`.env`) → objeto tipado (`ConfiguracaoLLM`):**
  - As configurações são fornecidas via arquivo `.env` na raiz do projeto (relativo ao diretório de trabalho atual, lido em UTF-8 via `dotenv_values(..., interpolate=False)` com resolução isolada de `${VAR}` via `parse_variables` contra os valores já lidos e o `environ` injetado, sem efeitos colaterais em `os.environ`) ou variáveis de ambiente do sistema, sempre com precedência de `environ` sobre o `.env`.
  - Para reduzir atrito no fluxo institucional, `infra/config.py` adota padrões alinhados ao `llm-proxy` (`model="qwen3.5:9b-q4_K_M"`, `timeout=300.0`, `verify_ssl=True`, `reasoning_effort=None`) e aceita a variável auxiliar `LLM_PROXY_PORT` (`1..65535`) para compor automaticamente `http://devel-llm.eastus.cloudapp.azure.com:<porta>/v1` quando `LLM_BASE_URL` não for definida na mesma fonte — sem expor `LLM_PROXY_PORT` na interface pública de `ConfiguracaoLLM`. Dentro da mesma fonte (`environ` ou `.env`), `LLM_BASE_URL` explícita tem precedência sobre `LLM_PROXY_PORT` (e falha imediatamente se declarada vazia); entre fontes diferentes, `environ` sempre tem precedência sobre `.env` (assim, `LLM_PROXY_PORT` no ambiente sobrescreve `LLM_BASE_URL` no `.env`).
  - Qualquer ausência obrigatória, erro de leitura/decodificação do `.env`, `LLM_API_KEY` não ASCII ou com quebra de linha, `LLM_BASE_URL` com esquema inválido, `?`, `#`, espaços/caracteres de controle ou porta fora de `1..65535`, ou valor inválido em `LLM_TIMEOUT`/`LLM_VERIFY_SSL`/`LLM_REASONING_EFFORT` levanta `ConfiguracaoError` (*fail-fast*). O objeto retornado `ConfiguracaoLLM` é imutável (`frozen=True`), oculta `api_key` em `repr()` e é consumido apenas pelo *Composition Root* (`composicao.py`).
- **Retentativas explícitas e callbacks separados em duas camadas:**
  - **Transporte (`infra/openai_client.py`):** `OpenAILLMClient` utiliza `temperature=0.0` padrão (validado no intervalo `[0.0, 2.0]`), `reasoning_effort=None` opcional (validado e enviado no payload apenas quando configurado) e `max_retries=0` no SDK `openai` (evitando esperas silenciosas opacas), valida tipos e valores de todos os parâmetros no construtor (`TypeError`/`ValueError`), aplica retentativas explícitas apenas para falhas transitórias (erros HTTP 5xx, 408, 429, timeout e erro de conexão não-SSL) notificando a UI via callback `on_retentativa(tentativa_atual, max_tentativas, motivo)` (conectado no construtor por `composicao.py`), expõe `close()` e *context manager* (`with`) para fechar o pool HTTP, e falha imediatamente em erros definitivos (ex.: 401/autenticação, SSL ou `finish_reason == "length"`) com mensagens amigáveis via `LLMError`.
  - **Validação semântica/JSON (`nucleo/gerador.py`):** se `ValidadorMapeamento` levantar `ValidacaoMapeamentoError`, `GeradorTemplates` realiza retentativa explícita (configurável via `max_tentativas`) reenviando o motivo do erro ao `ExtratorMapeamento` para correção antes de falhar, notificando a UI via `on_progresso`. `nucleo/prompts.py` não precisa repassar nenhum callback.
  - **Contrato da mensagem de erro de validação:** no P0, `ValidadorMapeamentoJSON` inclui na própria mensagem de `ValidacaoMapeamentoError` o identificador específico que falhou (ex.: o nome exato da coluna inexistente ou o trecho não encontrado no texto), e `GeradorTemplates` normaliza e limita esse texto em `_resumir_erro_validacao(exc)` (`.strip()` com fallback padrão e truncamento a 400 caracteres com `"..."`) antes de enviá-lo como `erro_anterior` e à notificação `RETENTATIVA_VALIDACAO`. Essa escolha foi preferida em relação a um erro genérico (que reduz a taxa de autocorreção em modelos menores como `qwen3.5:9b-q4_K_M`) ou a objetos de erro estruturados (que adicionariam complexidade ao contrato antes de haver necessidade real). Caso no futuro seja preciso separar a mensagem da UI da instrução enviada à LLM, o contrato de `erro_anterior` pode evoluir para um objeto tipado de erro sem alterar a orquestração.
- **Separação entre UI (`src/cli/app.py`) e biblioteca (`gerador_templates/` + `composicao.py`):**
  - `src/cli/` fica em um pacote irmão de `src/gerador_templates/` (e não dentro dele), mantendo `gerador_templates/` como uma biblioteca pura e agnóstica de interface. `src/cli/app.py` usa `argparse` (stdlib), define as funções de feedback para o terminal (`print`) e repassa esses callbacks para `composicao.py`, que apenas conecta cada callback ao respectivo componente (`on_retentativa` → `OpenAILLMClient`, `on_progresso` → `GeradorTemplates`). Na integração futura com o renderizador de documentos em massa, uma interface unificada (CLI ou Web) poderá importar `gerador_templates` diretamente e descartar/substituir `src/cli/` e `cli.py` sem alterar a biblioteca.
- **Justificativa do uso de expressões regulares (`re`) no código:**
  - **Papel delimitado (determinismo, não semântica):** a compreensão semântica para identificar *quais* trechos do documento correspondem a *quais* colunas da planilha é responsabilidade exclusiva da LLM. As expressões regulares são usadas apenas na camada determinística para localizar e substituir esses trechos com precisão e para tokenizar tags de raciocínio na saída bruta do modelo.
  - **Substituição em passagem única sem cascata e com offsets precisos (`nucleo/regras_template.py` + `infra/documentos.py`):** uma abordagem ingênua com `str.replace()` em loop sofreria efeito cascata (um trecho curto alterando um placeholder recém-inserido ou parte de um trecho maior) e não forneceria os índices exatos (`match.start()`, `match.end()`) sobre o texto linearizado do parágrafo. Compilar todos os trechos (ordenados por comprimento decrescente e escapados com `re.escape`) em uma única regex (`compilar_padrao_mapeamento`) garante substituição em passagem única e fornece os offsets necessários para editar cirurgicamente múltiplos `runs` XML em `infra/documentos.py` preservando formatação, `<w:hyperlink>`, `<w:drawing>`, `<w:br>` e `<w:tab>`.
  - **Fronteiras de palavra e Unicode (`nucleo/regras_template.py`):** `montar_padrao_trecho` aplica *lookbehind* (`(?<!\w)`) e *lookahead* (`(?![\w\u0300-\u036f])`) negativos apenas quando a extremidade do trecho é caractere de palavra ou marca diacrítica (`M*`). Isso evita substituições parciais acidentais (ex.: `"5"` dentro de `"15"`, `"Ana"` dentro de `"Mariana"`, ou `"a"` antes de acento combinante em `NFD`) sem quebrar trechos delimitados por símbolos (ex.: `"5%"` ou `"[A+B]"`).
  - **Paridade entre validação e substituição (`nucleo/validador.py`):** o validador reutiliza exatamente `trecho_existe_no_texto` e `compilar_padrao_mapeamento` para assegurar que todo trecho aprovado será efetivamente encontrado na edição do `.docx` e para detectar trechos completamente sombreados/sobrepostos antes da gravação.
  - **Tokenização simples de `<think>` (`nucleo/validador.py`):** `_REGEX_TAG_THINK` (`r"</?think>"`, `re.IGNORECASE`) localiza aberturas e fechamentos independentemente de caixa, delegando o controle de aninhamento e blocos truncados a um contador explícito em Python em vez de regexes complexas.
  - **Segurança contra *backtracking* catastrófico (ReDoS):** todos os trechos dinâmicos passam por `re.escape` (tratados estritamente como literais, sem quantificadores aninhados) e `_REGEX_TAG_THINK` é um padrão fixo linear.
- **Evolução futura — núcleo 100% livre de I/O (hexagonal estrita):**
  - Atualmente, `validar_caminho_saida` em `nucleo/regras_template.py` realiza a única consulta ao sistema de arquivos dentro de `nucleo/` (`Path.is_dir()` e `resolve()`), garantindo *fail-fast* antes da leitura de arquivos e da chamada à LLM.
  - Em uma evolução futura (por exemplo, ao adicionar adaptadores em nuvem ou em memória), essa validação poderá ser movida para o protocolo `RepositorioDocumentos` (ex.: `validar_caminho_saida(caminho_entrada, caminho_saida) -> None`), implementado em `infra/documentos.py` e invocado no início de `GeradorTemplates.gerar(...)`, mantendo o *fail-fast* e tornando `nucleo/` estritamente livre de I/O.

---

## 7. Estratégia de Testes (3 Camadas) e Ritmo TDD

Os testes são organizados em três camadas com marcadores `pytest` e configurados em `pytest.ini` com `strict_markers = true` e `addopts = -m "not llm and not e2e" --random-order` para que o comando `pytest` padrão execute apenas a suíte **offline** (rápida, determinística e resistente a dependência de ordem). Também há filtro em `filterwarnings` para o aviso conhecido de duplicação de `docProps/core.xml` no `python-docx`/`docxtpl` em arquivos originados no LibreOffice (monitorado por um teste canário `xfail` em [`tests/integration/documentos/test_compatibilidade_docxtpl.py`](tests/integration/documentos/test_compatibilidade_docxtpl.py)). Testes que chamam a LLM real configurada no `.env` são disparados explicitamente com `pytest -m llm` ou `pytest -m e2e`.

| Camada | Localização | Marcador | Escopo |
| :--- | :--- | :--- | :--- |
| **Unitários** | `tests/unit/` | *(padrão — offline)* | `nucleo/` (`regras_template` em `test_regras_template.py`; `gerador` em `unit/gerador/` com fakes em memória de `RepositorioDocumentos`/`ExtratorMapeamento`/`ValidadorMapeamento`; `validador` em `unit/validador/` cobrindo limpeza, parse estrito e validação semântica; e `prompts` em `test_prompts.py` com `FakeLLMClient`), `infra/config.py` (`unit/config/`), validações e contrato de `infra/openai_client.py` (`test_openai_client.py`), contrato, configuração (`max_amostras`) e validação de aba ativa (`None`, `Chartsheet`, não tabular) de `infra/documentos.py` (`test_documentos.py`), `composicao.py` (`test_composicao.py`, cobrindo resolução de config, wiring, callbacks e ciclo de vida), e `src/cli/app.py` (`test_cli.py`, cobrindo `argparse`, saída no terminal e códigos de saída). |
| **Integração (offline)** | `tests/integration/` | *(padrão — offline)* | `infra/documentos.py` (`integration/documentos/`) com arquivos `.docx`/`.xlsx` reais + renderização `docxtpl` e fixtures reais (`bilhete_base.docx`, `dados_alunos.xlsx`, `docx_esperado.docx`), cobrindo ordem natural de leitura, múltiplos `runs` (formatação mista, runs vazios/adjacentes), `<w:hyperlink>`, preservação e substituição atravessando/iniciando em nós especiais (`<w:drawing>`/`<w:br>`/`<w:tab>`), chaves Jinja adjacentes, tabelas, células mescladas, subtabelas aninhadas, `data_only=True`, `Chartsheet`, planilhas sem tag `<dimension>`, gravação atômica, proteção contra sobrescrita e canário `xfail` do bug `docProps/core.xml`; integração `GeradorTemplates` + `ValidadorMapeamentoJSON` + `RepositorioDocumentosLocal` + `docxtpl` (`test_validador_documentos.py`); integração offline completa incluindo `prompts.py` (`test_gerador_integracao.py`); `infra/openai_client.py` (`test_openai_client_http.py`), `composicao.py` (`test_composicao_integracao.py`) e `cli.py` via `subprocess` (`test_cli_integracao.py`) contra servidor HTTP/HTTPS local mockado compartilhado em `tests/integration/conftest.py` (header `Bearer`, `temperature`, `reasoning_effort`, `verify_ssl`, `on_retentativa` em 5xx/408/429/timeout/conexão, truncamento `length`, falha imediata em 401/404/SSL, resposta vazia, retentativas de transporte + validação via `criar_gerador` e `close()`/`with`). |
| **Integração (LLM real)** | `tests/integration/` | `@pytest.mark.llm` | Smoke test do `OpenAILLMClient` e fluxo completo de `GeradorTemplates` com `obter_cenarios_fixture` / `cenarios_fixture` (`test_llm_real.py`, usando `reasoning_effort` configurado ou `"none"`), validando o template gerado e a renderização `docxtpl` contra a LLM real do `.env`. |
| **E2E (Aceitação)** | `tests/e2e/test_happy_path.py` | `@pytest.mark.e2e` | Executa `cli.py` via `subprocess` contra a LLM real do `.env`, valida mensagens do terminal, compara o template gerado com `docx_esperado.docx`, verifica ausência dos dados originais e renderiza a 1ª linha da planilha com `docxtpl`. |

> **Nota sobre LangTest:** Como nesta iteração a LLM apenas extrai o JSON de mapeamento (sem reescrever o texto original), o tom e o sentido do bilhete ficam preservados por construção e os testes de prompt são validados deterministicamente sobre o JSON. Avaliações de robustez/perturbação com ferramentas como **LangTest** ficam previstas para iterações futuras, quando o sistema passar a gerar texto ou regras condicionais Jinja.

### Ritmo de Implementação (Inside-out com TDD a partir do núcleo)

A construção segue **de dentro para fora (*inside-out*)**, começando pelas regras de negócio e orquestração em `nucleo/` (sempre com testes antes do código). Além da base do projeto (`pytest.ini`, dependências, `test_happy_path.py` em vermelho e `tests/integration/test_llm_real.py`), o andamento dos módulos está no seguinte estado:

1. **Contratos e exceções do núcleo (`nucleo/erros.py`, `nucleo/contratos.py`) — *concluído*:** `GeradorTemplatesError`, `DocumentoError`, `ValidacaoMapeamentoError`, `ConfiguracaoError`, `LLMError`, `EtapaGeracao`, `DadosPlanilha`, `ResultadoGeracao` e os `Protocol`s (`LLMClient`, `RepositorioDocumentos`, `ExtratorMapeamento`, `ValidadorMapeamento`).
2. **Regras compartilhadas do núcleo (`nucleo/regras_template.py`) — *concluído*:** extração das regras de validação de colunas Jinja, formatação de placeholders, fronteiras de palavra/Unicode `NFD`, substituição textual pura e `validar_caminho_saida` (`tests/unit/test_regras_template.py`).
3. **Orquestrador de domínio (`nucleo/gerador.py`) — *concluído*:** TDD de `GeradorTemplates` em `tests/unit/gerador/` usando fakes em memória dos três contratos, além da suíte de integração offline completa (`tests/integration/test_gerador_integracao.py`).
4. **Especialistas do núcleo (`nucleo/validador.py`, `nucleo/prompts.py` e `nucleo/_validacao_entrada.py`) — *concluído*:**
   - `nucleo/validador.py` — *concluído* (unitários em `tests/unit/validador/` + integração real em `tests/integration/test_validador_documentos.py`);
   - `nucleo/prompts.py` — *concluído* (`SYSTEM_PROMPT`, `montar_user_prompt` e `ExtratorMapeamentoLLM` com unitários em `tests/unit/test_prompts.py`, integração offline em `tests/integration/test_gerador_integracao.py` e integração real `@pytest.mark.llm` em `tests/integration/test_llm_real.py`);
   - `nucleo/_validacao_entrada.py` — *concluído* (validações compartilhadas de `texto_base` e `colunas`).
5. **Adaptadores de infraestrutura (`infra/config.py`, `infra/openai_client.py`, `infra/documentos.py` e `infra/_validacao_llm.py`) — *concluído*:**
   - `infra/config.py` — *concluído* (`tests/unit/config/`);
   - `infra/openai_client.py` — *concluído* (`tests/unit/test_openai_client.py` e `tests/integration/test_openai_client_http.py`);
   - `infra/documentos.py` — *concluído* (`tests/unit/test_documentos.py` e `tests/integration/documentos/`);
   - `infra/_validacao_llm.py` — *concluído* (validações compartilhadas de `base_url`, `api_key` e `reasoning_effort`).
6. **Composição (`composicao.py`) e camada de entrega (`src/cli/app.py`, `cli.py`) — *concluído*:**
   - `composicao.py` — *concluído*: expõe `criar_gerador(...)` como *context manager* conectando `ConfiguracaoLLM`, adaptadores de `infra/` e núcleo (`on_retentativa` no `OpenAILLMClient`, `on_progresso` no `GeradorTemplates`, encerramento com `with`/`close()`), com unitários (`tests/unit/test_composicao.py`) e integração offline (`tests/integration/test_composicao_integracao.py`);
   - `src/cli/app.py` e `cli.py` — *concluído*: CLI `gerar-template` com `argparse`, callbacks no terminal e tradução de erros para exit code, cobertos por unitários (`tests/unit/test_cli.py`) e integração offline via subprocesso (`tests/integration/test_cli_integracao.py`); a execução de `pytest -m llm` e `pytest -m e2e` requer apenas um provedor de LLM acessível na rede configurada no `.env`.
