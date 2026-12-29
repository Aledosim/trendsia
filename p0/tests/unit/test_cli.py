"""Testes unitários da camada de interface de terminal (src/cli/app.py)."""

from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import pytest
from pytest_mock import MockerFixture

import cli
from cli.app import criar_parser, main
from gerador_templates.nucleo.contratos import EtapaGeracao, ResultadoGeracao
from gerador_templates.nucleo.erros import (
    ConfiguracaoError,
    DocumentoError,
    GeradorTemplatesError,
    LLMError,
    ValidacaoMapeamentoError,
)


class _GerenciadorGeradorFake:
    """Context manager fake que substitui `criar_gerador` nos testes unitários."""

    def __init__(
        self,
        *,
        on_progresso: Callable[[EtapaGeracao, str], None] | None = None,
        on_retentativa: Callable[[int, int, str], None] | None = None,
        ao_gerar: Callable[
            [
                Path,
                Path,
                Path,
                Callable[[EtapaGeracao, str], None] | None,
                Callable[[int, int, str], None] | None,
            ],
            ResultadoGeracao,
        ]
        | None = None,
        erro_ao_entrar: BaseException | None = None,
        erro_ao_gerar: BaseException | None = None,
    ) -> None:
        self._on_progresso = on_progresso
        self._on_retentativa = on_retentativa
        self._ao_gerar = ao_gerar
        self._erro_ao_entrar = erro_ao_entrar
        self._erro_ao_gerar = erro_ao_gerar
        self.entrou = False
        self.saiu = False
        self.chamadas_gerar: list[tuple[Path, Path, Path]] = []

    def __enter__(self) -> Self:
        self.entrou = True
        if self._erro_ao_entrar is not None:
            raise self._erro_ao_entrar
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.saiu = True

    def gerar(
        self,
        docx_entrada: Path,
        xlsx_entrada: Path,
        docx_saida: Path,
    ) -> ResultadoGeracao:
        self.chamadas_gerar.append((docx_entrada, xlsx_entrada, docx_saida))
        if self._erro_ao_gerar is not None:
            raise self._erro_ao_gerar
        if self._ao_gerar is not None:
            return self._ao_gerar(
                docx_entrada,
                xlsx_entrada,
                docx_saida,
                self._on_progresso,
                self._on_retentativa,
            )
        return ResultadoGeracao(
            mapeamento={"João": "Nome_Aluno"},
            caminho_saida=docx_saida,
            tentativas_utilizadas=1,
        )


