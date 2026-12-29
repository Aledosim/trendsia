"""Validações compartilhadas de `texto_base` e `colunas` no pacote `nucleo`."""


def validar_texto_base(texto_base: object) -> str:
    """Valida que `texto_base` é uma string não vazia."""
    if not isinstance(texto_base, str):
        raise TypeError("texto_base deve ser uma string.")
    if not texto_base.strip():
        raise ValueError("texto_base não pode ser vazio.")
    return texto_base


def validar_colunas_entrada(
    colunas: object,
    *,
    exigir_unicas: bool = False,
) -> tuple[str, ...]:
    """Valida que `colunas` é uma tupla não vazia de nomes válidos sem espaços nas bordas."""
    if not isinstance(colunas, tuple):
        raise TypeError("colunas deve ser uma tupla de strings.")
    if not colunas:
        raise ValueError("colunas não pode ser vazia.")

    vistas: set[str] = set()
    for coluna in colunas:
        if not isinstance(coluna, str):
            raise TypeError("Todos os elementos de colunas devem ser strings.")
        if not coluna or coluna != coluna.strip():
            raise ValueError(
                "colunas não pode conter nomes vazios ou com espaços nas extremidades."
            )
        if exigir_unicas:
            if coluna in vistas:
                raise ValueError(f"colunas não pode conter nomes duplicados: '{coluna}'.")
            vistas.add(coluna)
    return colunas
