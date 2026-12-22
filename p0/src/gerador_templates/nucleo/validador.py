"""Limpeza, parse e validação estrita do mapeamento JSON retornado pela LLM."""

import json
import re
import unicodedata

from gerador_templates.nucleo.erros import ValidacaoMapeamentoError

_REGEX_CARACTERE_PALAVRA = re.compile(r"\w")
_REGEX_TAG_THINK = re.compile(r"</?think>", flags=re.IGNORECASE)


def _validar_colunas_entrada(colunas: object) -> None:
    """Garante que `colunas` é uma tupla não vazia de nomes válidos sem espaços nas bordas."""
    if not isinstance(colunas, tuple):
        raise TypeError("colunas deve ser uma tupla de strings.")
    if not colunas:
        raise ValueError("colunas não pode ser vazia.")
    for coluna in colunas:
        if not isinstance(coluna, str):
            raise TypeError("Todos os elementos de colunas devem ser strings.")
        if not coluna or coluna != coluna.strip():
            raise ValueError(
                "colunas não pode conter nomes vazios ou com espaços nas extremidades."
            )


def _validar_argumentos(
    resposta_bruta: object,
    texto_base: object,
    colunas: object,
) -> None:
    """Valida as pré-condições dos argumentos recebidos por `validar` (fail-fast)."""
    if not isinstance(resposta_bruta, str):
        raise TypeError("resposta_bruta deve ser uma string.")
    if not isinstance(texto_base, str):
        raise TypeError("texto_base deve ser uma string.")
    if not texto_base.strip():
        raise ValueError("texto_base não pode ser vazio.")
    _validar_colunas_entrada(colunas)


def _remover_bloco_raciocinio(resposta: str) -> str:
    """Remove blocos `<think>...</think>` preservando apenas o conteúdo posterior/externo.

    Percorre todas as tags `<think>` e `</think>` controlando a profundidade de
    aninhamento:
    - Ao abrir `<think>` no nível zero, preserva o trecho anterior e inicia descarte.
    - Ao fechar `</think>` voltando ao nível zero, retoma a coleta a partir dali.
    - Se `</think>` surgir sem abertura (prefill do servidor), descarta tudo antes dela.
    - Se restar profundidade > 0 ao final, rejeita por bloco truncado.
    """
    profundidade = 0
    partes_externas: list[str] = []
    cursor = 0

    for tag in _REGEX_TAG_THINK.finditer(resposta):
        eh_abertura = tag.group(0).lower() == "<think>"
        if eh_abertura:
            if profundidade == 0:
                partes_externas.append(resposta[cursor : tag.start()])
            profundidade += 1
        elif profundidade > 0:
            profundidade -= 1
            if profundidade == 0:
                cursor = tag.end()
        else:
            # Tag `</think>` órfã: tudo antes dela pertence ao raciocínio inicial.
            partes_externas.clear()
            cursor = tag.end()

    if profundidade > 0:
        raise ValidacaoMapeamentoError(
            "Bloco <think> não foi fechado antes do JSON na resposta da LLM."
        )
    partes_externas.append(resposta[cursor:])
    return "".join(partes_externas)


def _validar_restante_pos_cerca(restante: str) -> None:
    """Garante que não existam blocos Markdown extras ou cercas soltas após o fechamento."""
    qtd_cercas = restante.count("```")
    if qtd_cercas == 1:
        raise ValidacaoMapeamentoError(
            "Cerca Markdown não fechada na resposta JSON da LLM."
        )
    if qtd_cercas >= 2:
        raise ValidacaoMapeamentoError(
            "Múltiplos blocos Markdown encontrados; envie apenas um objeto JSON."
        )


def _separar_linguagem_e_conteudo(bloco: str) -> tuple[str, str]:
    """Separa o identificador de linguagem (se houver) do corpo de uma cerca Markdown."""
    bloco_limpo = bloco.strip()
    if not bloco_limpo or bloco_limpo.startswith("{"):
        return "", bloco_limpo

    primeira_linha, tem_quebra, restante_linhas = bloco_limpo.partition("\n")
    if "{" in primeira_linha:
        linguagem, _, restante = bloco_limpo.partition("{")
        return linguagem.strip().lower(), ("{" + restante).strip()

    if tem_quebra:
        return primeira_linha.strip().lower(), restante_linhas.strip()

    partes = bloco_limpo.split(None, 1)
    if len(partes) == 2:
        return partes[0].lower(), partes[1].strip()
    return bloco_limpo.lower(), ""


