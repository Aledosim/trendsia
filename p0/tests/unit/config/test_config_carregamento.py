"""Testes unitários de carregamento, .env e precedência em infra/config.py."""

from dataclasses import FrozenInstanceError, fields
import os
from pathlib import Path
from typing import Protocol

import pytest

from gerador_templates.infra.config import ConfiguracaoLLM, carregar_configuracao_llm
from gerador_templates.infra.openai_client import OpenAILLMClient
from gerador_templates.nucleo.erros import ConfiguracaoError, GeradorTemplatesError


class _EscreverEnv(Protocol):
    def __call__(self, conteudo: str, nome: str = ".env") -> Path: ...


class TestContratosEModeloConfiguracaoLLM:
    def test_configuracao_error_herda_de_gerador_templates_error(self) -> None:
        assert issubclass(ConfiguracaoError, GeradorTemplatesError)

    def test_configuracao_llm_usa_padroes_institucionais_seguros(self) -> None:
        config = ConfiguracaoLLM(
            base_url="http://devel-llm.eastus.cloudapp.azure.com:31245/v1",
            api_key="chave-teste",
        )

        assert config.model == "qwen3.5:9b-q4_K_M"
        assert config.timeout == 300.0
        assert config.verify_ssl is True

    def test_configuracao_llm_e_imutavel(self) -> None:
        config = ConfiguracaoLLM(
            base_url="http://localhost:11434/v1",
            api_key="chave-teste",
            model="qwen3.5:9b-q4_K_M",
        )

        with pytest.raises(FrozenInstanceError):
            config.model = "outro-modelo"  # type: ignore[misc]

    def test_repr_nao_expoe_api_key(self) -> None:
        segredo = "sk-segredo-super-confidencial-12345"
        config = ConfiguracaoLLM(
            base_url="http://localhost:11434/v1",
            api_key=segredo,
        )

        assert segredo not in repr(config)

    def test_configuracao_llm_nao_expoe_variavel_auxiliar_de_porta_como_atributo_publico(
        self,
    ) -> None:
        nomes_campos = {campo.name for campo in fields(ConfiguracaoLLM)}

        assert nomes_campos == {
            "base_url",
            "api_key",
            "model",
            "timeout",
            "verify_ssl",
            "reasoning_effort",
        }

