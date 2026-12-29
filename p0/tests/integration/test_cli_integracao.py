"""Testes de integração offline da CLI (`cli.py`) via subprocesso e HTTP mockado."""

import json
import os
from pathlib import Path
import subprocess
import sys

from tests.conftest import PROJECT_DIR
from tests.helpers import (
    criar_docx,
    criar_xlsx,
    ler_paragrafos_docx,
    renderizar_docxtpl,
)
from tests.integration.conftest import ServidorMockLLM

_CHAVES_AMBIENTE_REMOVIDAS = (
    "PYTHONPATH",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_PROXY_PORT",
    "LLM_MODEL",
    "LLM_TIMEOUT",
    "LLM_VERIFY_SSL",
    "LLM_REASONING_EFFORT",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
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
        timeout=30,
    )


class TestCLISubprocesso:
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
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "--saida",
                str(docx_saida),
            ],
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
            "Prezada {{ Nome_Responsavel }}, o aluno {{ Nome_Aluno }} teve "
            "{{ Faltas }} faltas em {{ Disciplina }}."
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

    def test_exibe_retentativas_de_transporte_e_validacao_no_terminal(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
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

        resultado = _executar_cli(
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "-o",
                str(docx_saida),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(
                LLM_API_KEY="sk-teste-cli",
                LLM_BASE_URL=servidor_http.base_url,
                LLM_TIMEOUT="5",
            ),
        )

        assert resultado.returncode == 0, resultado.stderr
        assert "[Aviso]" in resultado.stderr
        assert "1/3" in resultado.stderr
        assert "[...] Analisando" in resultado.stdout
        assert "[Aviso] Tentativa 1/3" in resultado.stdout
        assert len(servidor_http.requisicoes) == 3
        assert ler_paragrafos_docx(docx_saida) == ["Aluno: {{ Nome_Aluno }}."]

    def test_retorna_erro_amigavel_sem_configuracao_llm(self, tmp_path: Path) -> None:
        docx_entrada = criar_docx(tmp_path / "base.docx", ["Olá Maria."])
        xlsx_entrada = criar_xlsx(tmp_path / "dados.xlsx", [["Nome"], ["Maria"]])
        docx_saida = tmp_path / "saida.docx"

        resultado = _executar_cli(
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "--saida",
                str(docx_saida),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(),
        )

        assert resultado.returncode == 1
        assert resultado.stdout == ""
        assert "Erro:" in resultado.stderr
        assert "LLM_API_KEY" in resultado.stderr
        assert "Traceback" not in resultado.stderr
        assert not docx_saida.exists()

    def test_retorna_erro_amigavel_quando_arquivo_entrada_nao_existe(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
        xlsx_entrada = criar_xlsx(tmp_path / "dados.xlsx", [["Nome"], ["Maria"]])
        docx_saida = tmp_path / "saida.docx"

        resultado = _executar_cli(
            [
                "gerar-template",
                str(tmp_path / "inexistente.docx"),
                str(xlsx_entrada),
                "--saida",
                str(docx_saida),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(
                LLM_API_KEY="sk-teste-cli",
                LLM_BASE_URL=servidor_http.base_url,
            ),
        )

        assert resultado.returncode == 1
        assert resultado.stdout == ""
        assert "Erro:" in resultado.stderr
        assert "inexistente.docx" in resultado.stderr
        assert "Traceback" not in resultado.stderr
        assert not docx_saida.exists()
        assert servidor_http.requisicoes == []

    def test_retorna_erro_amigavel_quando_llm_rejeita_autenticacao(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
        docx_entrada = criar_docx(tmp_path / "base.docx", ["Olá Maria."])
        xlsx_entrada = criar_xlsx(tmp_path / "dados.xlsx", [["Nome"], ["Maria"]])
        docx_saida = tmp_path / "saida.docx"
        servidor_http.enfileirar_erro(401, "Chave inválida")

        resultado = _executar_cli(
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "--saida",
                str(docx_saida),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(
                LLM_API_KEY="sk-segredo-invalido",
                LLM_BASE_URL=servidor_http.base_url,
                LLM_TIMEOUT="5",
            ),
        )

        assert resultado.returncode == 1
        assert "Erro:" in resultado.stderr
        assert "autentica" in resultado.stderr.lower() or "401" in resultado.stderr
        assert "sk-segredo-invalido" not in resultado.stdout
        assert "sk-segredo-invalido" not in resultado.stderr
        assert "Traceback" not in resultado.stderr
        assert not docx_saida.exists()

    def test_suporta_caminhos_com_espacos_e_acentos(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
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

        resultado = _executar_cli(
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "--saida",
                str(docx_saida),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(
                LLM_API_KEY="sk-teste-cli",
                LLM_BASE_URL=servidor_http.base_url,
                LLM_TIMEOUT="5",
            ),
        )

        assert resultado.returncode == 0, resultado.stderr
        assert docx_saida.is_file()
        assert ler_paragrafos_docx(docx_saida) == ["Aluna: {{ Nome_Aluno }}."]

    def test_rejeita_saida_igual_a_entrada_sem_chamar_llm(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
        docx_entrada = criar_docx(tmp_path / "base.docx", ["Olá Maria."])
        xlsx_entrada = criar_xlsx(tmp_path / "dados.xlsx", [["Nome"], ["Maria"]])

        resultado = _executar_cli(
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "--saida",
                str(docx_entrada),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(
                LLM_API_KEY="sk-teste-cli",
                LLM_BASE_URL=servidor_http.base_url,
            ),
        )

        assert resultado.returncode == 1
        assert resultado.stdout == ""
        assert "Erro:" in resultado.stderr
        assert (
            "mesmo arquivo" in resultado.stderr.lower()
            or "sobrescrever" in resultado.stderr.lower()
            or "base.docx" in resultado.stderr.lower()
        )
        assert "Traceback" not in resultado.stderr
        assert servidor_http.requisicoes == []

    def test_exibe_ajuda_e_codigo_2_para_uso_incompleto(self, tmp_path: Path) -> None:
        ajuda = _executar_cli(["--help"], cwd=tmp_path, env=_ambiente_limpo())
        assert ajuda.returncode == 0
        assert "gerar-template" in ajuda.stdout

        incompleto = _executar_cli([], cwd=tmp_path, env=_ambiente_limpo())
        assert incompleto.returncode == 2

    def test_carrega_configuracao_do_arquivo_env_no_diretorio_de_trabalho(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
        (tmp_path / ".env").write_text(
            f"LLM_API_KEY=sk-via-dotenv\nLLM_BASE_URL={servidor_http.base_url}\nLLM_TIMEOUT=5\n",
            encoding="utf-8",
        )
        docx_entrada = criar_docx(tmp_path / "base.docx", ["Aluno: Lucas."])
        xlsx_entrada = criar_xlsx(tmp_path / "dados.xlsx", [["Nome_Aluno"], ["Ana"]])
        docx_saida = tmp_path / "saida.docx"
        servidor_http.enfileirar_sucesso(json.dumps({"Lucas": "Nome_Aluno"}))

        resultado = _executar_cli(
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "--saida",
                str(docx_saida),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(),
        )

        assert resultado.returncode == 0, resultado.stderr
        assert ler_paragrafos_docx(docx_saida) == ["Aluno: {{ Nome_Aluno }}."]

    def test_nao_sofre_sombreamento_com_cwd_e_pythonpath_na_raiz_do_projeto(self) -> None:
        resultado = _executar_cli(
            ["--help"],
            cwd=PROJECT_DIR,
            env=_ambiente_limpo(PYTHONPATH=str(PROJECT_DIR)),
        )

        assert resultado.returncode == 0, resultado.stderr
        assert "gerar-template" in resultado.stdout

    def test_retorna_codigo_1_ao_esgotar_retentativas_de_validacao(
        self,
        tmp_path: Path,
        servidor_http: ServidorMockLLM,
    ) -> None:
        docx_entrada = criar_docx(tmp_path / "base.docx", ["Aluna: Beatriz."])
        xlsx_entrada = criar_xlsx(tmp_path / "dados.xlsx", [["Nome_Aluno"], ["Carlos"]])
        docx_saida = tmp_path / "saida.docx"

        for _ in range(3):
            servidor_http.enfileirar_sucesso(json.dumps({"Beatriz": "Coluna_Inexistente"}))

        resultado = _executar_cli(
            [
                "gerar-template",
                str(docx_entrada),
                str(xlsx_entrada),
                "--saida",
                str(docx_saida),
            ],
            cwd=tmp_path,
            env=_ambiente_limpo(
                LLM_API_KEY="sk-teste-cli",
                LLM_BASE_URL=servidor_http.base_url,
                LLM_TIMEOUT="5",
            ),
        )

        assert resultado.returncode == 1
        assert "tentativa 1/3" in resultado.stdout.lower()
        assert "tentativa 2/3" in resultado.stdout.lower()
        assert "Erro:" in resultado.stderr
        assert "Coluna_Inexistente" in resultado.stderr
        assert "Traceback" not in resultado.stderr
        assert not docx_saida.exists()
        assert len(servidor_http.requisicoes) == 3
