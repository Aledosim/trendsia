"""Testes unitários de contratos, parâmetros e fluxo principal do GeradorTemplates."""

import ast
from pathlib import Path
import sys
from typing import Any

import pytest

import gerador_templates.nucleo.gerador as modulo_gerador
from gerador_templates.nucleo.contratos import (
    ExtratorMapeamento,
    RepositorioDocumentos,
    ResultadoGeracao,
    ValidadorMapeamento,
)
from gerador_templates.nucleo.erros import GeradorTemplatesError, ValidacaoMapeamentoError
from gerador_templates.nucleo.gerador import GeradorTemplates
from tests.helpers import assert_satisfaz_protocolo
from tests.unit.gerador.fakes import (
    CenarioEntrada,
    ChamadaExtrator,
    ChamadaSalvamento,
    ChamadaValidador,
    FakeRepositorioDocumentos,
    criar_cenario,
    criar_dependencias,
)


class TestContratosEArquitetura:
    def test_fakes_satisfazem_protocolos_do_nucleo(self, cenario: CenarioEntrada) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)

        assert_satisfaz_protocolo(repo, RepositorioDocumentos)
        assert_satisfaz_protocolo(extrator, ExtratorMapeamento)
        assert_satisfaz_protocolo(validador, ValidadorMapeamento)

    def test_validacao_mapeamento_error_herda_de_gerador_templates_error(self) -> None:
        assert issubclass(ValidacaoMapeamentoError, GeradorTemplatesError)

    def test_modulos_do_nucleo_nao_importam_dependencias_externas(self) -> None:
        assert modulo_gerador.__file__ is not None
        pasta_nucleo = Path(modulo_gerador.__file__).resolve().parent
        arquivos_nucleo = sorted(pasta_nucleo.glob("*.py"))
        assert arquivos_nucleo

        modulos_raiz_permitidos = sys.stdlib_module_names | {"gerador_templates"}
        prefixos_internos_proibidos = (
            "gerador_templates.infra",
            "gerador_templates.cli",
            "gerador_templates.composicao",
        )

        for caminho_modulo in arquivos_nucleo:
            arvore = ast.parse(caminho_modulo.read_text(encoding="utf-8"))
            modulos_importados: set[str] = set()

            for no in ast.walk(arvore):
                if isinstance(no, ast.Import):
                    for alias in no.names:
                        modulos_importados.add(alias.name)
                elif isinstance(no, ast.ImportFrom):
                    assert no.level <= 1, (
                        f"Import relativo saindo de nucleo/ em {caminho_modulo.name}: "
                        f"level={no.level}, module={no.module}"
                    )
                    if no.module is not None:
                        modulos_importados.add(no.module)

            pacotes_raiz = {m.split(".")[0] for m in modulos_importados}
            pacotes_nao_permitidos = pacotes_raiz - modulos_raiz_permitidos
            assert not pacotes_nao_permitidos, (
                f"Dependência externa não permitida em {caminho_modulo.name}: "
                f"{sorted(pacotes_nao_permitidos)}"
            )
            assert not any(
                m == prefixo or m.startswith(f"{prefixo}.")
                for m in modulos_importados
                for prefixo in prefixos_internos_proibidos
            ), f"Import interno proibido em {caminho_modulo.name}: {modulos_importados}"


class TestValidacaoParametros:
    def test_usa_padroes_seguros(self, cenario: CenarioEntrada) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)

        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        assert gerador.max_tentativas == 3
        assert gerador.on_progresso is None

    def test_aceita_on_progresso_chamavel(self, cenario: CenarioEntrada) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)

        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        assert gerador.on_progresso == registro.registrar_progresso

    @pytest.mark.parametrize("max_tentativas", [0, -1])
    def test_rejeita_max_tentativas_valor_invalido(
        self,
        cenario: CenarioEntrada,
        max_tentativas: int,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)

        with pytest.raises(ValueError, match="max_tentativas"):
            GeradorTemplates(
                documentos=repo,
                extrator=extrator,
                validador=validador,
                max_tentativas=max_tentativas,
            )

    @pytest.mark.parametrize("max_tentativas", [1.5, "3", True, False, None])
    def test_rejeita_max_tentativas_tipo_invalido(
        self,
        cenario: CenarioEntrada,
        max_tentativas: Any,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)

        with pytest.raises(TypeError, match="max_tentativas"):
            GeradorTemplates(
                documentos=repo,
                extrator=extrator,
                validador=validador,
                max_tentativas=max_tentativas,
            )

    @pytest.mark.parametrize("on_progresso", ["texto", 123, True, False, object()])
    def test_rejeita_on_progresso_nao_chamavel(
        self,
        cenario: CenarioEntrada,
        on_progresso: Any,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)

        with pytest.raises(TypeError, match="on_progresso"):
            GeradorTemplates(
                documentos=repo,
                extrator=extrator,
                validador=validador,
                on_progresso=on_progresso,
            )

    def test_propriedades_de_configuracao_sao_somente_leitura(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=2,
            on_progresso=registro.registrar_progresso,
        )

        with pytest.raises(AttributeError):
            gerador.max_tentativas = 0  # type: ignore[misc]

        with pytest.raises(AttributeError):
            gerador.on_progresso = None  # type: ignore[misc]


