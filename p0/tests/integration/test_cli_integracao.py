"""Testes de integração offline da CLI (`cli.py` e `src/cli/app.py`) com HTTP mockado."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from pytest_mock import MockerFixture

from cli.app import main
from tests.conftest import PROJECT_DIR
from tests.helpers import (
    criar_docx,
    criar_xlsx,
    ler_paragrafos_docx,
    renderizar_docxtpl,
)
from tests.integration.conftest import _VARIAVEIS_PROXY, ServidorMockLLM

_CHAVES_AMBIENTE_REMOVIDAS = (
    "PYTHONPATH",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_PROXY_PORT",
    "LLM_MODEL",
    "LLM_TIMEOUT",
    "LLM_VERIFY_SSL",
    "LLM_REASONING_EFFORT",
    *_VARIAVEIS_PROXY,
    *(v.lower() for v in _VARIAVEIS_PROXY),
)


def _ambiente_limpo(**extras: str) -> dict[str, str]:
    env = os.environ.copy()
    for chave in _CHAVES_AMBIENTE_REMOVIDAS:
        env.pop(chave, None)
    env.update(extras)
    return env


def _executar_cli(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(PROJECT_DIR / "cli.py"), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def _args_gerar_template(
    docx_entrada: Path,
    xlsx_entrada: Path,
    docx_saida: Path,
    *,
    flag: str = "--saida",
) -> list[str]:
    return ["gerar-template", str(docx_entrada), str(xlsx_entrada), flag, str(docx_saida)]


def _criar_arquivos_minimos(
    pasta: Path,
    *,
    texto_docx: str = "Olá Maria.",
    coluna: str = "Nome",
    valor: str = "Maria",
) -> tuple[Path, Path, Path]:
    docx_entrada = criar_docx(pasta / "base.docx", [texto_docx])
    xlsx_entrada = criar_xlsx(pasta / "dados.xlsx", [[coluna], [valor]])
    docx_saida = pasta / "saida.docx"
    return docx_entrada, xlsx_entrada, docx_saida


class TestCLISubprocesso:
    """Valida a fronteira real de processo e entrypoint `cli.py` via subprocesso."""

    def test_gera_template_com_sucesso_e_renderiza_com_docxtpl(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
        docx_entrada = criar_docx(
            tmp_path / "aviso_base.docx",
            ["Prezada Carla Mendes, o aluno Pedro Lima teve 3 faltas em História."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "turma.xlsx",
            [
                ["Nome_Responsavel", "Nome_Aluno", "Faltas", "Disciplina"],
                ["Lucas Souza", "Marina Souza", 2, "Geografia"],
            ],
        )
        docx_saida = tmp_path / "aviso_template.docx"

        servidor_http.enfileirar_sucesso(
            json.dumps(
                {
                    "Carla Mendes": "Nome_Responsavel",
                    "Pedro Lima": "Nome_Aluno",
                    "3": "Faltas",
                    "História": "Disciplina",
                },
                ensure_ascii=False,
            )
        )

        resultado = _executar_cli(
            _args_gerar_template(docx_entrada, xlsx_entrada, docx_saida),
            cwd=tmp_path,
            env=_ambiente_limpo(
                LLM_API_KEY="sk-teste-cli",
                LLM_BASE_URL=servidor_http.base_url,
                LLM_TIMEOUT="5",
            ),
        )

        assert resultado.returncode == 0, (
            f"CLI falhou.\nSTDOUT:\n{resultado.stdout}\nSTDERR:\n{resultado.stderr}"
        )
        assert resultado.stderr == ""
        stdout = resultado.stdout.lower()
        assert "aviso_base.docx" in stdout
        assert "turma.xlsx" in stdout
        assert "analis" in stdout or "gerando" in stdout
        for coluna in ("nome_responsavel", "nome_aluno", "faltas", "disciplina"):
            assert coluna in stdout
        assert str(docx_saida).lower() in stdout

        assert docx_saida.is_file()
        assert ler_paragrafos_docx(docx_saida) == [
            (
                "Prezada {{ Nome_Responsavel }}, o aluno {{ Nome_Aluno }} teve "
                "{{ Faltas }} faltas em {{ Disciplina }}."
            )
        ]

        renderizado = renderizar_docxtpl(
            docx_saida,
            {
                "Nome_Responsavel": "Lucas Souza",
                "Nome_Aluno": "Marina Souza",
                "Faltas": 2,
                "Disciplina": "Geografia",
            },
            tmp_path / "renderizado.docx",
        )
        assert [p.text for p in renderizado.paragraphs] == [
            "Prezada Lucas Souza, o aluno Marina Souza teve 2 faltas em Geografia."
        ]

    def test_retorna_erro_amigavel_sem_configuracao_llm(self, tmp_path: Path) -> None:
        docx_entrada, xlsx_entrada, docx_saida = _criar_arquivos_minimos(tmp_path)

        resultado = _executar_cli(
            _args_gerar_template(docx_entrada, xlsx_entrada, docx_saida),
            cwd=tmp_path,
            env=_ambiente_limpo(),
        )

        assert resultado.returncode == 1
        assert resultado.stdout == ""
        assert "Erro:" in resultado.stderr
        assert "LLM_API_KEY" in resultado.stderr
        assert "Traceback" not in resultado.stderr
        assert not docx_saida.exists()

    def test_nao_sofre_sombreamento_com_cwd_e_pythonpath_na_raiz_do_projeto(self) -> None:
        resultado = _executar_cli(
            ["--help"],
            cwd=PROJECT_DIR,
            env=_ambiente_limpo(PYTHONPATH=str(PROJECT_DIR)),
        )

        assert resultado.returncode == 0, resultado.stderr
        assert "gerar-template" in resultado.stdout


class TestCLIIntegracaoInProcess:
    """Valida cenários completos de integração da CLI em processo contra `ServidorMockLLM`."""

    @pytest.fixture(autouse=True)
    def _isolar_ambiente(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        for chave in _CHAVES_AMBIENTE_REMOVIDAS:
            monkeypatch.delenv(chave, raising=False)
        monkeypatch.chdir(tmp_path)

    def test_exibe_retentativas_de_transporte_e_validacao_no_terminal(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
        monkeypatch: pytest.MonkeyPatch,
        mocker: MockerFixture,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        mocker.patch("gerador_templates.infra.openai_client.time.sleep")
        monkeypatch.setenv("LLM_API_KEY", "sk-teste-cli")
        monkeypatch.setenv("LLM_BASE_URL", servidor_http.base_url)
        monkeypatch.setenv("LLM_TIMEOUT", "5")

        docx_entrada = criar_docx(
            tmp_path / "bilhete.docx",
            ["Aluno: Marcos Oliveira."],
        )
        xlsx_entrada = criar_xlsx(
            tmp_path / "alunos.xlsx",
            [
                ["Nome_Aluno"],
                ["Beatriz Costa"],
            ],
        )
        docx_saida = tmp_path / "template.docx"

        # 1) Erro HTTP transitório -> aciona on_retentativa
        servidor_http.enfileirar_erro(503, "Serviço temporariamente indisponível")
        # 2) Resposta com coluna inexistente -> aciona RETENTATIVA_VALIDACAO
        servidor_http.enfileirar_sucesso(json.dumps({"Marcos Oliveira": "Coluna_Errada"}))
        # 3) Resposta válida
        servidor_http.enfileirar_sucesso(json.dumps({"Marcos Oliveira": "Nome_Aluno"}))

        codigo = main(
            _args_gerar_template(docx_entrada, xlsx_entrada, docx_saida, flag="-o")
        )

        captura = capsys.readouterr()
        assert codigo == 0, captura.err
        assert "[Aviso]" in captura.err
        assert "1/3" in captura.err
        assert "[...] Analisando" in captura.out
        assert "[Aviso] Tentativa 1/3" in captura.out
        assert len(servidor_http.requisicoes) == 3
        assert ler_paragrafos_docx(docx_saida) == ["Aluno: {{ Nome_Aluno }}."]

    def test_retorna_erro_amigavel_quando_arquivo_entrada_nao_existe(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("LLM_API_KEY", "sk-teste-cli")
        monkeypatch.setenv("LLM_BASE_URL", servidor_http.base_url)
        xlsx_entrada = criar_xlsx(tmp_path / "dados.xlsx", [["Nome"], ["Maria"]])
        docx_saida = tmp_path / "saida.docx"

        codigo = main(
            _args_gerar_template(tmp_path / "inexistente.docx", xlsx_entrada, docx_saida)
        )

        captura = capsys.readouterr()
        assert codigo == 1
        assert captura.out == ""
        assert "Erro:" in captura.err
        assert "inexistente.docx" in captura.err
        assert "Traceback" not in captura.err
        assert not docx_saida.exists()
        assert servidor_http.requisicoes == []

    def test_retorna_erro_amigavel_quando_llm_rejeita_autenticacao(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("LLM_API_KEY", "sk-segredo-invalido")
        monkeypatch.setenv("LLM_BASE_URL", servidor_http.base_url)
        monkeypatch.setenv("LLM_TIMEOUT", "5")
        docx_entrada, xlsx_entrada, docx_saida = _criar_arquivos_minimos(tmp_path)
        servidor_http.enfileirar_erro(401, "Chave inválida")

        codigo = main(_args_gerar_template(docx_entrada, xlsx_entrada, docx_saida))

        captura = capsys.readouterr()
        assert codigo == 1
        assert "Erro:" in captura.err
        assert "autentica" in captura.err.lower() or "401" in captura.err
        assert "sk-segredo-invalido" not in captura.out
        assert "sk-segredo-invalido" not in captura.err
        assert "Traceback" not in captura.err
        assert not docx_saida.exists()

    def test_suporta_caminhos_com_espacos_e_acentos(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("LLM_API_KEY", "sk-teste-cli")
        monkeypatch.setenv("LLM_BASE_URL", servidor_http.base_url)
        monkeypatch.setenv("LLM_TIMEOUT", "5")
        pasta_entrada = tmp_path / "documentos escolares"
        pasta_saida = tmp_path / "saída final"
        pasta_entrada.mkdir()
        pasta_saida.mkdir()

        docx_entrada = criar_docx(
            pasta_entrada / "bilhete ação.docx",
            ["Aluna: Sofia Alves."],
        )
        xlsx_entrada = criar_xlsx(
            pasta_entrada / "dados turma.xlsx",
            [["Nome_Aluno"], ["Caio Mendes"]],
        )
        docx_saida = pasta_saida / "template final.docx"
        servidor_http.enfileirar_sucesso(json.dumps({"Sofia Alves": "Nome_Aluno"}))

        codigo = main(_args_gerar_template(docx_entrada, xlsx_entrada, docx_saida))

        captura = capsys.readouterr()
        assert codigo == 0, captura.err
        assert docx_saida.is_file()
        assert ler_paragrafos_docx(docx_saida) == ["Aluna: {{ Nome_Aluno }}."]

    def test_rejeita_saida_igual_a_entrada_sem_chamar_llm(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("LLM_API_KEY", "sk-teste-cli")
        monkeypatch.setenv("LLM_BASE_URL", servidor_http.base_url)
        docx_entrada, xlsx_entrada, _ = _criar_arquivos_minimos(tmp_path)

        codigo = main(_args_gerar_template(docx_entrada, xlsx_entrada, docx_entrada))

        captura = capsys.readouterr()
        assert codigo == 1
        assert captura.out == ""
        assert "Erro:" in captura.err
        assert (
            "mesmo arquivo" in captura.err.lower()
            or "sobrescrever" in captura.err.lower()
            or "base.docx" in captura.err.lower()
        )
        assert "Traceback" not in captura.err
        assert servidor_http.requisicoes == []

    def test_exibe_ajuda_com_help(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["--help"])

        captura = capsys.readouterr()
        assert exc_info.value.code == 0
        assert captura.err == ""
        assert "gerar-template" in captura.out

    def test_retorna_codigo_2_para_uso_incompleto(
        self,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main([])

        captura = capsys.readouterr()
        assert exc_info.value.code == 2
        assert captura.out == ""
        assert captura.err.strip() != ""

    def test_carrega_configuracao_do_arquivo_env_no_diretorio_de_trabalho(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        (tmp_path / ".env").write_text(
            f"LLM_API_KEY=sk-via-dotenv\nLLM_BASE_URL={servidor_http.base_url}\nLLM_TIMEOUT=5\n",
            encoding="utf-8",
        )
        docx_entrada, xlsx_entrada, docx_saida = _criar_arquivos_minimos(
            tmp_path,
            texto_docx="Aluno: Lucas.",
            coluna="Nome_Aluno",
            valor="Ana",
        )
        servidor_http.enfileirar_sucesso(json.dumps({"Lucas": "Nome_Aluno"}))

        codigo = main(_args_gerar_template(docx_entrada, xlsx_entrada, docx_saida))

        captura = capsys.readouterr()
        assert codigo == 0, captura.err
        assert ler_paragrafos_docx(docx_saida) == ["Aluno: {{ Nome_Aluno }}."]

    def test_retorna_codigo_1_ao_esgotar_retentativas_de_validacao(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.setenv("LLM_API_KEY", "sk-teste-cli")
        monkeypatch.setenv("LLM_BASE_URL", servidor_http.base_url)
        monkeypatch.setenv("LLM_TIMEOUT", "5")
        docx_entrada, xlsx_entrada, docx_saida = _criar_arquivos_minimos(
            tmp_path,
            texto_docx="Aluna: Beatriz.",
            coluna="Nome_Aluno",
            valor="Carlos",
        )

        for _ in range(3):
            servidor_http.enfileirar_sucesso(json.dumps({"Beatriz": "Coluna_Inexistente"}))

        codigo = main(_args_gerar_template(docx_entrada, xlsx_entrada, docx_saida))

        captura = capsys.readouterr()
        assert codigo == 1
        assert "tentativa 1/3" in captura.out.lower()
        assert "tentativa 2/3" in captura.out.lower()
        assert "Erro:" in captura.err
        assert "Coluna_Inexistente" in captura.err
        assert "Traceback" not in captura.err
        assert not docx_saida.exists()
        assert len(servidor_http.requisicoes) == 3
