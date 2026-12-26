"""Testes unitários de composição de URL, validação e conversão em infra/config.py."""

import pytest

from gerador_templates.infra.config import ConfiguracaoLLM, carregar_configuracao_llm
from gerador_templates.nucleo.erros import ConfiguracaoError


class TestComposicaoUrlInstitucional:
    def test_compoe_base_url_institucional_a_partir_da_porta_publica(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_API_KEY": "sk-proxy-institucional",
                "LLM_PROXY_PORT": "31245",
            }
        )

        assert config == ConfiguracaoLLM(
            base_url="http://devel-llm.eastus.cloudapp.azure.com:31245/v1",
            api_key="sk-proxy-institucional",
            model="qwen3.5:9b-q4_K_M",
            timeout=300.0,
            verify_ssl=True,
        )

    def test_base_url_explicita_tem_precedencia_sobre_porta_publica(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_PROXY_PORT": "31245",
                "LLM_API_KEY": "chave-local",
            }
        )

        assert config.base_url == "http://localhost:11434/v1"

    def test_base_url_explicita_ignora_porta_publica_invalida(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_PROXY_PORT": "abc",
                "LLM_API_KEY": "chave-local",
            }
        )

        assert config.base_url == "http://localhost:11434/v1"

    @pytest.mark.parametrize("porta_publica", ["1", "8080", "65535"])
    def test_aceita_portas_tcp_validas(self, porta_publica: str) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_API_KEY": "sk-proxy-institucional",
                "LLM_PROXY_PORT": porta_publica,
            }
        )

        assert config.base_url == (
            f"http://devel-llm.eastus.cloudapp.azure.com:{porta_publica}/v1"
        )

    def test_remove_espacos_tabs_e_quebras_de_linha_na_porta_publica(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_API_KEY": "sk-proxy-institucional",
                "LLM_PROXY_PORT": " \t31245\n ",
            }
        )

        assert config.base_url == "http://devel-llm.eastus.cloudapp.azure.com:31245/v1"

    @pytest.mark.parametrize(
        "porta_invalida",
        ["0", "-1", "65536", "80.5", "abc", "+8080", "1_000", "³", "٨٠٨٠"],
    )
    def test_rejeita_porta_publica_invalida(self, porta_invalida: str) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_PROXY_PORT"):
            carregar_configuracao_llm(
                environ={
                    "LLM_API_KEY": "sk-proxy-institucional",
                    "LLM_PROXY_PORT": porta_invalida,
                }
            )

    def test_rejeita_quando_nem_base_url_nem_porta_publica_foram_informadas(self) -> None:
        with pytest.raises(ConfiguracaoError) as exc_info:
            carregar_configuracao_llm(environ={"LLM_API_KEY": "chave-teste"})

        mensagem = str(exc_info.value)
        assert "LLM_BASE_URL" in mensagem
        assert "LLM_PROXY_PORT" in mensagem

class TestValidacaoCamposObrigatoriosEBaseURL:
    def test_rejeita_api_key_ausente(self) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_API_KEY"):
            carregar_configuracao_llm(
                environ={"LLM_BASE_URL": "http://localhost:11434/v1"}
            )

    @pytest.mark.parametrize("api_key", ["", "   ", "\t\n"])
    def test_rejeita_api_key_vazia_ou_em_branco(self, api_key: str) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_API_KEY"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": "http://localhost:11434/v1",
                    "LLM_API_KEY": api_key,
                }
            )

    def test_lista_todas_as_configuracoes_obrigatorias_ausentes_na_mensagem(self) -> None:
        with pytest.raises(ConfiguracaoError) as exc_info:
            carregar_configuracao_llm(environ={})

        mensagem = str(exc_info.value)
        assert "LLM_BASE_URL" in mensagem
        assert "LLM_API_KEY" in mensagem

    @pytest.mark.parametrize("base_url_vazia", ["", "   "])
    def test_rejeita_base_url_vazia_ou_em_branco_sem_porta_publica(
        self,
        base_url_vazia: str,
    ) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_BASE_URL"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": base_url_vazia,
                    "LLM_API_KEY": "chave-teste",
                }
            )

    @pytest.mark.parametrize("base_url_vazia", ["", "   "])
    def test_rejeita_base_url_vazia_ou_em_branco_mesmo_com_porta_publica(
        self,
        base_url_vazia: str,
    ) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_BASE_URL"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": base_url_vazia,
                    "LLM_PROXY_PORT": "31245",
                    "LLM_API_KEY": "chave-teste",
                }
            )

    @pytest.mark.parametrize(
        "url_invalida",
        [
            "localhost:11434/v1",
            "ftp://servidor.local/v1",
            "http://",
            "https://",
            "http://:8080/v1",
            "http://localhost:0/v1",
            "http://localhost:99999/v1",
            "http://localhost:abc/v1",
            "http://host com espaco/v1",
            "http://localhost:11434/v1 beta",
            "http://[::1",
            "http://localhost:11434/v1?x=1",
            "http://localhost:11434/v1#secao",
            "http://localhost:11434/v1?x=1#y",
            "http://localhost:11434/v1\x00a",
            "http://localhost:11434\x07/v1",
            "apenas-texto",
        ],
    )
    def test_rejeita_base_url_invalida(self, url_invalida: str) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_BASE_URL"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": url_invalida,
                    "LLM_API_KEY": "chave-teste",
                }
            )

    @pytest.mark.parametrize(
        "api_key_invalida",
        [
            "chave-ação",
            "chave\nlinha",
            "chave\r\nlinha",
        ],
    )
    def test_rejeita_api_key_nao_ascii_ou_com_quebra_de_linha(
        self,
        api_key_invalida: str,
    ) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_API_KEY"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": "http://localhost:11434/v1",
                    "LLM_API_KEY": api_key_invalida,
                }
            )

    @pytest.mark.parametrize(
        "url_valida",
        [
            "http://localhost:11434",
            "https://api.exemplo.com",
            "http://localhost:11434/v1",
            "https://api.exemplo.com/v1",
            "http://127.0.0.1:8080/v1/",
        ],
    )
    def test_aceita_base_url_http_e_https_com_e_sem_v1(self, url_valida: str) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": url_valida,
                "LLM_API_KEY": "chave-teste",
            }
        )

        assert config.base_url == url_valida

