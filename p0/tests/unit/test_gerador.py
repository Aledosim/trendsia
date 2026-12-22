"""Testes unitários isolados do orquestrador de domínio GeradorTemplates."""

import ast
from dataclasses import dataclass, field
from pathlib import Path
import sys
from typing import Any

import pytest

import gerador_templates.nucleo.gerador as modulo_gerador
from gerador_templates.nucleo.contratos import (
    DadosPlanilha,
    EtapaGeracao,
    ExtratorMapeamento,
    RepositorioDocumentos,
    ResultadoGeracao,
    ValidadorMapeamento,
)
from gerador_templates.nucleo.erros import (
    DocumentoError,
    GeradorTemplatesError,
    LLMError,
    ValidacaoMapeamentoError,
)
from gerador_templates.nucleo.gerador import GeradorTemplates
from tests.helpers import assert_satisfaz_protocolo


@dataclass(frozen=True)
class CenarioEntrada:
    """Dados sintéticos de entrada e saída desacoplados de arquivos externos."""

    docx_entrada: Path
    xlsx_entrada: Path
    docx_saida: Path
    texto_base: str
    dados_planilha: DadosPlanilha
    resposta_bruta: str
    mapeamento_esperado: dict[str, str]


@dataclass(frozen=True)
class ChamadaExtrator:
    """Argumentos recebidos por ExtratorMapeamento.extrair."""

    texto_base: str
    dados_planilha: DadosPlanilha
    erro_anterior: str | None


@dataclass(frozen=True)
class ChamadaValidador:
    """Argumentos recebidos por ValidadorMapeamento.validar."""

    resposta_bruta: str
    texto_base: str
    colunas: tuple[str, ...]


@dataclass(frozen=True)
class ChamadaSalvamento:
    """Argumentos recebidos por RepositorioDocumentos.salvar_template."""

    caminho_entrada: Path
    mapeamento: dict[str, str]
    caminho_saida: Path


@dataclass(frozen=True)
class NotificacaoProgresso:
    """Evento emitido pelo GeradorTemplates via on_progresso(etapa, mensagem)."""

    etapa: EtapaGeracao
    mensagem: str


@dataclass(frozen=True)
class _ChamadaMetodoFake:
    """Marco interno registrando qual método de dublê foi acionado."""

    metodo: str


@dataclass
class RegistroEventos:
    """Linha do tempo intercalando chamadas aos dublês e notificações de on_progresso."""

    itens: list[_ChamadaMetodoFake | NotificacaoProgresso] = field(default_factory=list)

    def registrar_chamada_metodo(self, metodo: str) -> None:
        self.itens.append(_ChamadaMetodoFake(metodo=metodo))

    def registrar_progresso(self, etapa: EtapaGeracao, mensagem: str) -> None:
        self.itens.append(NotificacaoProgresso(etapa=etapa, mensagem=mensagem))

    def metodos_chamados(self) -> list[str]:
        return [item.metodo for item in self.itens if isinstance(item, _ChamadaMetodoFake)]

    def notificacoes(self) -> list[NotificacaoProgresso]:
        return self._filtrar_notificacoes(self.itens)

    def notificacoes_da_etapa(self, etapa: EtapaGeracao) -> list[NotificacaoProgresso]:
        return [n for n in self.notificacoes() if n.etapa == etapa]

    def notificacoes_antes_de(self, metodo: str, *, vez: int = 1) -> list[NotificacaoProgresso]:
        indice = self._indice_metodo(metodo, vez=vez)
        return self._filtrar_notificacoes(self.itens[:indice])

    def notificacoes_apos(self, metodo: str, *, vez: int = 1) -> list[NotificacaoProgresso]:
        indice = self._indice_metodo(metodo, vez=vez)
        return self._filtrar_notificacoes(self.itens[indice + 1 :])

    def notificacoes_apos_ultima(self, metodo: str) -> list[NotificacaoProgresso]:
        indices = self._indices_metodo(metodo)
        assert indices, f"O método '{metodo}' não foi chamado. Chamados: {self.metodos_chamados()}"
        return self._filtrar_notificacoes(self.itens[indices[-1] + 1 :])

    def notificacoes_entre(
        self,
        metodo_inicio: str,
        metodo_fim: str,
        *,
        vez_inicio: int = 1,
        vez_fim: int = 1,
    ) -> list[NotificacaoProgresso]:
        """Retorna notificações emitidas entre a N-ésima chamada de metodo_inicio e a M-ésima de metodo_fim (1-based)."""
        inicio = self._indice_metodo(metodo_inicio, vez=vez_inicio)
        fim = self._indice_metodo(metodo_fim, vez=vez_fim)
        assert inicio < fim, (
            f"Esperava '{metodo_inicio}' (#{vez_inicio}) antes de '{metodo_fim}' (#{vez_fim}). "
            f"Chamados: {self.metodos_chamados()}"
        )
        return self._filtrar_notificacoes(self.itens[inicio + 1 : fim])

    def _filtrar_notificacoes(
        self,
        trecho: list[_ChamadaMetodoFake | NotificacaoProgresso],
    ) -> list[NotificacaoProgresso]:
        return [item for item in trecho if isinstance(item, NotificacaoProgresso)]

    def _indices_metodo(self, metodo: str) -> list[int]:
        return [
            i
            for i, item in enumerate(self.itens)
            if isinstance(item, _ChamadaMetodoFake) and item.metodo == metodo
        ]

    def _indice_metodo(self, metodo: str, *, vez: int) -> int:
        indices = self._indices_metodo(metodo)
        assert len(indices) >= vez, (
            f"O método '{metodo}' não atingiu a {vez}ª chamada. Chamados: {self.metodos_chamados()}"
        )
        return indices[vez - 1]


