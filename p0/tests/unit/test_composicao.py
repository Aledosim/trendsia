"""Testes unitários do Composition Root (composicao.py)."""

from types import TracebackType
from typing import Any, Self

import pytest
from pytest_mock import MockerFixture

from gerador_templates.composicao import criar_gerador
from gerador_templates.infra.config import ConfiguracaoLLM
from gerador_templates.nucleo.contratos import EtapaGeracao
from gerador_templates.nucleo.erros import ConfiguracaoError
from gerador_templates.nucleo.gerador import GeradorTemplates


def _criar_config_padrao(**sobrescritas: Any) -> ConfiguracaoLLM:
    dados: dict[str, Any] = {
        "base_url": "http://localhost:11434/v1",
        "api_key": "chave-teste",
        "model": "qwen3.5:9b-q4_K_M",
        "timeout": 120.0,
        "verify_ssl": False,
        "reasoning_effort": "low",
    }
    dados.update(sobrescritas)
    return ConfiguracaoLLM(**dados)


class _FakeOpenAIClient:
    """Fake/stub de OpenAILLMClient que registra parâmetros de criação e ciclo de vida."""

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs
        self.entrou = False
        self.saiu = False
        self.fechado = False
        self.excecao_no_exit: type[BaseException] | None = None

    def completar(self, system_prompt: str, user_prompt: str) -> str:
        return "{}"

    def close(self) -> None:
        self.fechado = True

    def __enter__(self) -> Self:
        self.entrou = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.saiu = True
        self.excecao_no_exit = exc_type
        self.close()


