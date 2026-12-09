"""Testes de integração offline do fluxo completo (GeradorTemplates + prompts + validador + documentos)."""

from dataclasses import dataclass, field
import inspect
from pathlib import Path
from typing import get_protocol_members

import openpyxl
import pytest
from docx import Document
from docxtpl import DocxTemplate

from gerador_templates.infra.documentos import RepositorioDocumentosLocal
from gerador_templates.nucleo.contratos import (
    CallbackProgresso,
    EtapaGeracao,
    ExtratorMapeamento,
    LLMClient,
    RepositorioDocumentos,
    ValidadorMapeamento,
)
from gerador_templates.nucleo.erros import (
    DocumentoError,
    LLMError,
    ValidacaoMapeamentoError,
)
from gerador_templates.nucleo.gerador import GeradorTemplates
from gerador_templates.nucleo.prompts import ExtratorMapeamentoLLM
from gerador_templates.nucleo.validador import ValidadorMapeamentoJSON


@dataclass(frozen=True)
class ChamadaLLM:
    """Prompts reais recebidos pelo FakeLLMClient."""

    system_prompt: str
    user_prompt: str


@dataclass
class FakeLLMClient:
    """Cliente LLM em memória para testes de integração offline determinísticos."""

    respostas: list[str | Exception]
    chamadas: list[ChamadaLLM] = field(default_factory=list)

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        self.chamadas.append(ChamadaLLM(system_prompt=system_prompt, user_prompt=user_prompt))
        if not self.respostas:
            raise AssertionError("FakeLLMClient chamado sem respostas enfileiradas.")
        item = self.respostas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@dataclass(frozen=True)
class NotificacaoProgresso:
    """Notificação capturada via callback on_progresso."""

    etapa: EtapaGeracao
    mensagem: str


@dataclass(frozen=True)
class ArquivosCenario:
    """Caminhos de entrada e saída preparados em tmp_path para um cenário integrado."""

    docx_entrada: Path
    xlsx_entrada: Path
    docx_saida: Path


@pytest.fixture
def cenario(tmp_path: Path) -> ArquivosCenario:
    docx_entrada = criar_arquivo_docx(
        tmp_path / "recibo_base.docx",
        ["Recebemos de Luciana Prado a quantia de 320 reais referente a Consultoria."],
    )
    xlsx_entrada = criar_arquivo_xlsx(
        tmp_path / "recibos.xlsx",
        colunas=["Pagador", "Quantia", "Servico"],
        linhas=[
            ["André Teixeira", 750, "Treinamento"],
        ],
    )
    return ArquivosCenario(
        docx_entrada=docx_entrada,
        xlsx_entrada=xlsx_entrada,
        docx_saida=tmp_path / "template_recibo.docx",
    )


def _extrair_parametros(
    funcao: object,
    *,
    ignorar_self: bool = False,
) -> list[tuple[str, inspect._ParameterKind, object]]:
    """Extrai (nome, tipo_passagem, valor_padrao) dos parâmetros de um método."""
    parametros = list(inspect.signature(funcao).parameters.values())
    if ignorar_self:
        parametros = parametros[1:]

    assinatura: list[tuple[str, inspect._ParameterKind, object]] = []
    for parametro in parametros:
        assinatura.append((parametro.name, parametro.kind, parametro.default))
    return assinatura


def _assert_assinaturas_compativeis(
    implementacao: object,
    protocolo: type,
) -> None:
    """Valida que os métodos concretos têm os mesmos parâmetros, kinds e defaults do Protocol."""
    for nome_metodo in sorted(get_protocol_members(protocolo)):
        membro_protocolo = getattr(protocolo, nome_metodo)
        if not callable(membro_protocolo):
            continue

        params_protocolo = _extrair_parametros(membro_protocolo, ignorar_self=True)
        params_impl = _extrair_parametros(getattr(implementacao, nome_metodo))
        assert params_impl == params_protocolo, (
            f"Assinatura incompatível em {type(implementacao).__name__}.{nome_metodo}: "
            f"esperado {params_protocolo}, obtido {params_impl}"
        )


def criar_arquivo_docx(caminho: Path, paragrafos: list[str]) -> Path:
    doc = Document()
    for texto in paragrafos:
        doc.add_paragraph(texto)
    doc.save(str(caminho))
    return caminho


def criar_arquivo_xlsx(
    caminho: Path,
    colunas: list[str],
    linhas: list[list[object]],
) -> Path:
    workbook = openpyxl.Workbook()
    planilha = workbook.active
    assert planilha is not None
    planilha.append(colunas)
    for linha in linhas:
        planilha.append(linha)
    workbook.save(str(caminho))
    return caminho