def criar_cenario(
    *,
    docx_entrada: Path = Path("/entrada/notificacao_base.docx"),
    xlsx_entrada: Path = Path("/entrada/pedidos_clientes.xlsx"),
    docx_saida: Path = Path("/saida/template_notificacao.docx"),
    texto_base: str = "Olá Carla Mendes, seu pedido PED-1042 no valor de 250 reais foi aprovado.",
    colunas: tuple[str, ...] = ("Nome_Cliente", "Codigo_Pedido", "Valor_Reais"),
    amostras: tuple[dict[str, object], ...] = (
        {"Nome_Cliente": "Bruno Lima", "Codigo_Pedido": "PED-2001", "Valor_Reais": 180},
        {"Nome_Cliente": "Marina Costa", "Codigo_Pedido": "PED-2002", "Valor_Reais": 420},
    ),
    resposta_bruta: str = (
        '{"Carla Mendes": "Nome_Cliente", "PED-1042": "Codigo_Pedido", "250": "Valor_Reais"}'
    ),
    mapeamento_esperado: dict[str, str] | None = None,
) -> CenarioEntrada:
    """Cria um cenário sintético facilmente customizável para qualquer domínio de teste."""
    mapeamento = (
        mapeamento_esperado
        if mapeamento_esperado is not None
        else {
            "Carla Mendes": "Nome_Cliente",
            "PED-1042": "Codigo_Pedido",
            "250": "Valor_Reais",
        }
    )
    return CenarioEntrada(
        docx_entrada=docx_entrada,
        xlsx_entrada=xlsx_entrada,
        docx_saida=docx_saida,
        texto_base=texto_base,
        dados_planilha=DadosPlanilha(colunas=colunas, amostras=amostras),
        resposta_bruta=resposta_bruta,
        mapeamento_esperado=mapeamento,
    )


@dataclass
class FakeRepositorioDocumentos:
    """Dublê em memória que implementa RepositorioDocumentos sem acessar o disco."""

    textos_docx: list[str]
    planilhas_xlsx: list[DadosPlanilha]
    erro_ler_docx: Exception | None = None
    erro_ler_planilha: Exception | None = None
    erro_salvar: Exception | None = None
    registro: RegistroEventos = field(default_factory=RegistroEventos)
    leituras_docx: list[Path] = field(default_factory=list)
    leituras_planilha: list[Path] = field(default_factory=list)
    salvamentos: list[ChamadaSalvamento] = field(default_factory=list)

    def ler_docx(self, caminho: Path) -> str:
        self.registro.registrar_chamada_metodo("documentos.ler_docx")
        self.leituras_docx.append(caminho)
        if self.erro_ler_docx is not None:
            raise self.erro_ler_docx
        if len(self.textos_docx) > 1:
            return self.textos_docx.pop(0)
        return self.textos_docx[0]

    def ler_planilha(self, caminho: Path) -> DadosPlanilha:
        self.registro.registrar_chamada_metodo("documentos.ler_planilha")
        self.leituras_planilha.append(caminho)
        if self.erro_ler_planilha is not None:
            raise self.erro_ler_planilha
        if len(self.planilhas_xlsx) > 1:
            return self.planilhas_xlsx.pop(0)
        return self.planilhas_xlsx[0]

    def salvar_template(
        self,
        caminho_entrada: Path,
        mapeamento: dict[str, str],
        caminho_saida: Path,
    ) -> None:
        self.registro.registrar_chamada_metodo("documentos.salvar_template")
        self.salvamentos.append(
            ChamadaSalvamento(
                caminho_entrada=caminho_entrada,
                mapeamento=dict(mapeamento),
                caminho_saida=caminho_saida,
            )
        )
        if self.erro_salvar is not None:
            raise self.erro_salvar


@dataclass
class FakeExtratorMapeamento:
    """Dublê em memória que implementa ExtratorMapeamento com fila de respostas ou erros."""

    respostas: list[str | Exception]
    registro: RegistroEventos = field(default_factory=RegistroEventos)
    chamadas: list[ChamadaExtrator] = field(default_factory=list)

    def extrair(
        self,
        texto_base: str,
        dados_planilha: DadosPlanilha,
        erro_anterior: str | None = None,
    ) -> str:
        self.registro.registrar_chamada_metodo("extrator.extrair")
        self.chamadas.append(
            ChamadaExtrator(
                texto_base=texto_base,
                dados_planilha=dados_planilha,
                erro_anterior=erro_anterior,
            )
        )
        if not self.respostas:
            raise AssertionError("FakeExtratorMapeamento chamado sem respostas configuradas.")
        item = self.respostas.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@dataclass