class TestFluxoPrincipal:
    def test_orquestra_leitura_extracao_validacao_e_salvamento_na_ordem(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        resultado = gerador.gerar(
            docx_entrada=cenario.docx_entrada,
            xlsx_entrada=cenario.xlsx_entrada,
            docx_saida=cenario.docx_saida,
        )

        assert registro.metodos_chamados() == [
            "documentos.ler_docx",
            "documentos.ler_planilha",
            "extrator.extrair",
            "validador.validar",
            "documentos.salvar_template",
        ]
        assert repo.leituras_docx == [cenario.docx_entrada]
        assert repo.leituras_planilha == [cenario.xlsx_entrada]
        assert extrator.chamadas == [
            ChamadaExtrator(
                texto_base=cenario.texto_base,
                dados_planilha=cenario.dados_planilha,
                erro_anterior=None,
            )
        ]
        assert validador.chamadas == [
            ChamadaValidador(
                resposta_bruta=cenario.resposta_bruta,
                texto_base=cenario.texto_base,
                colunas=cenario.dados_planilha.colunas,
            )
        ]
        assert repo.salvamentos == [
            ChamadaSalvamento(
                caminho_entrada=cenario.docx_entrada,
                mapeamento=cenario.mapeamento_esperado,
                caminho_saida=cenario.docx_saida,
            )
        ]
        assert resultado == ResultadoGeracao(
            mapeamento=cenario.mapeamento_esperado,
            caminho_saida=cenario.docx_saida,
            tentativas_utilizadas=1,
        )

    def test_mutacao_do_mapeamento_em_salvar_template_nao_afeta_resultado(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)

        class _RepoQueMutaMapeamento(FakeRepositorioDocumentos):
            def salvar_template(
                self,
                caminho_entrada: Path,
                mapeamento: dict[str, str],
                caminho_saida: Path,
            ) -> None:
                super().salvar_template(caminho_entrada, mapeamento, caminho_saida)
                mapeamento["INJETADO"] = "Coluna_Injetada"
                mapeamento.pop("250", None)

        repo_mutante = _RepoQueMutaMapeamento(
            textos_docx=repo.textos_docx,
            planilhas_xlsx=repo.planilhas_xlsx,
            registro=repo.registro,
        )
        gerador = GeradorTemplates(
            documentos=repo_mutante,
            extrator=extrator,
            validador=validador,
        )

        resultado = gerador.gerar(
            docx_entrada=cenario.docx_entrada,
            xlsx_entrada=cenario.xlsx_entrada,
            docx_saida=cenario.docx_saida,
        )

        assert resultado.mapeamento == cenario.mapeamento_esperado

    def test_reuso_da_instancia_nao_vaza_erro_anterior_entre_execucoes(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        outro_cenario = criar_cenario(
            docx_entrada=Path("/entrada/contrato_rh.docx"),
            xlsx_entrada=Path("/entrada/colaboradores.xlsx"),
            docx_saida=Path("/saida/template_rh.docx"),
            texto_base="Colaborador Rafael Alves admitido no cargo Analista.",
            colunas=("Colaborador", "Cargo"),
            amostras=({"Colaborador": "Sofia Rocha", "Cargo": "Engenheira"},),
            resposta_bruta='{"Rafael Alves": "Colaborador", "Analista": "Cargo"}',
            mapeamento_esperado={"Rafael Alves": "Colaborador", "Analista": "Cargo"},
        )
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            cenarios_extras=(outro_cenario,),
            respostas_extrator=[
                "resposta_invalida",
                cenario.resposta_bruta,
                outro_cenario.resposta_bruta,
            ],
            resultados_validador=[
                ValidacaoMapeamentoError("Coluna 'Cliente' inexistente."),
                cenario.mapeamento_esperado,
                outro_cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
        )

        resultado_1 = gerador.gerar(
            cenario.docx_entrada,
            cenario.xlsx_entrada,
            cenario.docx_saida,
        )
        resultado_2 = gerador.gerar(
            outro_cenario.docx_entrada,
            outro_cenario.xlsx_entrada,
            outro_cenario.docx_saida,
        )

        assert extrator.chamadas == [
            ChamadaExtrator(cenario.texto_base, cenario.dados_planilha, erro_anterior=None),
            ChamadaExtrator(
                cenario.texto_base,
                cenario.dados_planilha,
                erro_anterior="Coluna 'Cliente' inexistente.",
            ),
            ChamadaExtrator(
                outro_cenario.texto_base,
                outro_cenario.dados_planilha,
                erro_anterior=None,
            ),
        ]
        assert resultado_1.tentativas_utilizadas == 2
        assert resultado_2.tentativas_utilizadas == 1