def _eh_bloco_json_valido(trecho_bloco: str) -> bool:
    _, conteudo = _separar_linguagem_e_conteudo(trecho_bloco)
    if not conteudo:
        return False
    try:
        json.loads(conteudo)
    except json.JSONDecodeError:
        return False
    return True


def _extrair_bloco_markdown(texto: str) -> str:
    """Extrai o payload JSON removendo cercas Markdown (` ```json ... ``` `) quando presentes.

    Se o texto já for um objeto JSON completo (`{...}`), retorna diretamente para
    evitar confundir crases triplas literais dentro de strings JSON com uma cerca.
    Caso contrário, localiza a única cerca válida (sem linguagem ou `json`).
    """
    texto_limpo = texto.strip()
    if texto_limpo.startswith("{") and texto_limpo.endswith("}"):
        return texto_limpo

    inicio = texto_limpo.find("```")
    if inicio == -1:
        return texto_limpo

    fechamento = texto_limpo.find("```", inicio + 3)
    if fechamento == -1:
        raise ValidacaoMapeamentoError(
            "Cerca Markdown não fechada na resposta JSON da LLM."
        )

    if "```" in texto_limpo[fechamento + 3 :] and not _eh_bloco_json_valido(
        texto_limpo[inicio + 3 : fechamento]
    ):
        ultimo_fechamento = texto_limpo.rfind("```")
        if ultimo_fechamento > fechamento:
            fechamento = ultimo_fechamento

    _validar_restante_pos_cerca(texto_limpo[fechamento + 3 :])
    linguagem, conteudo = _separar_linguagem_e_conteudo(
        texto_limpo[inicio + 3 : fechamento]
    )
    if linguagem not in {"", "json"}:
        raise ValidacaoMapeamentoError(
            f"Bloco Markdown inválido ('{linguagem}'); envie um objeto JSON."
        )
    return conteudo


def _extrair_conteudo_json(resposta_bruta: str) -> str:
    """Executa o pipeline de limpeza (`<think>` -> cerca Markdown) e rejeita saída vazia."""
    texto_limpo = _remover_bloco_raciocinio(resposta_bruta)
    conteudo = _extrair_bloco_markdown(texto_limpo)
    if not conteudo:
        raise ValidacaoMapeamentoError(
            "A resposta da LLM está vazia; envie um objeto JSON válido."
        )
    return conteudo


def _construir_dict_sem_duplicatas(pares: list[tuple[str, object]]) -> dict[str, object]:
    """Hook de `json.loads` que impede sobrescrita silenciosa de chaves repetidas."""
    resultado: dict[str, object] = {}
    for chave, valor in pares:
        if chave in resultado:
            raise ValidacaoMapeamentoError(f"Chave duplicada no JSON: '{chave}'.")
        resultado[chave] = valor
    return resultado


def _rejeitar_constante_nao_json(constante: str) -> object:
    """Rejeita constantes não padrão aceitas pelo `json` do Python (`NaN`, `Infinity`)."""
    raise ValidacaoMapeamentoError(
        f"Constante JSON não suportada ('{constante}'); envie um objeto JSON válido."
    )


def _parsear_objeto_json(conteudo_json: str) -> dict[str, object]:
    """Faz o parse estrito do texto JSON e exige um objeto não vazio na raiz."""
    try:
        dados = json.loads(
            conteudo_json,
            object_pairs_hook=_construir_dict_sem_duplicatas,
            parse_constant=_rejeitar_constante_nao_json,
        )
    except json.JSONDecodeError as exc:
        raise ValidacaoMapeamentoError(
            f"Resposta da LLM não contém um JSON válido: {exc.msg}."
        ) from exc

    if not isinstance(dados, dict):
        raise ValidacaoMapeamentoError(
            "A resposta JSON deve ser um objeto mapeando trechos para colunas."
        )
    if not dados:
        raise ValidacaoMapeamentoError(
            "O mapeamento está vazio; informe ao menos um trecho e coluna."
        )
    return dados


def _validar_formato_trecho(trecho: str) -> None:
    """Valida que o trecho não é vazio e não contém quebras de linha entre parágrafos."""
    if not trecho.strip():
        raise ValidacaoMapeamentoError(
            "O mapeamento JSON não pode conter trechos vazios ou apenas espaços."
        )
    if "\n" in trecho or "\r" in trecho:
        raise ValidacaoMapeamentoError(
            f"Trecho '{trecho}' contém quebra de linha e não pode atravessar parágrafos."
        )


