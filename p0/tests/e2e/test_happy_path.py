import os
import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest
from pytest import fixture

from tests.conftest import PROJECT_DIR
from tests.helpers import ler_paragrafos_docx, renderizar_docxtpl


@fixture
def docx_entrada(fixtures_dir: Path) -> Path:
    return fixtures_dir / "bilhete_base.docx"


@fixture
def xlsx_entrada(fixtures_dir: Path) -> Path:
    return fixtures_dir / "dados_alunos.xlsx"


@fixture
def docx_esperado(fixtures_dir: Path) -> Path:
    return fixtures_dir / "docx_esperado.docx"


def _renderizar_texto(template_path: Path, contexto: dict[str, object], destino: Path) -> str:
    doc = renderizar_docxtpl(template_path, contexto, destino)
    return "\n".join(p.text for p in doc.paragraphs)


@pytest.mark.e2e
def test_happy_path(
    tmp_path: Path,
    docx_entrada: Path,
    xlsx_entrada: Path,
    docx_esperado: Path,
) -> None:
    # Ana trabalha em uma secretaria escolar. Ela recebeu a tarefa de produzir
    # um bilhete de aviso para cada aluno com problemas de frequência.
    # Depois de escrever alguns bilhetes, percebeu que uma máquina poderia fazer
    # o trabalho de forma rápida e fácil. Então ela decide utilizar essa nova
    # ferramenta que produz templates do python-docx-template (nesta primeira
    # estória, focada em substituição simples de campos).
    # Depois de instalar o programa, Ana elabora uma planilha no Excel com
    # as informações dos bilhetes (um bilhete por linha), usando nomes de colunas
    # sem espaços em branco: Nome_Aluno, Nome_Responsavel, Faltas e Disciplina.

    # 1. Antes do primeiro uso, Ana configura o acesso ao serviço de LLM
    # seguindo as instruções da documentação (definindo LLM_API_KEY e
    # LLM_PROXY_PORT ou LLM_BASE_URL — e LLM_MODEL opcional — no .env ou
    # como variáveis de ambiente).

    # 2. Na linha de comando, ela fornece um documento Word com o texto
    # de um bilhete que já produziu, a planilha e o caminho de saída (--saida).
    # Então executa o comando.
    docx_saida = tmp_path / "template_gerado.docx"

    comando = [
        sys.executable,
        str(PROJECT_DIR / "cli.py"),
        "gerar-template",
        str(docx_entrada),
        str(xlsx_entrada),
        "--saida",
        str(docx_saida),
    ]

    env = os.environ.copy()
    env.setdefault("LLM_REASONING_EFFORT", "none")

    resultado = subprocess.run(
        comando,
        cwd=PROJECT_DIR,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,
    )

    # 3. O programa finaliza a execução com sucesso (critérios de tempo de
    # resposta serão tratados em outra iteração).
    assert resultado.returncode == 0, (
        f"O programa falhou.\nSTDOUT:\n{resultado.stdout}\nSTDERR:\n{resultado.stderr}"
    )

    # 4. Durante e ao final da execução, o programa exibe no terminal as
    # informações necessárias para Ana acompanhar o andamento e confiar no resultado:
    # - confirmação de leitura dos arquivos de entrada (documento base e planilha);
    # - aviso de que o conteúdo está sendo analisado para geração do template;
    # - resumo dos campos mapeados entre o texto do bilhete e as colunas da planilha;
    # - mensagem de conclusão com sucesso indicando o caminho onde o arquivo foi salvo.
    planilha = openpyxl.load_workbook(xlsx_entrada, data_only=True)
    try:
        linhas = list(planilha.active.iter_rows(values_only=True))  # type: ignore[union-attr]
    finally:
        planilha.close()
    colunas = [str(col) for col in linhas[0]]
    contexto = dict(zip(colunas, linhas[1], strict=True))

    stdout = resultado.stdout.lower()
    assert docx_entrada.name.lower() in stdout, (
        "A saída no terminal não confirmou a leitura do documento base (.docx)."
    )
    assert xlsx_entrada.name.lower() in stdout, (
        "A saída no terminal não confirmou a leitura da planilha (.xlsx)."
    )
    assert "analis" in stdout or "gerando" in stdout, (
        "A saída no terminal não informou que o conteúdo está sendo analisado para geração do template."
    )
    for coluna in colunas:
        assert coluna.lower() in stdout, (
            f"O resumo dos campos mapeados no terminal não mencionou a coluna '{coluna}'."
        )
    assert str(docx_saida).lower() in stdout, (
        "A saída no terminal não informou o caminho onde o arquivo de template foi salvo."
    )

    # 5. Ana abre o template produzido no caminho informado em --saida...
    assert docx_saida.is_file(), "O arquivo final de template não foi gerado no diretório esperado."

    # 6. ...para conferir se os placeholders estão nos lugares certos
    # e com os nomes corretos (os mesmos das colunas da planilha).
    paragrafos_gerados = ler_paragrafos_docx(docx_saida)
    paragrafos_previstos = ler_paragrafos_docx(docx_esperado)
    paragrafos_originais = ler_paragrafos_docx(docx_entrada)
    texto_completo = "\n".join(paragrafos_gerados)

    assert paragrafos_gerados == paragrafos_previstos, (
        "O template gerado não corresponde ao formato esperado com placeholders {{ Coluna }}.\n"
        f"Esperado: {paragrafos_previstos}\n"
        f"Obtido:   {paragrafos_gerados}"
    )

    # A Ana também verifica se os dados originais do aluno base sumiram,
    # provando que o template não manteve valores estáticos do exemplo.
    assert paragrafos_gerados != paragrafos_originais, (
        "O template gerado permaneceu idêntico ao documento base sem substituições."
    )
    for coluna in colunas:
        placeholder = "{{ " + coluna + " }}"
        assert placeholder in texto_completo, (
            f"O placeholder '{placeholder}' não foi encontrado no template gerado."
        )

    # 7. Ao final ela renderiza um documento (uma linha da planilha) e confere o resultado.
    texto_renderizado = _renderizar_texto(
        docx_saida, contexto, tmp_path / "bilhete_renderizado.docx"
    )
    texto_previsto_renderizado = _renderizar_texto(
        docx_esperado, contexto, tmp_path / "bilhete_previsto_renderizado.docx"
    )

    assert "{{" not in texto_renderizado and "}}" not in texto_renderizado, (
        f"Sobraram tags Jinja não renderizadas no documento final: {texto_renderizado}"
    )
    assert texto_renderizado == texto_previsto_renderizado, (
        "O documento renderizado com a 1ª linha da planilha não corresponde ao esperado.\n"
        f"Esperado: {texto_previsto_renderizado}\n"
        f"Obtido:   {texto_renderizado}"
    )

    # Agora que já tem confiança na ferramenta, começa a produzir os bilhetes em massa.
