# Gerador Inteligente de Templates DOCX (P0)

Este projeto contém a entrega do período P0 para o curso Trends IA. O projeto é um gerador de
templates para a produção de documentos em lote que utiliza Inteligência Artificial (detalhes técnicos em
[`arquitetura.md`](arquitetura.md)).

## Problema Escolhido

A criação em lote de documentos (mala direta, convites, faturas, notificações, etc.) frequentemente
esbarra nas limitações de ferramentas tradicionais, como o recurso *[mail merge][mail_merge]* do
Microsoft Word. Ferramentas padrão têm dificuldade em lidar com concordância gramatical dinâmica
(evitando os incômodos "Prezado aluno(a)" ou "a(s) pendência(s)") e com regras de negócio complexas.

A biblioteca `python-docx-template` resolve essa limitação ao unir o Microsoft Word à linguagem de
templates Jinja, permitindo a criação de documentos muito mais exclusivos e adaptados (ex: inserir um
parágrafo de desconto apenas se o cliente atender a determinados requisitos). O grande gargalo, no
entanto, é a barreira técnica: a sintaxe do Jinja não é acessível para leigos. O problema central do
projeto é **como permitir que usuários sem conhecimento em programação utilizem o poder do Jinja e do
`python-docx-template` por meio de uma interface simples.**

A visão mais ampla do produto prevê gerar templates a partir de documentos existentes, bases de dados e
instruções em linguagem natural por meio de uma interface gráfica. **Nesta entrega inicial (P0)**, o
escopo está focado na base determinística e na CLI para substituição simples de campos a partir de um
`.docx` de exemplo e uma planilha `.xlsx`.

## Usuário e Público-Alvo

Profissionais administrativos, secretarias de escolas/universidades, departamentos de Recursos Humanos,
escritórios de advocacia e equipes de cobrança ou vendas. Em suma, **qualquer pessoa que precise
automatizar a geração de documentos em lote com alta personalização**, mas que não possui conhecimento
técnico para escrever códigos e regras condicionais em Jinja (representada na estória de aceitação pela
**persona Ana**, uma secretária escolar sem perfil de programação).

## Justificativa para Utilizar um LLM

Pode-se pensar em utilizar o LLM para escrever e gerar todos os documentos finais de uma vez.
Contudo, essa abordagem apresenta falhas críticas:

1. **Risco de Alucinação:** O modelo baseia-se em escolhas estatísticas, o que exigiria revisão humana
manual em *cada documento gerado* para garantir que dados de faturamento, nomes ou cobranças não foram
inventados ou alterados.
2. **Custo Computacional e Financeiro:** Gerar milhares de documentos inteiros usando prompts seria
extremamente lento e custoso.

A melhor solução arquitetural é **usar o LLM exclusivamente para gerar o template Jinja**
sem reescrever o documento original. Uma vez que o template correto é gerado, a renderização dos milhares
de documentos finais fica a cargo do `python-docx-template` de forma estritamente determinística, rápida,
barata e sem margem para alucinações estatísticas nos dados. Modelos preditivos tradicionais ou outras
IAs não são adequados aqui pois não possuem a capacidade de generalização e compreensão semântica
necessárias para identificar campos variáveis em texto livre sob demanda.

## Funcionamento da Solução

No fluxo implementado para o P0 (veja o detalhamento em [`arquitetura.md`](arquitetura.md)):

1. A aplicação lê o texto de um documento `.docx` base e os cabeçalhos/linhas de amostra de uma planilha `.xlsx`.
2. A LLM atua apenas como extratora de mapeamento, retornando um JSON `{"trecho exato": "Nome_Coluna"}`
   (com validação estrita e retentativa automática caso algum trecho ou coluna seja inválido).
3. O código Python substitui os trechos exatos no `.docx` original de forma determinística por placeholders
   `{{ Nome_Coluna }}`, preservando formatação e estrutura do Word e gerando um template pronto para
   renderização em lote via `python-docx-template`.

Nas próximas iterações, o projeto evoluirá para suportar instruções em linguagem natural (regras
condicionais) e uma interface gráfica sobre essa mesma base.

## Limites do Projeto

Nesta etapa inicial (P0), delimitamos que:

- A ferramenta atua na camada de transformação de texto para placeholders simples. Não resolverá formatações
visuais altamente complexas que não possam ser ancoradas no template base do Word.
- A acurácia do template Jinja gerado dependerá da clareza e da correspondência entre os dados presentes no
documento `.docx` de exemplo e os cabeçalhos/amostras da planilha `.xlsx` (instruções em linguagem natural
para regras de negócio condicionais ficam para iterações futuras).
- O processamento em lote é restrito a arquivos `.docx` suportados pela biblioteca `python-docx` e planilhas
`.xlsx`. Conversões nativas para outros formatos (como PDF ou CSV) estão além do escopo inicial deste MVP.

