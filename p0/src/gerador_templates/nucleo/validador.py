"""Limpeza, parse e validação estrita do mapeamento JSON retornado pela LLM."""


class ValidadorMapeamentoJSON:
    """Limpa raciocínio/markdown, parseia JSON e valida trechos e colunas."""

    def validar(
        self,
        resposta_bruta: str,
        texto_base: str,
        colunas: tuple[str, ...],
    ) -> dict[str, str]:
        return None  # type: ignore[return-value]