def ler_paragrafos_docx(caminho: Path) -> list[str]:
    doc = Document(str(caminho))
    return [p.text for p in doc.paragraphs]


def renderizar_template_docx(
    caminho_template: Path,
    contexto: dict[str, object],
    caminho_destino: Path,
) -> list[str]:
    template = DocxTemplate(str(caminho_template))
    template.render(contexto)
    template.save(str(caminho_destino))
    return ler_paragrafos_docx(caminho_destino)


def criar_gerador_integrado(
    llm_client: FakeLLMClient,
    *,
    max_tentativas: int = 3,
    on_progresso: CallbackProgresso | None = None,
) -> GeradorTemplates:
    return GeradorTemplates(
        documentos=RepositorioDocumentosLocal(),
        extrator=ExtratorMapeamentoLLM(llm_client=llm_client),
        validador=ValidadorMapeamentoJSON(),
        max_tentativas=max_tentativas,
        on_progresso=on_progresso,
    )


class TestContratosColaboradoresReais:
    def test_colaboradores_concretos_satisfazem_protocolos_do_nucleo(self) -> None:
        llm_client = FakeLLMClient(respostas=[])
        repositorio = RepositorioDocumentosLocal()
        extrator = ExtratorMapeamentoLLM(llm_client=llm_client)
        validador = ValidadorMapeamentoJSON()

        assert isinstance(llm_client, LLMClient)
        assert isinstance(repositorio, RepositorioDocumentos)
        assert isinstance(extrator, ExtratorMapeamento)
        assert isinstance(validador, ValidadorMapeamento)

        _assert_assinaturas_compativeis(llm_client, LLMClient)
        _assert_assinaturas_compativeis(repositorio, RepositorioDocumentos)
        _assert_assinaturas_compativeis(extrator, ExtratorMapeamento)
        _assert_assinaturas_compativeis(validador, ValidadorMapeamento)