def _validar_coluna(
    coluna_bruta: object,
    trecho: str,
    colunas_validas: set[str],
    colunas_disponiveis: str,
) -> str:
    """Valida e normaliza (`strip`) o nome da coluna contra o cabeçalho da planilha."""
    if not isinstance(coluna_bruta, str):
        raise ValidacaoMapeamentoError(
            f"O valor da coluna para o trecho '{trecho}' deve ser uma string."
        )
    coluna = coluna_bruta.strip()
    if not coluna:
        raise ValidacaoMapeamentoError(
            f"O nome da coluna para o trecho '{trecho}' não pode ser vazio."
        )
    if coluna not in colunas_validas:
        raise ValidacaoMapeamentoError(
            f"Coluna '{coluna}' inexistente na planilha. "
            f"Colunas disponíveis: {colunas_disponiveis}."
        )
    return coluna


def _montar_padrao_trecho(trecho: str) -> str:
    """Constrói a subexpressão regex literal para `trecho` com fronteiras `(?<!\\w)`/`(?!\\w)`."""
    trecho_nfc = unicodedata.normalize("NFC", trecho)
    prefixo = r"(?<!\w)" if _REGEX_CARACTERE_PALAVRA.fullmatch(trecho_nfc[0]) else ""
    sufixo = r"(?!\w)" if _REGEX_CARACTERE_PALAVRA.fullmatch(trecho_nfc[-1]) else ""
    return f"{prefixo}{re.escape(trecho_nfc)}{sufixo}"


def _trecho_existe_no_texto(trecho: str, texto_base: str) -> bool:
    """Verifica se `trecho` ocorre em `texto_base` respeitando fronteiras de palavra.

    Aplica `(?<!\\w)` e `(?!\\w)` exatamente nas pontas que forem caracteres de palavra,
    mantendo simetria com a substituição determinística de `infra/documentos.py`.
    """
    if not trecho:
        return False
    texto_nfc = unicodedata.normalize("NFC", texto_base)
    padrao = re.compile(_montar_padrao_trecho(trecho))
    return padrao.search(texto_nfc) is not None


def _validar_trechos_nao_sombreados(mapeamento: dict[str, str], texto_base: str) -> None:
    """Garante que nenhum trecho do mapeamento seja completamente sombreado na passagem única.

    Simula a mesma regex combinada (ordenada por comprimento decrescente) usada
    em `infra/documentos.py` e rejeita trechos que nunca chegam a casar por
    estarem contidos ou sobrepostos por outro trecho vencedor.
    """
    if len(mapeamento) <= 1:
        return

    texto_nfc = unicodedata.normalize("NFC", texto_base)

    partes = [
        _montar_padrao_trecho(trecho)
        for trecho in sorted(mapeamento.keys(), key=len, reverse=True)
    ]
    padrao_combinado = re.compile("|".join(partes))
    trechos_casados_nfc = {match.group(0) for match in padrao_combinado.finditer(texto_nfc)}
    trechos_sombreados = [
        trecho
        for trecho in mapeamento
        if unicodedata.normalize("NFC", trecho) not in trechos_casados_nfc
    ]
    if trechos_sombreados:
        sombreados_fmt = ", ".join(f"'{trecho}'" for trecho in trechos_sombreados)
        raise ValidacaoMapeamentoError(
            f"Trecho(s) {sombreados_fmt} sombreado(s) ou sobreposto(s) por outro trecho do "
            "mapeamento e não podem ser substituídos."
        )


class ValidadorMapeamentoJSON:
    """Limpa raciocínio/markdown, parseia JSON e valida trechos e colunas."""

    def validar(
        self,
        resposta_bruta: str,
        texto_base: str,
        colunas: tuple[str, ...],
    ) -> dict[str, str]:
        _validar_argumentos(resposta_bruta, texto_base, colunas)
        conteudo_json = _extrair_conteudo_json(resposta_bruta)
        dados = _parsear_objeto_json(conteudo_json)

        colunas_validas = set(colunas)
        colunas_disponiveis = ", ".join(colunas)
        mapeamento: dict[str, str] = {}

        for trecho, coluna_bruta in dados.items():
            _validar_formato_trecho(trecho)
            coluna = _validar_coluna(
                coluna_bruta,
                trecho,
                colunas_validas,
                colunas_disponiveis,
            )
            if not _trecho_existe_no_texto(trecho, texto_base):
                raise ValidacaoMapeamentoError(
                    f"Trecho '{trecho}' não encontrado no texto base."
                )
            mapeamento[trecho] = coluna

        _validar_trechos_nao_sombreados(mapeamento, texto_base)
        return mapeamento