class TestConversaoEValidacaoModeloTimeoutEVerifySSL:
    @pytest.mark.parametrize("valor_model", ["", "   "])
    def test_usa_modelo_padrao_quando_llm_model_vazio_ou_em_branco(
        self,
        valor_model: str,
    ) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_MODEL": valor_model,
            }
        )

        assert config.model == "qwen3.5:9b-q4_K_M"

    @pytest.mark.parametrize(
        ("valor_bruto", "esperado"),
        [
            ("30", 30.0),
            ("300", 300.0),
            ("45.5", 45.5),
            ("0.5", 0.5),
        ],
    )
    def test_converte_timeout_valido_para_float(
        self,
        valor_bruto: str,
        esperado: float,
    ) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_TIMEOUT": valor_bruto,
            }
        )

        assert isinstance(config.timeout, float)
        assert config.timeout == esperado

    @pytest.mark.parametrize("valor_timeout", ["", "   "])
    def test_usa_padrao_quando_timeout_vazio_ou_em_branco(
        self,
        valor_timeout: str,
    ) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_TIMEOUT": valor_timeout,
            }
        )

        assert config.timeout == 300.0

    @pytest.mark.parametrize(
        "timeout_invalido",
        ["0", "0.0", "-1", "-15.5", "abc", "30s", "nan", "inf", "-inf"],
    )
    def test_rejeita_timeout_invalido(self, timeout_invalido: str) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_TIMEOUT"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": "http://localhost:11434/v1",
                    "LLM_API_KEY": "chave-teste",
                    "LLM_TIMEOUT": timeout_invalido,
                }
            )

    @pytest.mark.parametrize(
        "valor_verdadeiro",
        ["true", "TRUE", "True", "1", "yes", "YES", "sim", "s", "S", "y", "Y"],
    )
    def test_converte_valores_verdadeiros_de_verify_ssl(
        self,
        valor_verdadeiro: str,
    ) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_VERIFY_SSL": valor_verdadeiro,
            }
        )

        assert config.verify_ssl is True

    @pytest.mark.parametrize(
        "valor_falso",
        ["false", "FALSE", "False", "0", "no", "NO", "nao", "não", "n", "N"],
    )
    def test_converte_valores_falsos_de_verify_ssl(self, valor_falso: str) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_VERIFY_SSL": valor_falso,
            }
        )

        assert config.verify_ssl is False

    @pytest.mark.parametrize("valor_ssl", ["", "   "])
    def test_usa_padrao_true_quando_verify_ssl_vazio_ou_em_branco(
        self,
        valor_ssl: str,
    ) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_VERIFY_SSL": valor_ssl,
            }
        )

        assert config.verify_ssl is True

    @pytest.mark.parametrize("valor_invalido", ["flase", "talvez", "2", "-1", "ativo"])
    def test_rejeita_valor_desconhecido_em_verify_ssl(self, valor_invalido: str) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_VERIFY_SSL"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": "http://localhost:11434/v1",
                    "LLM_API_KEY": "chave-teste",
                    "LLM_VERIFY_SSL": valor_invalido,
                }
            )

    def test_usa_none_quando_reasoning_effort_nao_informado(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
            }
        )

        assert config.reasoning_effort is None

    @pytest.mark.parametrize("valor_effort", ["", "   "])
    def test_usa_none_quando_reasoning_effort_vazio_ou_em_branco(
        self,
        valor_effort: str,
    ) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_REASONING_EFFORT": valor_effort,
            }
        )

        assert config.reasoning_effort is None

    @pytest.mark.parametrize(
        ("valor_bruto", "esperado"),
        [("none", "none"), ("  Low ", "low"), ("HIGH", "high")],
    )
    def test_aceita_reasoning_effort_valido_e_normaliza(
        self,
        valor_bruto: str,
        esperado: str,
    ) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_REASONING_EFFORT": valor_bruto,
            }
        )

        assert config.reasoning_effort == esperado

    @pytest.mark.parametrize(
        "valor_invalido",
        ["low medium", "médio", "high\nnone", "\x00", "low\x1bhigh", "none\x7f"],
    )
    def test_rejeita_reasoning_effort_invalido(self, valor_invalido: str) -> None:
        with pytest.raises(ConfiguracaoError, match="LLM_REASONING_EFFORT"):
            carregar_configuracao_llm(
                environ={
                    "LLM_BASE_URL": "http://localhost:11434/v1",
                    "LLM_API_KEY": "chave-teste",
                    "LLM_REASONING_EFFORT": valor_invalido,
                }
            )