class TestCarregamentoPorVariaveisDeAmbiente:
    def test_le_de_environ_com_obrigatorias_e_aplica_padroes_para_opcionais(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-local",
            }
        )

        assert config == ConfiguracaoLLM(
            base_url="http://localhost:11434/v1",
            api_key="chave-local",
            model="qwen3.5:9b-q4_K_M",
            timeout=300.0,
            verify_ssl=True,
        )

    def test_le_de_environ_todas_as_variaveis_customizadas(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "https://api.provedor.exemplo/v1",
                "LLM_API_KEY": "sk-custom-123",
                "LLM_MODEL": "llama3.1:8b",
                "LLM_TIMEOUT": "45.5",
                "LLM_VERIFY_SSL": "false",
                "LLM_REASONING_EFFORT": "low",
            }
        )

        assert config == ConfiguracaoLLM(
            base_url="https://api.provedor.exemplo/v1",
            api_key="sk-custom-123",
            model="llama3.1:8b",
            timeout=45.5,
            verify_ssl=False,
            reasoning_effort="low",
        )

    def test_remove_espacos_tabs_e_quebras_de_linha_nas_extremidades(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "  http://localhost:11434/v1  ",
                "LLM_API_KEY": "\tchave-com-espacos\n",
                "LLM_MODEL": "  qwen3.5:9b-q4_K_M  ",
                "LLM_TIMEOUT": " 120 ",
                "LLM_VERIFY_SSL": "  false  ",
                "LLM_REASONING_EFFORT": "  NONE\t",
            }
        )

        assert config == ConfiguracaoLLM(
            base_url="http://localhost:11434/v1",
            api_key="chave-com-espacos",
            model="qwen3.5:9b-q4_K_M",
            timeout=120.0,
            verify_ssl=False,
            reasoning_effort="none",
        )

    def test_usa_os_environ_por_padrao_quando_environ_omitido_e_sem_dotenv(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("LLM_BASE_URL", "http://localhost:11434/v1")
        monkeypatch.setenv("LLM_API_KEY", "chave-do-sistema")
        monkeypatch.setenv("LLM_MODEL", "modelo-ambiente")

        config = carregar_configuracao_llm()

        assert config == ConfiguracaoLLM(
            base_url="http://localhost:11434/v1",
            api_key="chave-do-sistema",
            model="modelo-ambiente",
            timeout=300.0,
            verify_ssl=True,
        )

    def test_configuracao_carregada_instancia_openai_llm_client(self) -> None:
        config = carregar_configuracao_llm(
            environ={
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
                "LLM_MODEL": "qwen3.5:9b-q4_K_M",
                "LLM_TIMEOUT": "60",
                "LLM_VERIFY_SSL": "false",
            }
        )

        client = OpenAILLMClient(
            base_url=config.base_url,
            api_key=config.api_key,
            model=config.model,
            timeout=config.timeout,
            verify_ssl=config.verify_ssl,
        )

        assert client.model == "qwen3.5:9b-q4_K_M"
        assert client.timeout == 60.0

class TestCarregamentoDeArquivoDotEnv:
    def test_carrega_configuracao_de_arquivo_env_explicito(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_BASE_URL=https://llm.exemplo.org/v1\n"
                "LLM_API_KEY=chave-do-arquivo\n"
                "LLM_MODEL=qwen3.5:9b-q4_K_M\n"
                "LLM_TIMEOUT=90\n"
                "LLM_VERIFY_SSL=false\n"
            ),
            nome="custom.env",
        )

        config = carregar_configuracao_llm(caminho_env=arquivo_env, environ={})

        assert config == ConfiguracaoLLM(
            base_url="https://llm.exemplo.org/v1",
            api_key="chave-do-arquivo",
            model="qwen3.5:9b-q4_K_M",
            timeout=90.0,
            verify_ssl=False,
        )

    def test_carrega_arquivo_env_do_diretorio_atual_quando_caminho_omitido(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        escrever_env(
            (
                "LLM_PROXY_PORT=40123\n"
                "LLM_API_KEY=chave-do-cwd\n"
            )
        )

        config = carregar_configuracao_llm()

        assert config == ConfiguracaoLLM(
            base_url="http://devel-llm.eastus.cloudapp.azure.com:40123/v1",
            api_key="chave-do-cwd",
            model="qwen3.5:9b-q4_K_M",
            timeout=300.0,
            verify_ssl=True,
        )

    def test_suporta_comentarios_linhas_em_branco_aspas_e_interpolacao_no_dotenv(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "# Configuração do gateway da LLM\n"
                "\n"
                "PORTA_CUSTOM=31245\n"
                'LLM_BASE_URL="http://devel-llm.eastus.cloudapp.azure.com:${PORTA_CUSTOM}/v1"\n'
                "LLM_API_KEY='sk-chave-entre-aspas'\n"
                "# Modelo padrão comentado\n"
                "# LLM_MODEL=qwen3.5:9b-q4_K_M\n"
            )
        )

        config = carregar_configuracao_llm(caminho_env=arquivo_env, environ={})

        assert config == ConfiguracaoLLM(
            base_url="http://devel-llm.eastus.cloudapp.azure.com:31245/v1",
            api_key="sk-chave-entre-aspas",
            model="qwen3.5:9b-q4_K_M",
            timeout=300.0,
            verify_ssl=True,
        )

    def test_leitura_de_dotenv_nao_escreve_em_os_environ(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "VARIAVEL_AUXILIAR=nao-deve-vazar\n"
                "LLM_BASE_URL=http://localhost:11434/v1\n"
                "LLM_API_KEY=chave-somente-arquivo\n"
                "LLM_MODEL=modelo-arquivo\n"
                "LLM_TIMEOUT=75\n"
                "LLM_VERIFY_SSL=false\n"
            )
        )
        ambiente_antes = dict(os.environ)

        config = carregar_configuracao_llm(caminho_env=arquivo_env)

        assert config.api_key == "chave-somente-arquivo"
        assert dict(os.environ) == ambiente_antes

    def test_rejeita_caminho_env_explicito_inexistente(
        self,
        ambiente_limpo: Path,
    ) -> None:
        caminho_inexistente = ambiente_limpo / "nao_existe.env"

        with pytest.raises(ConfiguracaoError, match="nao_existe.env"):
            carregar_configuracao_llm(
                caminho_env=caminho_inexistente,
                environ={
                    "LLM_BASE_URL": "http://localhost:11434/v1",
                    "LLM_API_KEY": "chave-teste",
                },
            )

    def test_rejeita_caminho_env_quando_aponta_para_diretorio(
        self,
        ambiente_limpo: Path,
    ) -> None:
        with pytest.raises(ConfiguracaoError) as exc_info:
            carregar_configuracao_llm(
                caminho_env=ambiente_limpo,
                environ={
                    "LLM_BASE_URL": "http://localhost:11434/v1",
                    "LLM_API_KEY": "chave-teste",
                },
            )

        assert "diret" in str(exc_info.value).lower()

    def test_rejeita_arquivo_env_com_bytes_invalidos_em_utf8(
        self,
        ambiente_limpo: Path,
    ) -> None:
        arquivo_invalido = ambiente_limpo / ".env"
        arquivo_invalido.write_bytes(b"LLM_API_KEY=\xff\xfe\n")

        with pytest.raises(ConfiguracaoError):
            carregar_configuracao_llm(caminho_env=arquivo_invalido)

    def test_traduz_os_error_ao_ler_arquivo_env_para_configuracao_error(
        self,
        escrever_env: _EscreverEnv,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        arquivo_env = escrever_env("LLM_API_KEY=chave-teste\n")

        def _falhar_leitura(*_args: object, **_kwargs: object) -> dict[str, str | None]:
            raise OSError("Permissão negada")

        monkeypatch.setattr("gerador_templates.infra.config.dotenv_values", _falhar_leitura)

        with pytest.raises(ConfiguracaoError):
            carregar_configuracao_llm(caminho_env=arquivo_env)

    def test_leitura_de_dotenv_usa_encoding_utf8_explicitamente(
        self,
        escrever_env: _EscreverEnv,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        arquivo_env = escrever_env(
            "LLM_BASE_URL=http://localhost:11434/v1\nLLM_API_KEY=chave-teste\n"
        )
        kwargs_capturados: dict[str, object] = {}

        def _espiar_dotenv_values(*_args: object, **kwargs: object) -> dict[str, str | None]:
            kwargs_capturados.update(kwargs)
            return {
                "LLM_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "chave-teste",
            }

        monkeypatch.setattr("gerador_templates.infra.config.dotenv_values", _espiar_dotenv_values)

        carregar_configuracao_llm(caminho_env=arquivo_env, environ={})

        assert kwargs_capturados.get("encoding") == "utf-8"

    def test_trata_chave_sem_sinal_de_igual_no_dotenv_como_vazia(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        env_opcional_sem_valor = escrever_env(
            (
                "LLM_BASE_URL=http://localhost:11434/v1\n"
                "LLM_API_KEY=chave-teste\n"
                "LLM_MODEL\n"
            ),
            nome="opcional_sem_igual.env",
        )
        config = carregar_configuracao_llm(caminho_env=env_opcional_sem_valor, environ={})
        assert config.model == "qwen3.5:9b-q4_K_M"

        env_obrigatoria_sem_valor = escrever_env(
            (
                "LLM_BASE_URL=http://localhost:11434/v1\n"
                "LLM_API_KEY\n"
            ),
            nome="obrigatoria_sem_igual.env",
        )
        with pytest.raises(ConfiguracaoError, match="LLM_API_KEY"):
            carregar_configuracao_llm(caminho_env=env_obrigatoria_sem_valor, environ={})

    def test_interpolacao_no_dotenv_nao_vaza_variaveis_de_os_environ_quando_environ_e_informado(
        self,
        escrever_env: _EscreverEnv,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("SEGREDO_DO_HOST", "valor-vazado-do-processo")
        arquivo_env = escrever_env(
            "LLM_BASE_URL=http://localhost:11434/v1\n"
            "LLM_API_KEY=${SEGREDO_DO_HOST}\n"
        )

        with pytest.raises(ConfiguracaoError, match="LLM_API_KEY"):
            carregar_configuracao_llm(caminho_env=arquivo_env, environ={})

    def test_interpolacao_no_dotenv_usa_variaveis_do_proprio_dotenv_e_do_environ_injetado(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            "HOST_LLM=http://localhost:11434\n"
            "LLM_BASE_URL=${HOST_LLM}/v1\n"
            "LLM_API_KEY=${CHAVE_INJETADA}\n"
        )

        config = carregar_configuracao_llm(
            caminho_env=arquivo_env,
            environ={"CHAVE_INJETADA": "chave-do-environ"},
        )

        assert config.base_url == "http://localhost:11434/v1"
        assert config.api_key == "chave-do-environ"

class TestPrecedenciaECombinacao:
    def test_variavel_de_ambiente_sobrescreve_valor_do_dotenv(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_BASE_URL=http://arquivo.exemplo/v1\n"
                "LLM_API_KEY=chave-arquivo\n"
                "LLM_MODEL=modelo-arquivo\n"
                "LLM_TIMEOUT=100\n"
                "LLM_VERIFY_SSL=true\n"
            )
        )

        config = carregar_configuracao_llm(
            caminho_env=arquivo_env,
            environ={
                "LLM_BASE_URL": "http://ambiente.exemplo/v1",
                "LLM_API_KEY": "chave-ambiente",
                "LLM_MODEL": "modelo-ambiente",
                "LLM_TIMEOUT": "25",
                "LLM_VERIFY_SSL": "false",
            },
        )

        assert config == ConfiguracaoLLM(
            base_url="http://ambiente.exemplo/v1",
            api_key="chave-ambiente",
            model="modelo-ambiente",
            timeout=25.0,
            verify_ssl=False,
        )

    def test_combina_variaveis_parciais_entre_dotenv_e_ambiente(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_PROXY_PORT=35000\n"
                "LLM_MODEL=modelo-do-arquivo\n"
            )
        )

        config = carregar_configuracao_llm(
            caminho_env=arquivo_env,
            environ={
                "LLM_API_KEY": "chave-do-ambiente",
                "LLM_TIMEOUT": "180",
            },
        )

        assert config == ConfiguracaoLLM(
            base_url="http://devel-llm.eastus.cloudapp.azure.com:35000/v1",
            api_key="chave-do-ambiente",
            model="modelo-do-arquivo",
            timeout=180.0,
            verify_ssl=True,
        )

    def test_porta_publica_no_ambiente_sobrescreve_base_url_do_dotenv(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_BASE_URL=http://arquivo.exemplo/v1\n"
                "LLM_API_KEY=chave-do-arquivo\n"
            )
        )

        config = carregar_configuracao_llm(
            caminho_env=arquivo_env,
            environ={"LLM_PROXY_PORT": "31245"},
        )

        assert config == ConfiguracaoLLM(
            base_url="http://devel-llm.eastus.cloudapp.azure.com:31245/v1",
            api_key="chave-do-arquivo",
            model="qwen3.5:9b-q4_K_M",
            timeout=300.0,
            verify_ssl=True,
        )

    def test_api_key_vazia_no_ambiente_nao_cai_silenciosamente_para_dotenv(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_BASE_URL=http://localhost:11434/v1\n"
                "LLM_API_KEY=chave-do-arquivo\n"
            )
        )

        with pytest.raises(ConfiguracaoError, match="LLM_API_KEY"):
            carregar_configuracao_llm(
                caminho_env=arquivo_env,
                environ={"LLM_API_KEY": ""},
            )

    def test_base_url_vazia_no_ambiente_nao_cai_silenciosamente_para_dotenv(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_BASE_URL=http://arquivo.exemplo/v1\n"
                "LLM_PROXY_PORT=31245\n"
                "LLM_API_KEY=chave-do-arquivo\n"
            )
        )

        with pytest.raises(ConfiguracaoError, match="LLM_BASE_URL"):
            carregar_configuracao_llm(
                caminho_env=arquivo_env,
                environ={"LLM_BASE_URL": ""},
            )

    def test_porta_publica_vazia_no_ambiente_nao_cai_silenciosamente_para_dotenv(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_BASE_URL=http://arquivo.exemplo/v1\n"
                "LLM_PROXY_PORT=31245\n"
                "LLM_API_KEY=chave-do-arquivo\n"
            )
        )

        with pytest.raises(ConfiguracaoError, match="LLM_PROXY_PORT"):
            carregar_configuracao_llm(
                caminho_env=arquivo_env,
                environ={"LLM_PROXY_PORT": ""},
            )

    def test_base_url_explicita_no_dotenv_tem_precedencia_sobre_porta_no_dotenv(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_PROXY_PORT=31245\n"
                "LLM_BASE_URL=http://localhost:11434/v1\n"
                "LLM_API_KEY=chave-do-arquivo\n"
            )
        )

        config = carregar_configuracao_llm(caminho_env=arquivo_env, environ={})

        assert config.base_url == "http://localhost:11434/v1"

    def test_variaveis_opcionais_vazias_no_ambiente_sobrescrevem_dotenv_com_padroes(
        self,
        escrever_env: _EscreverEnv,
    ) -> None:
        arquivo_env = escrever_env(
            (
                "LLM_BASE_URL=http://localhost:11434/v1\n"
                "LLM_API_KEY=chave-do-arquivo\n"
                "LLM_MODEL=modelo-arquivo\n"
                "LLM_TIMEOUT=45\n"
                "LLM_VERIFY_SSL=false\n"
            )
        )

        config = carregar_configuracao_llm(
            caminho_env=arquivo_env,
            environ={
                "LLM_MODEL": "",
                "LLM_TIMEOUT": "  ",
                "LLM_VERIFY_SSL": "",
            },
        )

        assert config.model == "qwen3.5:9b-q4_K_M"
        assert config.timeout == 300.0
        assert config.verify_ssl is True