class FakeValidadorMapeamento:
    """Dublê em memória que implementa ValidadorMapeamento com fila de resultados ou erros."""

    resultados: list[dict[str, str] | Exception]
    registro: RegistroEventos = field(default_factory=RegistroEventos)
    chamadas: list[ChamadaValidador] = field(default_factory=list)

    def validar(
        self,
        resposta_bruta: str,
        texto_base: str,
        colunas: tuple[str, ...],
    ) -> dict[str, str]:
        self.registro.registrar_chamada_metodo("validador.validar")
        self.chamadas.append(
            ChamadaValidador(
                resposta_bruta=resposta_bruta,
                texto_base=texto_base,
                colunas=colunas,
            )
        )
        if not self.resultados:
            raise AssertionError("FakeValidadorMapeamento chamado sem resultados configurados.")
        item = self.resultados.pop(0)
        if isinstance(item, Exception):
            raise item
        return dict(item)


@pytest.fixture
def cenario() -> CenarioEntrada:
    return criar_cenario()


def _criar_dependencias(
    cenario: CenarioEntrada,
    *,
    cenarios_extras: tuple[CenarioEntrada, ...] = (),
    respostas_extrator: list[str | Exception] | None = None,
    resultados_validador: list[dict[str, str] | Exception] | None = None,
    erro_ler_docx: Exception | None = None,
    erro_ler_planilha: Exception | None = None,
    erro_salvar: Exception | None = None,
) -> tuple[
    FakeRepositorioDocumentos,
    FakeExtratorMapeamento,
    FakeValidadorMapeamento,
    RegistroEventos,
]:
    todos_cenarios = (cenario, *cenarios_extras)
    registro = RegistroEventos()
    repo = FakeRepositorioDocumentos(
        textos_docx=[c.texto_base for c in todos_cenarios],
        planilhas_xlsx=[c.dados_planilha for c in todos_cenarios],
        erro_ler_docx=erro_ler_docx,
        erro_ler_planilha=erro_ler_planilha,
        erro_salvar=erro_salvar,
        registro=registro,
    )
    extrator = FakeExtratorMapeamento(
        respostas=(
            list(respostas_extrator)
            if respostas_extrator is not None
            else [c.resposta_bruta for c in todos_cenarios]
        ),
        registro=registro,
    )
    validador = FakeValidadorMapeamento(
        resultados=(
            list(resultados_validador)
            if resultados_validador is not None
            else [c.mapeamento_esperado for c in todos_cenarios]
        ),
        registro=registro,
    )
    return repo, extrator, validador, registro


class TestContratosEArquitetura:
    def test_fakes_satisfazem_protocolos_do_nucleo(self, cenario: CenarioEntrada) -> None:
        repo, extrator, validador, _ = _criar_dependencias(cenario)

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
        repo, extrator, validador, _ = _criar_dependencias(cenario)

        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        assert gerador.max_tentativas == 3
        assert gerador.on_progresso is None

    def test_aceita_on_progresso_chamavel(self, cenario: CenarioEntrada) -> None:
        repo, extrator, validador, registro = _criar_dependencias(cenario)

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
        repo, extrator, validador, _ = _criar_dependencias(cenario)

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
        repo, extrator, validador, _ = _criar_dependencias(cenario)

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
        repo, extrator, validador, _ = _criar_dependencias(cenario)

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
        repo, extrator, validador, registro = _criar_dependencias(cenario)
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
        repo, extrator, validador, registro = _criar_dependencias(cenario)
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
        repo, extrator, validador, _ = _criar_dependencias(cenario)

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
        repo, extrator, validador, _ = _criar_dependencias(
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


class TestNotificacoesDeProgresso:
    def test_emite_sequencia_exata_de_etapas_no_fluxo_principal(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        repo, extrator, validador, registro = _criar_dependencias(cenario)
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
        repo, extrator, validador, registro = _criar_dependencias(cenario)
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
        repo, extrator, validador, registro = _criar_dependencias(cenario)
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
        repo, extrator, validador, registro = _criar_dependencias(cenario)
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
        repo, extrator, validador, registro = _criar_dependencias(cenario)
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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


class TestRetentativasDeValidacao:
    def test_retenta_apos_erro_de_validacao_reenviando_motivo_ao_extrator(
        self,
        cenario: CenarioEntrada,
    ) -> None:
        motivo = "Coluna 'Cliente' não existe na planilha."
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, registro = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(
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
        repo, extrator, validador, _ = _criar_dependencias(cenario)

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
        repo, extrator, validador, _ = _criar_dependencias(cenario)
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
        repo, extrator, validador, _ = _criar_dependencias(cenario)
        gerador = GeradorTemplates(
            documentos=repo,
            extrator=extrator,
            validador=validador,
        )

        with pytest.raises(DocumentoError):
            gerador.gerar(cenario.docx_entrada, cenario.xlsx_entrada, tmp_path)

        assert extrator.chamadas == []
        assert repo.salvamentos == []