@pytest.mark.xfail(reason="Falta implementar", strict=True)
class TestFluxoIntegradoComArquivosReais:
    def test_gera_template_docx_limpando_resposta_llm_e_preservando_fronteiras_de_palavra(
        self,
        tmp_path: Path,
    ) -> None:
        paragrafos_originais = [
            "Prezado Roberto Martins, sua cota 5 do bloco 15 vence em 10/08/2026.",
            "Valor para pagamento: R$ 480,00.",
        ]
        docx_entrada = criar_arquivo_docx(tmp_path / "aviso_condominio.docx", paragrafos_originais)
        xlsx_entrada = criar_arquivo_xlsx(
            tmp_path / "cobrancas.xlsx",
            colunas=["Morador", "Numero_Cota", "Vencimento", "Valor"],
            linhas=[
                ["Helena Castro", 8, "15/09/2026", "R$ 510,00"],
                ["Marcos Dias", 3, "20/09/2026", "R$ 390,00"],
            ],
        )
        docx_saida = tmp_path / "template_condominio.docx"

        resposta_llm_com_raciocinio = (
            "<think>Identificando os campos variáveis no aviso...</think>\n"
            "```json\n"
            "{\n"
            '  "Roberto Martins": "Morador",\n'
            '  "5": "Numero_Cota",\n'
            '  "10/08/2026": "Vencimento",\n'
            '  "R$ 480,00": "Valor"\n'
            "}\n"
            "```"
        )
        llm_client = FakeLLMClient(respostas=[resposta_llm_com_raciocinio])
        gerador = criar_gerador_integrado(llm_client)

        resultado = gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert docx_saida.is_file()
        assert ler_paragrafos_docx(docx_saida) == [
            "Prezado {{ Morador }}, sua cota {{ Numero_Cota }} do bloco 15 vence em {{ Vencimento }}.",
            "Valor para pagamento: {{ Valor }}.",
        ]
        assert ler_paragrafos_docx(docx_entrada) == paragrafos_originais
        assert resultado.caminho_saida == docx_saida
        assert resultado.tentativas_utilizadas == 1

    def test_template_gerado_renderiza_linha_da_planilha_com_docxtpl(
        self,
        tmp_path: Path,
    ) -> None:
        colunas = ["Convidado", "Tema", "Sala"]
        linha: list[object] = ["Eduardo Nunes", "Arquitetura Hexagonal", 9]
        docx_entrada = criar_arquivo_docx(
            tmp_path / "convite_base.docx",
            [
                "Convidamos Patrícia Gomes para a palestra Inteligência Artificial na sala 4.",
            ],
        )
        xlsx_entrada = criar_arquivo_xlsx(
            tmp_path / "convidados.xlsx",
            colunas=colunas,
            linhas=[linha],
        )
        docx_saida = tmp_path / "template_convite.docx"
        llm_client = FakeLLMClient(
            respostas=[
                '{"Patrícia Gomes": "Convidado", "Inteligência Artificial": "Tema", "4": "Sala"}'
            ]
        )
        gerador = criar_gerador_integrado(llm_client)

        gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert docx_saida.is_file()
        paragrafos_renderizados = renderizar_template_docx(
            caminho_template=docx_saida,
            contexto=dict(zip(colunas, linha, strict=True)),
            caminho_destino=tmp_path / "convite_eduardo.docx",
        )
        assert paragrafos_renderizados == [
            "Convidamos Eduardo Nunes para a palestra Arquitetura Hexagonal na sala 9."
        ]

    def test_inclui_system_prompt_texto_colunas_e_amostras_reais_no_prompt(
        self,
        cenario: ArquivosCenario,
    ) -> None:
        llm_client = FakeLLMClient(
            respostas=[
                '{"Luciana Prado": "Pagador", "320": "Quantia", "Consultoria": "Servico"}'
            ]
        )
        gerador = criar_gerador_integrado(llm_client)

        gerador.gerar(
            cenario.docx_entrada,
            cenario.xlsx_entrada,
            cenario.docx_saida,
        )

        assert len(llm_client.chamadas) == 1
        chamada = llm_client.chamadas[0]
        assert chamada.system_prompt.strip() != ""
        assert "Luciana Prado" in chamada.user_prompt
        assert "320" in chamada.user_prompt
        assert "Consultoria" in chamada.user_prompt
        assert "Pagador" in chamada.user_prompt
        assert "Quantia" in chamada.user_prompt
        assert "Servico" in chamada.user_prompt
        assert "André Teixeira" in chamada.user_prompt
        assert "750" in chamada.user_prompt
        assert "Treinamento" in chamada.user_prompt

    def test_emite_todas_as_etapas_de_progresso_no_fluxo_integrado(
        self,
        cenario: ArquivosCenario,
    ) -> None:
        notificacoes: list[NotificacaoProgresso] = []
        llm_client = FakeLLMClient(
            respostas=[
                '{"Luciana Prado": "Pagador", "320": "Quantia", "Consultoria": "Servico"}'
            ]
        )
        gerador = criar_gerador_integrado(
            llm_client,
            on_progresso=lambda etapa, msg: notificacoes.append(NotificacaoProgresso(etapa, msg)),
        )

        gerador.gerar(
            cenario.docx_entrada,
            cenario.xlsx_entrada,
            cenario.docx_saida,
        )

        assert [n.etapa for n in notificacoes] == [
            EtapaGeracao.LEITURA_DOCX,
            EtapaGeracao.LEITURA_PLANILHA,
            EtapaGeracao.EXTRACAO_MAPEAMENTO,
            EtapaGeracao.VALIDACAO_MAPEAMENTO,
            EtapaGeracao.GRAVACAO_TEMPLATE,
        ]


