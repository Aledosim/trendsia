import subprocess
import sys
from pathlib import Path

import pytest
from docx import Document
from docx.document import Document as DocxDocument
from pytest import fixture

TESTS_DIR = Path(__file__).resolve().parent
PROJECT_DIR = TESTS_DIR.parent


@fixture
def fixtures_dir() -> Path:
    return TESTS_DIR / "fixtures"


@fixture
def docx_entrada(fixtures_dir: Path) -> Path:
    return fixtures_dir / "bilhete_base.docx"


@fixture
def xlsx_entrada(fixtures_dir: Path) -> Path:
    return fixtures_dir / "dados_alunos.xlsx"


@fixture
def docx_esperado(fixtures_dir: Path) -> DocxDocument:
    return Document(fixtures_dir / "docx_esperado.docx")  # type: ignore[arg-type]


@pytest.mark.e2e
def test_happy_path(
    tmp_path: Path,
    docx_entrada: Path,
    xlsx_entrada: Path,
    docx_esperado: DocxDocument,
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
    # seguindo as instruções da documentação (definindo sua chave de API
    # em um arquivo .env na raiz do projeto ou como variável de ambiente).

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

    resultado = subprocess.run(
        comando,
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
    )

    raise NotImplementedError

    # 3. O programa finaliza a execução com sucesso (critérios de tempo de
    # resposta serão tratados em outra iteração).
    assert resultado.returncode == 0, f"O programa falhou. Erro: {resultado.stderr}"

    # 4. Durante e ao final da execução, o programa exibe no terminal as
    # informações necessárias para Ana acompanhar o andamento e confiar no resultado:
    # - confirmação de leitura dos arquivos de entrada (documento base e planilha);
    # - aviso de que o conteúdo está sendo analisado para geração do template;
    # - resumo dos campos mapeados entre o texto do bilhete e as colunas da planilha;
    # - mensagem de conclusão com sucesso indicando o caminho onde o arquivo foi salvo.
    stdout = resultado.stdout.lower()

    # 5. Ana abre o template produzido no caminho informado em --saida...
    assert docx_saida.is_file(), "O arquivo final de template não foi gerado no diretório esperado."

    # 6. ...para conferir se os placeholders estão nos lugares certos
    # e com os nomes corretos (os mesmos das colunas da planilha).

    # A Ana também verifica se o texto original do aluno base sumiu,
    # provando que o LLM substituiu pelo placeholder corretamente.
    # (Assumindo que o aluno base na fixture DOCX se chama "João Silva")
    # assert "João Silva" not in texto_completo, "O nome estático original ainda está no template."

    # 7. Ao final ela renderiza um documento (uma linha da planilha) e confere o resultado.

    # Agora que já tem confiança na ferramenta, começa a produzir os bilhetes em massa.