---

## Instalação

Com Python 3.13+ disponível, crie e ative um ambiente virtual na raiz do projeto e instale as
dependências:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Para executar a suíte de testes automatizados (incluindo testes que validam a renderização do template
gerado com `docxtpl`), instale também as dependências de desenvolvimento:

```bash
pip install -r requirements-dev.txt
```

*(Nota: em produção, a aplicação gera o arquivo de template `.docx` usando `python-docx`; o pacote
`docxtpl` (`python-docx-template`) é usado na suíte de desenvolvimento para testar a renderização final e
por quem for renderizar os lotes a partir do template gerado.)*

## Configuração do Acesso ao LLM e Indicação dos Testes

### Gateway para a LLM Institucional (`llm-proxy`)

A LLM institucional (`https://llm-internal.softex:9001`) é acessível apenas a partir da rede interna
de containers hospedados em `https://devel-llm.eastus.cloudapp.azure.com`. Para permitir que a
aplicação local se comunique com ela usando uma API compatível com o padrão OpenAI, o diretório
`llm-proxy/` fornece um container leve baseado em Nginx (`nginx:stable-alpine`).

#### Build, testes automatizados e empacotamento

Execute o script único abaixo (requer `bash`, daemon do `docker` em execução, `openssl`, `awk`, `cut`, `du`
e `pytest` no `.venv` ou no `PATH`):

```bash
./llm-proxy/build.sh
```

O script realiza quatro etapas automaticamente:
1. Faz o build da imagem `llm-proxy:latest`.
2. Executa os testes automatizados locais (recusa de inicialização sem `PROXY_API_KEY` ou com caracteres
inválidos, validação do token `Bearer`, proxy HTTPS para certificado autoassinado, rota `/health`, resposta
`404` para rotas desconhecidas e gravação de logs em JSON sem vazamento de credenciais em `/persistent/logs`).
3. Salva a imagem em `llm-proxy/dist/llm-proxy.tar` via `docker save`.
4. Gera uma `PROXY_API_KEY` aleatória segura e exibe na tela a porta e o bloco de variáveis de
ambiente (`VARIAVEL=valor`, uma por linha) prontos para copiar e colar na interface web do servidor
institucional, além dos comandos `curl` de verificação.

#### Variáveis de ambiente do container `llm-proxy`