@pytest.mark.xfail(reason="Falta implementar", strict=True)
class TestRetentativaIntegradaDeValidacao:
    def test_recupera_quando_llm_usa_coluna_inexistente_reenviando_erro_no_prompt(
        self,
        tmp_path: Path,
    ) -> None:
        docx_entrada = criar_arquivo_docx(
            tmp_path / "declaracao_base.docx",
            ["Declaramos que Gustavo Barros concluiu 40 horas."],
        )
        xlsx_entrada = criar_arquivo_xlsx(
            tmp_path / "participantes.xlsx",
            colunas=["Participante", "Carga_Horaria"],
            linhas=[["Camila Moura", 60]],
        )
        docx_saida = tmp_path / "template_declaracao.docx"
        notificacoes: list[NotificacaoProgresso] = []
        llm_client = FakeLLMClient(
            respostas=[
                '{"Gustavo Barros": "Nome_Participante", "40": "Carga_Horaria"}',
                '{"Gustavo Barros": "Participante", "40": "Carga_Horaria"}',
            ]
        )
        gerador = criar_gerador_integrado(
            llm_client,
            max_tentativas=3,
            on_progresso=lambda etapa, msg: notificacoes.append(NotificacaoProgresso(etapa, msg)),
        )

        resultado = gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert len(llm_client.chamadas) == 2
        assert "Nome_Participante" not in llm_client.chamadas[0].user_prompt
        assert "Nome_Participante" in llm_client.chamadas[1].user_prompt
        assert resultado.tentativas_utilizadas == 2
        assert any(n.etapa == EtapaGeracao.RETENTATIVA_VALIDACAO for n in notificacoes)
        assert docx_saida.is_file()
        assert ler_paragrafos_docx(docx_saida) == [
            "Declaramos que {{ Participante }} concluiu {{ Carga_Horaria }} horas."
        ]

    def test_esgota_retentativas_com_trecho_inexistente_sem_criar_arquivo_de_saida(
        self,
        tmp_path: Path,
    ) -> None:
        docx_entrada = criar_arquivo_docx(
            tmp_path / "declaracao_base.docx",
            ["Declaramos que Gustavo Barros concluiu 40 horas."],
        )
        xlsx_entrada = criar_arquivo_xlsx(
            tmp_path / "participantes.xlsx",
            colunas=["Participante", "Carga_Horaria"],
            linhas=[["Camila Moura", 60]],
        )
        docx_saida = tmp_path / "template_nao_deve_existir.docx"
        llm_client = FakeLLMClient(
            respostas=[
                '{"Trecho Inventado": "Participante"}',
                '{"Outro Trecho Ausente": "Participante"}',
            ]
        )
        gerador = criar_gerador_integrado(llm_client, max_tentativas=2)

        with pytest.raises(ValidacaoMapeamentoError):
            gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert len(llm_client.chamadas) == 2
        assert not docx_saida.exists()


@pytest.mark.xfail(reason="Falta implementar", strict=True)
class TestPropagacaoDeLLMErrorIntegrado:
    def test_propaga_llm_error_sem_retentar_e_sem_criar_arquivo_de_saida(
        self,
        tmp_path: Path,
    ) -> None:
        docx_entrada = criar_arquivo_docx(
            tmp_path / "declaracao_base.docx",
            ["Declaramos que Gustavo Barros concluiu 40 horas."],
        )
        xlsx_entrada = criar_arquivo_xlsx(
            tmp_path / "participantes.xlsx",
            colunas=["Participante", "Carga_Horaria"],
            linhas=[["Camila Moura", 60]],
        )
        docx_saida = tmp_path / "template_nao_deve_existir.docx"
        llm_client = FakeLLMClient(
            respostas=[LLMError("Falha de autenticação (HTTP 401).")]
        )
        gerador = criar_gerador_integrado(llm_client, max_tentativas=3)

        with pytest.raises(LLMError, match="401"):
            gerador.gerar(docx_entrada, xlsx_entrada, docx_saida)

        assert len(llm_client.chamadas) == 1
        assert not docx_saida.exists()


@pytest.mark.xfail(reason="Falta implementar", strict=True)
class TestValidacaoDeEntradaRealNoDisco:
    def test_rejeita_arquivo_docx_inexistente_sem_chamar_llm(
        self,
        tmp_path: Path,
    ) -> None:
        docx_inexistente = tmp_path / "ausente.docx"
        xlsx_entrada = criar_arquivo_xlsx(
            tmp_path / "dados.xlsx",
            colunas=["Participante"],
            linhas=[["Camila Moura"]],
        )
        docx_saida = tmp_path / "saida.docx"
        llm_client = FakeLLMClient(respostas=[])
        gerador = criar_gerador_integrado(llm_client)

        with pytest.raises(DocumentoError):
            gerador.gerar(docx_inexistente, xlsx_entrada, docx_saida)

        assert llm_client.chamadas == []
        assert not docx_saida.exists()

    def test_rejeita_planilha_com_espaco_no_nome_da_coluna_sem_chamar_llm(
        self,
        tmp_path: Path,
    ) -> None:
        docx_entrada = criar_arquivo_docx(
            tmp_path / "base.docx",
            ["Declaramos que Gustavo Barros participou do curso."],
        )
        xlsx_invalido = criar_arquivo_xlsx(
            tmp_path / "coluna_com_espaco.xlsx",
            colunas=["Nome Participante"],
            linhas=[["Camila Moura"]],
        )
        docx_saida = tmp_path / "saida.docx"
        llm_client = FakeLLMClient(respostas=[])
        gerador = criar_gerador_integrado(llm_client)

        with pytest.raises(DocumentoError):
            gerador.gerar(docx_entrada, xlsx_invalido, docx_saida)

        assert llm_client.chamadas == []
        assert not docx_saida.exists()