class TestResolucaoConfiguracao:
    def test_carrega_configuracao_quando_config_for_none(
        self,
        mocker: MockerFixture,
    ) -> None:
        config_carregada = _criar_config_padrao()
        mock_carregar = mocker.patch(
            "gerador_templates.composicao.carregar_configuracao_llm",
            return_value=config_carregada,
        )
        clientes_criados: list[_FakeOpenAIClient] = []

        def _fabricar_cliente(
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> _FakeOpenAIClient:
            cliente = _FakeOpenAIClient(
                base_url=base_url,
                api_key=api_key,
                model=model,
                **kwargs,
            )
            clientes_criados.append(cliente)
            return cliente

        mocker.patch("gerador_templates.composicao.OpenAILLMClient", side_effect=_fabricar_cliente)

        with criar_gerador() as gerador:
            assert isinstance(gerador, GeradorTemplates)

        mock_carregar.assert_called_once_with()
        assert len(clientes_criados) == 1
        assert clientes_criados[0].kwargs["base_url"] == config_carregada.base_url
        assert clientes_criados[0].kwargs["api_key"] == config_carregada.api_key
        assert clientes_criados[0].kwargs["model"] == config_carregada.model

    def test_usa_config_informada_sem_consultar_carregar_configuracao(
        self,
        mocker: MockerFixture,
    ) -> None:
        config = _criar_config_padrao(model="modelo-custom", reasoning_effort=None)
        mock_carregar = mocker.patch("gerador_templates.composicao.carregar_configuracao_llm")
        clientes_criados: list[_FakeOpenAIClient] = []

        def _fabricar_cliente(
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> _FakeOpenAIClient:
            cliente = _FakeOpenAIClient(
                base_url=base_url,
                api_key=api_key,
                model=model,
                **kwargs,
            )
            clientes_criados.append(cliente)
            return cliente

        mocker.patch("gerador_templates.composicao.OpenAILLMClient", side_effect=_fabricar_cliente)

        with criar_gerador(config) as gerador:
            assert isinstance(gerador, GeradorTemplates)

        mock_carregar.assert_not_called()
        assert len(clientes_criados) == 1
        assert clientes_criados[0].kwargs["model"] == "modelo-custom"
        assert clientes_criados[0].kwargs["reasoning_effort"] is None

    def test_propaga_configuracao_error_sem_instanciar_cliente_http(
        self,
        mocker: MockerFixture,
    ) -> None:
        mocker.patch(
            "gerador_templates.composicao.carregar_configuracao_llm",
            side_effect=ConfiguracaoError("LLM_API_KEY ausente"),
        )
        mock_client_cls = mocker.patch("gerador_templates.composicao.OpenAILLMClient")

        with pytest.raises(ConfiguracaoError, match="LLM_API_KEY"):
            with criar_gerador():
                pass

        mock_client_cls.assert_not_called()

    @pytest.mark.parametrize("config_invalida", ["invalido", 123, {"base_url": "http://x"}])
    def test_rejeita_config_com_tipo_invalido_antes_de_abrir_cliente(
        self,
        mocker: MockerFixture,
        config_invalida: Any,
    ) -> None:
        mock_client_cls = mocker.patch("gerador_templates.composicao.OpenAILLMClient")

        with pytest.raises(TypeError, match="ConfiguracaoLLM"):
            with criar_gerador(config_invalida):
                pass

        mock_client_cls.assert_not_called()


class TestWiringECallbacks:
    def test_conecta_todos_os_componentes_e_callbacks_nos_alvos_corretos(
        self,
        mocker: MockerFixture,
    ) -> None:
        config = _criar_config_padrao(
            base_url="https://llm.exemplo/v1",
            api_key="sk-segredo",
            model="qwen3.5:9b-q4_K_M",
            timeout=45.0,
            verify_ssl=True,
            reasoning_effort="medium",
        )
        chamadas_progresso: list[tuple[EtapaGeracao, str]] = []
        chamadas_retentativa: list[tuple[int, int, str]] = []

        def on_progresso(etapa: EtapaGeracao, mensagem: str) -> None:
            chamadas_progresso.append((etapa, mensagem))

        def on_retentativa(tentativa: int, maximo: int, motivo: str) -> None:
            chamadas_retentativa.append((tentativa, maximo, motivo))

        clientes_criados: list[_FakeOpenAIClient] = []

        def _fabricar_cliente(
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> _FakeOpenAIClient:
            cliente = _FakeOpenAIClient(
                base_url=base_url,
                api_key=api_key,
                model=model,
                **kwargs,
            )
            clientes_criados.append(cliente)
            return cliente

        mocker.patch("gerador_templates.composicao.OpenAILLMClient", side_effect=_fabricar_cliente)

        with criar_gerador(
            config,
            on_progresso=on_progresso,
            on_retentativa=on_retentativa,
            max_tentativas_validacao=4,
            max_tentativas_llm=2,
            max_amostras=8,
        ) as gerador:
            assert isinstance(gerador, GeradorTemplates)
            assert gerador.max_tentativas == 4
            assert gerador.on_progresso is on_progresso
            assert gerador._documentos.max_amostras == 8  # type: ignore[attr-defined]
            assert gerador._extrator._llm_client is clientes_criados[0]  # type: ignore[attr-defined]

        assert len(clientes_criados) == 1
        kwargs_cliente = clientes_criados[0].kwargs
        assert kwargs_cliente["base_url"] == "https://llm.exemplo/v1"
        assert kwargs_cliente["api_key"] == "sk-segredo"
        assert kwargs_cliente["model"] == "qwen3.5:9b-q4_K_M"
        assert kwargs_cliente["timeout"] == 45.0
        assert kwargs_cliente["verify_ssl"] is True
        assert kwargs_cliente["reasoning_effort"] == "medium"
        assert kwargs_cliente["max_tentativas"] == 2
        assert kwargs_cliente["on_retentativa"] is on_retentativa
        assert "on_progresso" not in kwargs_cliente


class TestCicloDeVidaEValidacoes:
    def test_fecha_cliente_ao_sair_normalmente_do_context_manager(
        self,
        mocker: MockerFixture,
    ) -> None:
        config = _criar_config_padrao()
        clientes_criados: list[_FakeOpenAIClient] = []

        def _fabricar_cliente(
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> _FakeOpenAIClient:
            cliente = _FakeOpenAIClient(
                base_url=base_url,
                api_key=api_key,
                model=model,
                **kwargs,
            )
            clientes_criados.append(cliente)
            return cliente

        mocker.patch("gerador_templates.composicao.OpenAILLMClient", side_effect=_fabricar_cliente)

        with criar_gerador(config):
            assert clientes_criados[0].entrou is True
            assert clientes_criados[0].fechado is False

        assert clientes_criados[0].saiu is True
        assert clientes_criados[0].fechado is True
        assert clientes_criados[0].excecao_no_exit is None

    def test_fecha_cliente_mesmo_quando_bloco_with_levanta_excecao(
        self,
        mocker: MockerFixture,
    ) -> None:
        config = _criar_config_padrao()
        clientes_criados: list[_FakeOpenAIClient] = []

        def _fabricar_cliente(
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> _FakeOpenAIClient:
            cliente = _FakeOpenAIClient(
                base_url=base_url,
                api_key=api_key,
                model=model,
                **kwargs,
            )
            clientes_criados.append(cliente)
            return cliente

        mocker.patch("gerador_templates.composicao.OpenAILLMClient", side_effect=_fabricar_cliente)

        with pytest.raises(RuntimeError, match="falha simulada"):
            with criar_gerador(config):
                raise RuntimeError("falha simulada")

        assert clientes_criados[0].saiu is True
        assert clientes_criados[0].fechado is True
        assert clientes_criados[0].excecao_no_exit is RuntimeError

    def test_fecha_cliente_se_construcao_do_gerador_falhar(
        self,
        mocker: MockerFixture,
    ) -> None:
        config = _criar_config_padrao()
        clientes_criados: list[_FakeOpenAIClient] = []

        def _fabricar_cliente(
            base_url: str,
            api_key: str,
            model: str,
            **kwargs: Any,
        ) -> _FakeOpenAIClient:
            cliente = _FakeOpenAIClient(
                base_url=base_url,
                api_key=api_key,
                model=model,
                **kwargs,
            )
            clientes_criados.append(cliente)
            return cliente

        mocker.patch("gerador_templates.composicao.OpenAILLMClient", side_effect=_fabricar_cliente)

        with pytest.raises(ValueError, match="max_tentativas"):
            with criar_gerador(config, max_tentativas_validacao=0):
                pass

        assert len(clientes_criados) == 1
        assert clientes_criados[0].saiu is True
        assert clientes_criados[0].fechado is True

    @pytest.mark.parametrize("max_amostras", [0, -1, True])
    def test_rejeita_max_amostras_invalido_antes_de_abrir_cliente_http(
        self,
        mocker: MockerFixture,
        max_amostras: Any,
    ) -> None:
        config = _criar_config_padrao()
        mock_client_cls = mocker.patch("gerador_templates.composicao.OpenAILLMClient")

        with pytest.raises((TypeError, ValueError), match="max_amostras"):
            with criar_gerador(config, max_amostras=max_amostras):
                pass

        mock_client_cls.assert_not_called()
