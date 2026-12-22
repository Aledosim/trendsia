"""Testes unitários das notificações de progresso do GeradorTemplates."""

import pytest

from gerador_templates.nucleo.contratos import EtapaGeracao
from gerador_templates.nucleo.erros import DocumentoError, ValidacaoMapeamentoError
from gerador_templates.nucleo.gerador import GeradorTemplates
from tests.unit.gerador.fakes import CenarioEntrada, NotificacaoProgresso, criar_dependencias


class TestNotificacoesDeProgresso:
    def test_emite_sequencia_exata_de_etapas_no_fluxo_principal(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert [n.etapa for n in registro.notificacoes()] == [
            EtapaGeracao.LEITURA_DOCX,
            EtapaGeracao.LEITURA_PLANILHA,
            EtapaGeracao.EXTRACAO_MAPEAMENTO,
            EtapaGeracao.VALIDACAO_MAPEAMENTO,
            EtapaGeracao.GRAVACAO_TEMPLATE,
        ]

    def test_notifica_leitura_dos_arquivos_apos_ler_cada_entrada(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        apos_docx = registro.notificacoes_entre(
            "documentos.ler_docx",
            "documentos.ler_planilha",
        )
        apos_xlsx = registro.notificacoes_entre(
            "documentos.ler_planilha",
            "extrator.extrair",
        )

        assert any(
            n.etapa == EtapaGeracao.LEITURA_DOCX
            and cenario.docx_entrada.name.lower() in n.mensagem.lower()
            for n in apos_docx
        )
        assert any(
            n.etapa == EtapaGeracao.LEITURA_PLANILHA
            and cenario.xlsx_entrada.name.lower() in n.mensagem.lower()
            for n in apos_xlsx
        )

    def test_notifica_analise_antes_de_chamar_extrator(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        antes_extrator = registro.notificacoes_antes_de("extrator.extrair")
        assert any(
            n.etapa == EtapaGeracao.EXTRACAO_MAPEAMENTO
            and ("analis" in n.mensagem.lower() or "gerando" in n.mensagem.lower())
            for n in antes_extrator
        )

    def test_notifica_resumo_dos_campos_mapeados_apos_validacao(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        apos_validacao = registro.notificacoes_entre(
            "validador.validar",
            "documentos.salvar_template",
        )
        resumos = [
            n.mensagem.lower()
            for n in apos_validacao
            if n.etapa == EtapaGeracao.VALIDACAO_MAPEAMENTO
        ]
        assert resumos
        texto_resumo = "\n".join(resumos)
        for trecho, coluna in cenario.mapeamento_esperado.items():
            assert trecho.lower() in texto_resumo
            assert coluna.lower() in texto_resumo

    def test_notifica_caminho_de_saida_somente_apos_salvar_template(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        apos_salvar = registro.notificacoes_apos("documentos.salvar_template")
        antes_salvar = registro.notificacoes_antes_de("documentos.salvar_template")
        assert not any(n.etapa == EtapaGeracao.GRAVACAO_TEMPLATE for n in antes_salvar)
        assert any(
            n.etapa == EtapaGeracao.GRAVACAO_TEMPLATE
            and str(cenario.docx_saida).lower() in n.mensagem.lower()
            for n in apos_salvar
        )

    def test_notifica_progresso_em_retentativa_de_validacao(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        motivo_falha = "Trecho 'XPTO' não encontrado no texto base."
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            respostas_extrator=["resposta_ruim", cenario.resposta_bruta],
            resultados_validador=[
                ValidacaoMapeamentoError(motivo_falha),
                cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        entre_validacao_e_retentativa = registro.notificacoes_entre(
            "validador.validar",
            "extrator.extrair",
            vez_inicio=1,
            vez_fim=2,
        )
        assert any(
            n.etapa == EtapaGeracao.RETENTATIVA_VALIDACAO
            and "xpto" in n.mensagem.lower()
            and "3" in n.mensagem
            for n in entre_validacao_e_retentativa
        )

    def test_emite_sequencia_exata_de_etapas_com_retentativa_de_validacao(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            respostas_extrator=["resposta_ruim", cenario.resposta_bruta],
            resultados_validador=[
                ValidacaoMapeamentoError("Coluna 'Cliente' inexistente."),
                cenario.mapeamento_esperado,
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=3,
            on_progresso=registro.registrar_progresso,
        )

        gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert [n.etapa for n in registro.notificacoes()] == [
            EtapaGeracao.LEITURA_DOCX,
            EtapaGeracao.LEITURA_PLANILHA,
            EtapaGeracao.EXTRACAO_MAPEAMENTO,
            EtapaGeracao.RETENTATIVA_VALIDACAO,
            EtapaGeracao.VALIDACAO_MAPEAMENTO,
            EtapaGeracao.GRAVACAO_TEMPLATE,
        ]

    def test_nao_notifica_retentativa_ao_esgotar_ultima_tentativa(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            respostas_extrator=["ruim_1", "ruim_2"],
            resultados_validador=[
                ValidacaoMapeamentoError("erro 1"),
                ValidacaoMapeamentoError("erro 2 definitivo"),
            ],
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            max_tentativas=2,
            on_progresso=registro.registrar_progresso,
        )

        with pytest.raises(ValidacaoMapeamentoError):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert len(registro.notificacoes_da_etapa(EtapaGeracao.RETENTATIVA_VALIDACAO)) == 1
        assert registro.notificacoes_apos_ultima("validador.validar") == []

    def test_nao_emite_confirmacao_de_leitura_quando_ler_docx_falha(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            erro_ler_docx=DocumentoError("Arquivo corrompido"),
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        with pytest.raises(DocumentoError):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert registro.notificacoes_da_etapa(EtapaGeracao.LEITURA_DOCX) == []

    def test_nao_emite_confirmacao_de_leitura_quando_ler_planilha_falha(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            erro_ler_planilha=DocumentoError("Planilha vazia"),
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        with pytest.raises(DocumentoError):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert registro.notificacoes_da_etapa(EtapaGeracao.LEITURA_PLANILHA) == []

    def test_nao_emite_confirmacao_de_conclusao_quando_salvar_template_falha(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = criar_dependencias(
            cenario,
            erro_salvar=DocumentoError("Disco cheio"),
        )
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
            on_progresso=registro.registrar_progresso,
        )

        with pytest.raises(DocumentoError):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, cenario.docx_saida)

        assert registro.notificacoes_da_etapa(EtapaGeracao.GRAVACAO_TEMPLATE) == []
