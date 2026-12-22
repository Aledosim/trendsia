"""Dublês em memória e registro de eventos para testes unitários do GeradorTemplates."""

from dataclasses import dataclass, field
from pathlib import Path

from gerador_templates.nucleo.contratos import DadosPlanilha, EtapaGeracao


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



def criar_dependencias(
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
