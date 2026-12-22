"""Testes unitários de retentativas e propagação de erros do GeradorTemplates."""

from pathlib import Path

import pytest

from gerador_templates.nucleo.contratos import EtapaGeracao, ResultadoGeracao
from gerador_templates.nucleo.erros import DocumentoError, LLMError, ValidacaoMapeamentoError
from gerador_templates.nucleo.gerador import GeradorTemplates
from tests.unit.gerador.fakes import CenarioEntrada, ChamadaExtrator, ChamadaSalvamento, criar_cenario, criar_dependencias


class TestRetentativasDeValidacao:
    def test_retenta_apos_erro_de_validacao_reenviando_motivo_ao_extrator(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        motivo = "Coluna 'Cliente' não existe na planilha."
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            respostas_extrator=['{"Carla Mendes": "Cliente"}', cenario.resposta_bruta],
            resultados_validador=[
                ValidacaoMapeamentoError(motivo),
                cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
        )

        resultado = gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert len(repo.leituras_docx) == 1
        assert len(repo.leituras_planilha) == 1
        assert [c.erro_anterior for c in extrator.chamadas] == [None, motivo]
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
            tentativas_utilizadas=2,
        )

    def test_recupera_na_ultima_tentativa_permitida(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            respostas_extrator=["invalida_1", "invalida_2", cenario.resposta_bruta],
            resultados_validador=[
                ValidacaoMapeamentoError("JSON malformado"),
                ValidacaoMapeamentoError("Mapeamento vazio"),
                cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
        )

        resultado = gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert [c.erro_anterior for c in extrator.chamadas] == [
            None,
            "JSON malformado",
            "Mapeamento vazio",
        ]
        assert resultado.tentativas_utilizadas == 3
        assert len(repo.salvamentos) == 1

    def test_esgota_retentativas_de_validacao_e_propaga_erro_sem_salvar(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            respostas_extrator=["invalida_1", "invalida_2"],
            resultados_validador=[
                ValidacaoMapeamentoError("primeiro erro"),
                ValidacaoMapeamentoError("erro final persistente"),
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=2,
        )

        with pytest.raises(ValidacaoMapeamentoError, match="erro final persistente"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert len(extrator.chamadas) == 2
        assert len(validador.chamadas) == 2
        assert repo.salvamentos == []

    def test_nao_retenta_quando_max_tentativas_e_um(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            respostas_extrator=["{}"],
            resultados_validador=[ValidacaoMapeamentoError("Mapeamento vazio.")],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=1,
            on_progresso=registro.registrar_progresso,
        )

        with pytest.raises(ValidacaoMapeamentoError, match="Mapeamento vazio"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert len(extrator.chamadas) == 1
        assert len(validador.chamadas) == 1
        assert repo.salvamentos == []
        assert registro.notificacoes_da_etapa(EtapaGeracao.RETENTATIVA_VALIDACAO) == []

    def test_usa_mensagem_padrao_quando_erro_de_validacao_esta_vazio(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            respostas_extrator=["resposta_ruim", cenario.resposta_bruta],
            resultados_validador=[
                ValidacaoMapeamentoError("   "),
                cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=2,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert extrator.chamadas[1].erro_anterior == "Erro de validação no mapeamento."
        notificacoes_retentativa = registro.notificacoes_da_etapa(
            EtapaGeracao.RETENTATIVA_VALIDACAO
        )
        assert len(notificacoes_retentativa) == 1
        assert "Erro de validação no mapeamento." in notificacoes_retentativa[0].mensagem

    def test_trunca_erro_anterior_muito_longo_na_retentativa_e_na_notificacao(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        erro_gigante = "Trecho '" + ("x" * 2000) + "' não encontrado no texto base."
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            respostas_extrator=["resposta_ruim", cenario.resposta_bruta],
            resultados_validador=[
                ValidacaoMapeamentoError(erro_gigante),
                cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=2,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        erro_reenviado = extrator.chamadas[1].erro_anterior
        assert erro_reenviado is not None
        assert len(erro_reenviado) <= 500
        assert erro_reenviado.endswith("...")
        notificacoes_retentativa = registro.notificacoes_da_etapa(
            EtapaGeracao.RETENTATIVA_VALIDACAO
        )
        assert len(notificacoes_retentativa) == 1
        assert len(notificacoes_retentativa[0].mensagem) <= 600

    def test_llm_error_durante_retentativa_de_validacao_propaga_imediatamente(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            respostas_extrator=[
                "resposta_invalida",
                LLMError("Serviço da LLM indisponível após retentativas HTTP."),
            ],
            resultados_validador=[ValidacaoMapeamentoError("JSON inválido.")],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
        )

        with pytest.raises(LLMError, match="indisponível"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert len(extrator.chamadas) == 2
        assert len(validador.chamadas) == 1
        assert repo.salvamentos == []


class TestPropagacaoDeErrosSemRetentativa:
    def test_erro_leitura_docx_propaga_imediatamente(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            erro_ler_docx=DocumentoError("Arquivo .docx não encontrado."),
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        with pytest.raises(DocumentoError, match="não encontrado"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert repo.leituras_docx == [cenario.docx_entrada]
        assert repo.leituras_planilha == []
        assert extrator.chamadas == []
        assert validador.chamadas == []
        assert repo.salvamentos == []

    def test_erro_leitura_planilha_propaga_imediatamente(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            erro_ler_planilha=DocumentoError("Coluna da planilha contém espaços em branco."),
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        with pytest.raises(DocumentoError, match="espaços em branco"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert repo.leituras_docx == [cenario.docx_entrada]
        assert repo.leituras_planilha == [cenario.xlsx_entrada]
        assert extrator.chamadas == []
        assert validador.chamadas == []
        assert repo.salvamentos == []

    def test_llm_error_do_extrator_nao_dispara_retentativa_de_validacao(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            respostas_extrator=[LLMError("Falha de autenticação (HTTP 401).")],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
        )

        with pytest.raises(LLMError, match="401"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert len(extrator.chamadas) == 1
        assert validador.chamadas == []
        assert repo.salvamentos == []

    def test_erro_ao_salvar_template_propaga_sem_rechamar_extrator(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(
            cenario,
            erro_salvar=DocumentoError("Sem permissão de escrita no diretório de saída."),
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
        )

        with pytest.raises(DocumentoError, match="Sem permissão"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert len(extrator.chamadas) == 1
        assert len(validador.chamadas) == 1
        assert len(repo.salvamentos) == 1

    def test_reuso_apos_falha_definitiva_nao_vaza_erro_anterior_para_proxima_execucao(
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
                "resposta_invalida_1",
                "resposta_invalida_2",
                outro_cenario.resposta_bruta,
            ],
            resultados_validador=[
                ValidacaoMapeamentoError("erro 1"),
                ValidacaoMapeamentoError("erro definitivo"),
                outro_cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=2,
        )

        with pytest.raises(ValidacaoMapeamentoError, match="erro definitivo"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        resultado_2 = gerador.gerar(
            outro_cenario.docx_entrada,
            outro_cenario.xlsx_entrada,
            outro_cenario.docx_saida,
        )

        assert extrator.chamadas == [
            ChamadaExtrator(cenario.texto_base, cenario.dados_planilha, erro_anterior=None),
            ChamadaExtrator(cenario.texto_base, cenario.dados_planilha, erro_anterior="erro 1"),
            ChamadaExtrator(
                outro_cenario.texto_base,
                outro_cenario.dados_planilha,
                erro_anterior=None,
            ),
        ]
        assert resultado_2.tentativas_utilizadas == 1

    def test_excecao_em_on_progresso_propaga_sem_executar_etapa_seguinte(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)

        def callback_com_falha(etapa: EtapaGeracao, _mensagem: str) -> None:
            if etapa == EtapaGeracao.LEITURA_DOCX:
                raise RuntimeError("Falha ao atualizar terminal")

        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=callback_com_falha,
        )

        with pytest.raises(RuntimeError, match="Falha ao atualizar terminal"):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert repo.leituras_docx == [cenario.docx_entrada]
        assert repo.leituras_planilha == []
        assert extrator.chamadas == []
        assert repo.salvamentos == []

    def test_rejeita_docx_saida_igual_a_docx_entrada_antes_de_chamar_extrator(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        with pytest.raises(DocumentoError):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_entrada)

        assert extrator.chamadas == []
        assert repo.salvamentos == []

    def test_rejeita_docx_saida_diretorio_existente_antes_de_chamar_extrator(
        self,
        cenario: CenarioEntrada,
        tmp_path: Path,
    ) -> None:
        repo, extrator, validador, _ = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        with pytest.raises(DocumentoError):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, tmp_path)

        assert extrator.chamadas == []
        assert repo.salvamentos == []