class TestParserCLI:
    def test_interpreta_subcomando_gerar_template_com_saida_longa(self) -> None:
        parser = criar_parser()
        args = parser.parse_args(
            [
                "gerar-template",
                "entrada.docx",
                "dados.xlsx",
                "--saida",
                "template.docx",
            ]
        )

        assert args.comando == "gerar-template"
        assert args.docx == Path("entrada.docx")
        assert args.xlsx == Path("dados.xlsx")
        assert args.saida == Path("template.docx")

    def test_interpreta_subcomando_gerar_template_com_alias_curto(self) -> None:
        parser = criar_parser()
        args = parser.parse_args(
            [
                "gerar-template",
                "entrada.docx",
                "dados.xlsx",
                "-o",
                "template.docx",
            ]
        )

        assert args.saida == Path("template.docx")

    def test_interpreta_saida_colada_com_igual_e_antes_dos_posicionais(self) -> None:
        parser = criar_parser()

        args_igual = parser.parse_args(
            [
                "gerar-template",
                "entrada.docx",
                "dados.xlsx",
                "--saida=template.docx",
            ]
        )
        assert args_igual.saida == Path("template.docx")

        args_antes = parser.parse_args(
            [
                "gerar-template",
                "-o",
                "template.docx",
                "entrada.docx",
                "dados.xlsx",
            ]
        )
        assert args_antes.docx == Path("entrada.docx")
        assert args_antes.xlsx == Path("dados.xlsx")
        assert args_antes.saida == Path("template.docx")

    @pytest.mark.parametrize(
        "argv",
        [
            [],
            ["gerar-template"],
            ["gerar-template", "entrada.docx"],
            ["gerar-template", "entrada.docx", "dados.xlsx"],
            ["gerar-template", "entrada.docx", "dados.xlsx", "--saida"],
            ["gerar-template", "entrada.docx", "dados.xlsx", "--saida", "c.docx", "extra"],
            ["gerar-template", "entrada.docx", "dados.xlsx", "--saida", "c.docx", "--invalida"],
            ["comando-invalido", "a.docx", "b.xlsx", "--saida", "c.docx"],
        ],
    )
    def test_rejeita_argumentos_ausentes_ou_subcomando_invalido(
        self,
        argv: list[str],
    ) -> None:
        parser = criar_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(argv)
        assert exc_info.value.code == 2

    def test_help_exibe_subcomando_prog_e_opcao_saida(
        self,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        parser = criar_parser()
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(["--help"])
        assert exc_info.value.code == 0
        captura = capsys.readouterr()
        assert "cli.py" in captura.out
        assert "gerar-template" in captura.out

        with pytest.raises(SystemExit) as exc_info_sub:
            parser.parse_args(["gerar-template", "--help"])
        assert exc_info_sub.value.code == 0
        captura_sub = capsys.readouterr()
        assert "--saida" in captura_sub.out
        assert "-o" in captura_sub.out

    def test_pacote_cli_reexporta_criar_parser_e_main(self) -> None:
        assert cli.criar_parser is criar_parser
        assert cli.main is main


class TestExecucaoMain:
    def test_executa_fluxo_completo_repassa_caminhos_e_imprime_progresso(
        self,
        mocker: MockerFixture,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        instancias: list[_GerenciadorGeradorFake] = []

        def _ao_gerar(
            docx_entrada: Path,
            xlsx_entrada: Path,
            docx_saida: Path,
            on_progresso: Callable[[EtapaGeracao, str], None] | None,
            on_retentativa: Callable[[int, int, str], None] | None,
        ) -> ResultadoGeracao:
            assert on_progresso is not None
            assert on_retentativa is not None
            on_progresso(EtapaGeracao.LEITURA_DOCX, f"Documento base lido: {docx_entrada.name}")
            on_progresso(EtapaGeracao.LEITURA_PLANILHA, f"Planilha lida: {xlsx_entrada.name}")
            on_progresso(
                EtapaGeracao.EXTRACAO_MAPEAMENTO,
                "Analisando documento e gerando mapeamento...",
            )
            on_progresso(
                EtapaGeracao.RETENTATIVA_VALIDACAO,
                "Tentativa 1/3 falhou (Coluna inexistente). Tentando corrigir...",
            )
            on_progresso(
                EtapaGeracao.VALIDACAO_MAPEAMENTO,
                "Campos mapeados: João Silva -> Nome_Aluno",
            )
            on_progresso(EtapaGeracao.GRAVACAO_TEMPLATE, f"Template salvo em: {docx_saida}")
            return ResultadoGeracao(
                mapeamento={"João Silva": "Nome_Aluno"},
                caminho_saida=docx_saida,
                tentativas_utilizadas=2,
            )

        def _fabricar_gerador(
            *,
            on_progresso: Callable[[EtapaGeracao, str], None] | None = None,
            on_retentativa: Callable[[int, int, str], None] | None = None,
        ) -> _GerenciadorGeradorFake:
            fake = _GerenciadorGeradorFake(
                on_progresso=on_progresso,
                on_retentativa=on_retentativa,
                ao_gerar=_ao_gerar,
            )
            instancias.append(fake)
            return fake

        mock_criar = mocker.patch("cli.app.criar_gerador", side_effect=_fabricar_gerador)

        codigo = main(
            [
                "gerar-template",
                "pasta/bilhete.docx",
                "pasta/alunos.xlsx",
                "--saida",
                "saida/template.docx",
            ]
        )

        assert codigo == 0
        mock_criar.assert_called_once()
        assert len(instancias) == 1
        assert instancias[0].entrou is True
        assert instancias[0].saiu is True
        assert instancias[0].chamadas_gerar == [
            (Path("pasta/bilhete.docx"), Path("pasta/alunos.xlsx"), Path("saida/template.docx"))
        ]

        captura = capsys.readouterr()
        assert captura.out.splitlines() == [
            "[OK] Documento base lido: bilhete.docx",
            "[OK] Planilha lida: alunos.xlsx",
            "[...] Analisando documento e gerando mapeamento...",
            "[Aviso] Tentativa 1/3 falhou (Coluna inexistente). Tentando corrigir...",
            "[OK] Campos mapeados: João Silva -> Nome_Aluno",
            "[OK] Template salvo em: saida/template.docx",
        ]
        assert captura.err == ""

    def test_main_aceita_argv_como_tupla(
        self,
        mocker: MockerFixture,
    ) -> None:
        instancias: list[_GerenciadorGeradorFake] = []

        def _fabricar(**kwargs: Any) -> _GerenciadorGeradorFake:
            fake = _GerenciadorGeradorFake(**kwargs)
            instancias.append(fake)
            return fake

        mocker.patch("cli.app.criar_gerador", side_effect=_fabricar)

        codigo = main(("gerar-template", "a.docx", "b.xlsx", "-o", "c.docx"))

        assert codigo == 0
        assert instancias[0].chamadas_gerar == [
            (Path("a.docx"), Path("b.xlsx"), Path("c.docx"))
        ]

    @pytest.mark.parametrize(
        ("argv", "codigo_esperado"),
        [
            ([], 2),
            (["--help"], 0),
        ],
    )
    def test_main_encerra_sem_criar_gerador_para_help_ou_args_invalidos(
        self,
        mocker: MockerFixture,
        argv: list[str],
        codigo_esperado: int,
    ) -> None:
        mock_criar = mocker.patch("cli.app.criar_gerador")

        with pytest.raises(SystemExit) as exc_info:
            main(argv)

        assert exc_info.value.code == codigo_esperado
        mock_criar.assert_not_called()

    def test_main_usa_sys_argv_quando_argv_for_none(
        self,
        mocker: MockerFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        instancias: list[_GerenciadorGeradorFake] = []

        def _fabricar(**kwargs: Any) -> _GerenciadorGeradorFake:
            fake = _GerenciadorGeradorFake(**kwargs)
            instancias.append(fake)
            return fake

        mocker.patch("cli.app.criar_gerador", side_effect=_fabricar)
        monkeypatch.setattr(
            "sys.argv",
            ["cli.py", "gerar-template", "doc.docx", "planilha.xlsx", "-o", "out.docx"],
        )

        codigo = main()

        assert codigo == 0
        assert instancias[0].chamadas_gerar == [
            (Path("doc.docx"), Path("planilha.xlsx"), Path("out.docx"))
        ]

    def test_on_retentativa_imprime_aviso_em_stderr(
        self,
        mocker: MockerFixture,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        def _ao_gerar(
            docx_entrada: Path,
            xlsx_entrada: Path,
            docx_saida: Path,
            on_progresso: Callable[[EtapaGeracao, str], None] | None,
            on_retentativa: Callable[[int, int, str], None] | None,
        ) -> ResultadoGeracao:
            assert on_retentativa is not None
            on_retentativa(1, 3, "Timeout na requisição")
            return ResultadoGeracao(
                mapeamento={"João": "Nome_Aluno"},
                caminho_saida=docx_saida,
                tentativas_utilizadas=1,
            )

        mocker.patch(
            "cli.app.criar_gerador",
            side_effect=lambda **kwargs: _GerenciadorGeradorFake(
                on_progresso=kwargs.get("on_progresso"),
                on_retentativa=kwargs.get("on_retentativa"),
                ao_gerar=_ao_gerar,
            ),
        )

        codigo = main(
            ["gerar-template", "a.docx", "b.xlsx", "--saida", "c.docx"]
        )

        assert codigo == 0
        captura = capsys.readouterr()
        assert captura.out == ""
        assert "[Aviso]" in captura.err
        assert "1/3" in captura.err
        assert "timeout na requisição" in captura.err.lower()


class TestTratamentoErrosCLI:
    def test_retorna_codigo_1_para_configuracao_error_ao_criar_gerador(
        self,
        mocker: MockerFixture,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        mensagem = "Variável LLM_API_KEY não definida."
        mocker.patch(
            "cli.app.criar_gerador",
            side_effect=lambda **kwargs: _GerenciadorGeradorFake(
                erro_ao_entrar=ConfiguracaoError(mensagem)
            ),
        )

        codigo = main(["gerar-template", "a.docx", "b.xlsx", "--saida", "c.docx"])

        assert codigo == 1
        captura = capsys.readouterr()
        assert captura.out == ""
        assert f"Erro: {mensagem}" in captura.err
        assert "Traceback" not in captura.err

    @pytest.mark.parametrize(
        ("classe_erro", "mensagem"),
        [
            (GeradorTemplatesError, "Erro genérico de domínio."),
            (DocumentoError, "Arquivo .docx não encontrado."),
            (LLMError, "Falha de autenticação no provedor."),
            (ValidacaoMapeamentoError, "Coluna 'Inexistente' não existe na planilha."),
        ],
    )
    def test_retorna_codigo_1_e_fecha_contexto_quando_gerar_falha(
        self,
        mocker: MockerFixture,
        capsys: pytest.CaptureFixture[str],
        classe_erro: type[Exception],
        mensagem: str,
    ) -> None:
        instancias: list[_GerenciadorGeradorFake] = []

        def _fabricar(**kwargs: Any) -> _GerenciadorGeradorFake:
            fake = _GerenciadorGeradorFake(erro_ao_gerar=classe_erro(mensagem))
            instancias.append(fake)
            return fake

        mocker.patch("cli.app.criar_gerador", side_effect=_fabricar)

        codigo = main(["gerar-template", "a.docx", "b.xlsx", "--saida", "c.docx"])

        assert codigo == 1
        assert len(instancias) == 1
        assert instancias[0].entrou is True
        assert instancias[0].saiu is True
        captura = capsys.readouterr()
        assert captura.out == ""
        assert f"Erro: {mensagem}" in captura.err
        assert "Traceback" not in captura.err

    @pytest.mark.parametrize("excecao", [RuntimeError("falha inesperada"), ValueError("dado inválido")])
    def test_propaga_excecao_nao_dominio_e_fecha_contexto(
        self,
        mocker: MockerFixture,
        excecao: Exception,
    ) -> None:
        instancias: list[_GerenciadorGeradorFake] = []

        def _fabricar(**kwargs: Any) -> _GerenciadorGeradorFake:
            fake = _GerenciadorGeradorFake(erro_ao_gerar=excecao)
            instancias.append(fake)
            return fake

        mocker.patch("cli.app.criar_gerador", side_effect=_fabricar)

        with pytest.raises(type(excecao), match=str(excecao)):
            main(["gerar-template", "a.docx", "b.xlsx", "--saida", "c.docx"])

        assert len(instancias) == 1
        assert instancias[0].entrou is True
        assert instancias[0].saiu is True

    def test_retorna_codigo_130_e_fecha_contexto_quando_interrompido_em_gerar(
        self,
        mocker: MockerFixture,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        instancias: list[_GerenciadorGeradorFake] = []

        def _fabricar(**kwargs: Any) -> _GerenciadorGeradorFake:
            fake = _GerenciadorGeradorFake(erro_ao_gerar=KeyboardInterrupt())
            instancias.append(fake)
            return fake

        mocker.patch("cli.app.criar_gerador", side_effect=_fabricar)

        codigo = main(["gerar-template", "a.docx", "b.xlsx", "--saida", "c.docx"])

        assert codigo == 130
        assert len(instancias) == 1
        assert instancias[0].entrou is True
        assert instancias[0].saiu is True
        captura = capsys.readouterr()
        assert captura.out == ""
        assert "cancelad" in captura.err.lower() or "interrompid" in captura.err.lower()
        assert "Traceback" not in captura.err