| Variável | Padrão | Obrigatória | Descrição |
| :--- | :--- | :---: | :--- |
| `PROXY_API_KEY` | *(gerada pelo `build.sh`)* | **Sim** | Token exigido no header `Authorization: Bearer <PROXY_API_KEY>` em `/v1/*` (não pode conter espaços, aspas `"` nem barra invertida `\`) |
| `PORT` | `8080` | Não | Porta interna do Nginx (deve coincidir com o campo de porta na interface web) |
| `UPSTREAM_URL` | `https://llm-internal.softex:9001` | Não | Endereço interno da LLM institucional |
| `UPSTREAM_API_KEY` | `anything` *(via `entrypoint.sh`)* | Não | Token repassado ao servidor interno no header `Authorization` |
| `PROXY_TIMEOUT` | `300s` | Não | Tempo limite de leitura e envio para a LLM |
| `LOG_DIR` | `/persistent/logs` | Não | Diretório onde `access.log` (JSON Lines) e `error.log` são persistidos |
| `CLIENT_MAX_BODY_SIZE` | `20m` | Não | Tamanho máximo permitido para o corpo das requisições |

#### Rotas expostas pelo container

- `/health` (consultada normalmente via `GET /health`) — retorna `{"status":"ok"}` (`200 OK`) sem exigir autenticação, útil para validar a porta pública dinâmica atribuída ao container (no Nginx, a rota responde `200` para qualquer método HTTP).
- `/v1/*` — exige `Authorization: Bearer <PROXY_API_KEY>` e encaminha as chamadas para `${UPSTREAM_URL}/v1/*`.

> **Aviso de segurança:** O acesso ao container institucional via
> `http://devel-llm.eastus.cloudapp.azure.com:<PORTA>/v1` utiliza HTTP em texto claro. Tanto o token
> `LLM_API_KEY` quanto o conteúdo dos documentos enviados (`.docx` e amostras `.xlsx`) trafegam sem
> criptografia TLS até o proxy — evite enviar dados pessoais reais ou documentos sigilosos e não reutilize
> tokens sensíveis. Além disso, o `llm-proxy` não aplica *rate limiting* nem rotação automática de logs em
> `/persistent/logs`.

### Configuração da Aplicação (`.env`)

A aplicação lê as credenciais e parâmetros de acesso à LLM a partir de um arquivo `.env` na raiz do
projeto (codificado em UTF-8) ou diretamente de variáveis de ambiente do sistema — **variáveis definidas
no ambiente sempre têm precedência sobre o arquivo `.env`**.

Para começar, copie o arquivo de exemplo:

```bash
cp .env.example .env
```

#### Variáveis suportadas (`infra/config.py`)

| Variável | Padrão | Obrigatória | Descrição |
| :--- | :--- | :---: | :--- |
| `LLM_API_KEY` | — | **Sim** | Chave de autenticação enviada ao provedor (`PROXY_API_KEY` no caso do `llm-proxy`, ou qualquer valor não vazio para Ollama local). Deve conter apenas caracteres ASCII e nenhuma quebra de linha (`\r`/`\n`) |
| `LLM_PROXY_PORT` | — | Condicional | Porta pública (`1`..`65535`) atribuída ao container `llm-proxy`. Quando `LLM_BASE_URL` não é definida na mesma fonte, compõe automaticamente `http://devel-llm.eastus.cloudapp.azure.com:<LLM_PROXY_PORT>/v1` |
| `LLM_BASE_URL` | *(composta via `LLM_PROXY_PORT`)* | Condicional | URL base (`http://` ou `https://`, sem `?`, `#`, espaços ou caracteres de controle) da API compatível com OpenAI. Tem precedência sobre `LLM_PROXY_PORT` dentro da mesma fonte (`.env` ou ambiente; variáveis de ambiente sempre sobrescrevem o `.env`) e gera erro se declarada vazia |
| `LLM_MODEL` | `qwen3.5:9b-q4_K_M` | Não | Identificador do modelo utilizado nas chamadas de chat/completions (se vazia, assume o padrão) |
| `LLM_TIMEOUT` | `300` | Não | Tempo limite por requisição em segundos (número finito positivo; se vazia, assume o padrão) |
| `LLM_VERIFY_SSL` | `true` | Não | Verifica certificados TLS/HTTPS (`true`/`1`/`yes`/`sim`/`s`/`y` ou `false`/`0`/`no`/`nao`/`não`/`n`; se vazia, assume `true`) |
| `LLM_REASONING_EFFORT` | *(não enviado)* | Não | Nível de raciocínio opcional enviado ao provedor (ex.: `none`, `low`, `medium`, `high`) |

#### Exemplo 1 — Uso com a LLM Institucional (`llm-proxy`)

Com os valores padrão voltados ao ambiente institucional, basta informar a chave gerada pelo
`./llm-proxy/build.sh` e a porta pública do container (com `LLM_REASONING_EFFORT=none` para evitar
que o modelo `qwen3.5:9b-q4_K_M` gaste o orçamento de tokens em blocos `<think>`):

```dotenv
LLM_API_KEY=sk-proxy-sua-chave-gerada
LLM_PROXY_PORT=31245
LLM_REASONING_EFFORT=none
```

#### Exemplo 2 — Uso com LLM local (Ollama) ou outro provedor OpenAI-compatível

Defina `LLM_BASE_URL` explicitamente (e ajuste `LLM_MODEL` caso utilize outro modelo):

```dotenv
LLM_BASE_URL=http://localhost:11434/v1
LLM_API_KEY=ollama
LLM_MODEL=qwen3.5:9b-q4_K_M
```

*(O arquivo `.env` suporta interpolação `${VAR}` no estilo `python-dotenv` de forma isolada, sem
mutar o `os.environ` global do processo.)*

## Exemplos de Entrada e Saída

Nesta iteração, a ferramenta identifica os dados variáveis do documento base a partir das colunas
e amostras da planilha e aplica as substituições de forma determinística, gerando o template
pronto para o `python-docx-template`:

- **Documento base (`.docx`):**
  > `Prezada Maria Silva, informamos que o aluno João Silva possui 5 faltas na disciplina de Matemática.`
- **Planilha (`.xlsx`):**
  - Colunas: `Nome_Aluno`, `Nome_Responsavel`, `Faltas`, `Disciplina` (com linhas de exemplo).
- **Template gerado (`.docx`):**
  > `Prezada {{ Nome_Responsavel }}, informamos que o aluno {{ Nome_Aluno }} possui {{ Faltas }} faltas na disciplina de {{ Disciplina }}.`

## Execução dos Testes

Com o ambiente virtual ativado e as dependências de desenvolvimento instaladas
(`pip install -r requirements-dev.txt`):

```bash
# Suíte padrão offline (unitários em tests/unit/ e integração sem rede em tests/integration/)
pytest

# Testes de integração contra a LLM real configurada no .env
pytest -m llm -v

# Teste ponta a ponta (aceitação) executando a CLI contra a LLM real
pytest -m e2e -v
```

A execução padrão do `pytest` (configurada em `pytest.ini`) desabilita os marcadores `llm` e
`e2e` e ativa `--random-order` para detectar dependências ocultas de ordem entre testes. A suíte
offline cobre regras compartilhadas de template, montagem de prompts (`ExtratorMapeamentoLLM`),
orquestração (`GeradorTemplates`), validador estrito de JSON (`ValidadorMapeamentoJSON`), leitura de
`.env`, cliente HTTP mockado, manipulação de arquivos `.docx`/`.xlsx` com renderização via `docxtpl`,
composição da aplicação (`criar_gerador`) e interface de terminal (`src/cli/app.py` e `cli.py`).

## Limitações Conhecidas (Técnicas)

Nesta iteração inicial do projeto, aplicam-se as seguintes limitações conhecidas:

- **Escopo de substituição simples de campos:** neste primeiro momento, o fluxo principal está
deliberadamente limitado à substituição direta de campos da planilha no documento base, sem regras
condicionais ou instruções adicionais em linguagem natural.
- **Nomes de colunas restritos a identificadores ASCII compatíveis com Jinja:** nesta primeira
iteração, os nomes das colunas da planilha de entrada (`.xlsx`) devem ser identificadores ASCII
válidos em Python/Jinja — sem acentos ou caracteres Unicode especiais, sem espaços em branco,
pontuação ou hífen, sem iniciar por dígito, sem duplicatas e sem usar palavras reservadas do Python
ou do Jinja (`true`, `false`, `none`, `self`). Por exemplo, usar `Nome_Responsavel` em vez de
`Responsável`, `Nome do Responsavel` ou `Nome-Responsavel`. O suporte a nomes de colunas Unicode
(com acentuação e normalização `NFC`) está previsto para iterações futuras.
- **Interface de linha de comando (CLI) para persona leiga:** por se tratar de um projeto de estudo
em fase inicial, a ferramenta é operada via linha de comando (CLI), embora a usuária-alvo (representada
pela persona Ana, secretária escolar sem experiência em programação ou terminal) não tenha perfil técnico.
Uma interface gráfica está prevista para etapas futuras.
- **Preservação de formatação do Word:** a substituição atual cobre o corpo do documento na ordem natural
de leitura — parágrafos (inclusive divididos em múltiplos `runs`, herdando a formatação do run inicial),
`<w:hyperlink>`, elementos especiais no run (`<w:drawing>`, `<w:br>`, `<w:tab>`) e tabelas (incluindo
células mescladas e subtabelas aninhadas). Ficam fora de escopo nesta etapa cabeçalhos, rodapés, notas
de rodapé/fim, comentários, caixas de texto, trechos atravessando quebras de parágrafo e formatações
visuais complexas — itens previstos para uma iteração dedicada.
- **Tempo de execução e latência (SLA):** há *timeouts* configuráveis para requisições HTTP (`LLM_TIMEOUT`
e `PROXY_TIMEOUT`), mas não há garantia nem validação de tempo máximo total de resposta ou metas de
desempenho nesta iteração; critérios de latência e performance serão tratados futuramente.

---

## Execução

Com o ambiente virtual ativado e o arquivo `.env` configurado (a partir do diretório `p0/`):

```bash
python3 cli.py gerar-template caminho/documento_base.docx caminho/planilha.xlsx --saida caminho/template_gerado.docx
```

Também é possível usar a opção curta `-o` no lugar de `--saida` e consultar a ajuda integrada:

```bash
python3 cli.py --help
python3 cli.py gerar-template --help
python3 cli.py gerar-template tests/fixtures/bilhete_base.docx tests/fixtures/dados_alunos.xlsx -o template.docx
```

Durante a execução, o terminal exibe o progresso de leitura, análise na LLM, resumo dos campos
mapeados e caminho final salvo (`stdout`), além de eventuais avisos de retentativa ou mensagens de
erro amigáveis (`stderr`).

Códigos de saída:
- `0`: template gerado com sucesso.
- `1`: erro de configuração, arquivo de entrada/saída, comunicação com a LLM ou validação do mapeamento.
- `2`: erro de sintaxe ou argumentos obrigatórios ausentes na linha de comando.
- `130`: execução interrompida pelo usuário (`Ctrl+C`).

## Link para o Vídeo

*(A ser gravado na entrega final)*

[mail_merge]: https://support.microsoft.com/pt-br/word/use-mail-merge-for-bulk-email-letters-labels-and-envelopes
