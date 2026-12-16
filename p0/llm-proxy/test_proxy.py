"""Testes de integração do container llm-proxy."""

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

PROXY_DIR = Path(__file__).resolve().parent
IMAGE_NAME = os.environ.get("IMAGE_NAME", "llm-proxy:latest")
TEST_NET = "llm-proxy-test-net"
MOCK_CONTAINER = "llm-proxy-mock-upstream"
PROXY_CONTAINER = "llm-proxy-uut"
TEST_SECRET = "sk-proxy-test-0123456789abcdef0123456789abcdef0123456789abcdef"

MOCK_UPSTREAM_CONF = """\
server {
    listen 9001 ssl;
    server_name llm-internal.softex;

    ssl_certificate /mock/cert.pem;
    ssl_certificate_key /mock/key.pem;

    location = /v1/models {
        default_type application/json;
        return 200 '{"object":"list","data":[{"id":"qwen3.5:9b-q4_K_M"}],"received_auth":"$http_authorization","received_host":"$http_host"}\\n';
    }

    location = /v1/chat/completions {
        default_type application/json;
        return 200 '{"id":"chatcmpl-test","choices":[{"message":{"role":"assistant","content":"pong"}}],"received_auth":"$http_authorization"}\\n';
    }
}
"""


@dataclass
class ProxyEnv:
    """Ambiente isolado com o proxy e o upstream mock em execução."""

    base_url: str
    secret: str
    log_dir: Path

    def request(
        self,
        method: str,
        path: str,
        token: str | None = None,
        json_body: dict | None = None,
    ) -> tuple[int, str]:
        """Executa uma requisição HTTP ao proxy a partir da rede Docker isolada."""
        cmd = [
            "docker", "exec", MOCK_CONTAINER,
            "curl", "--noproxy", "*", "--connect-timeout", "2", "--max-time", "5",
            "-sS", "-X", method, "-w", "\n%{http_code}",
        ]
        if token is not None:
            cmd += ["-H", f"Authorization: Bearer {token}"]
        if json_body is not None:
            cmd += ["-H", "Content-Type: application/json", "-d", json.dumps(json_body)]
        cmd.append(f"{self.base_url}{path}")

        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        body, _, status = res.stdout.rpartition("\n")
        return int(status), body


def _cleanup_docker(tmp_dir: Path) -> None:
    """Remove containers, rede e diretório temporário usados nos testes."""
    for name in (PROXY_CONTAINER, MOCK_CONTAINER):
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    subprocess.run(["docker", "network", "rm", TEST_NET], capture_output=True)
    if tmp_dir.exists():
        try:
            shutil.rmtree(tmp_dir)
        except OSError:
            subprocess.run(
                [
                    "docker", "run", "--rm", "--entrypoint", "sh",
                    "-v", f"{tmp_dir}:/cleanup", IMAGE_NAME,
                    "-c", "rm -rf /cleanup/* /cleanup/.[!.]*",
                ],
                capture_output=True,
            )
            shutil.rmtree(tmp_dir, ignore_errors=True)


def _wait_for_health(env: ProxyEnv) -> None:
    """Aguarda o endpoint /health do proxy responder com HTTP 200."""
    for _ in range(15):
        try:
            status, _ = env.request("GET", "/health")
            if status == 200:
                return
        except subprocess.CalledProcessError:
            pass
        time.sleep(0.2)

    logs = subprocess.run(["docker", "logs", PROXY_CONTAINER], capture_output=True, text=True)
    pytest.fail(f"Container não respondeu em /health.\nLogs:\n{logs.stdout}\n{logs.stderr}")


@pytest.fixture(scope="module")
def proxy_env():
    """Sobe mock HTTPS autoassinado + llm-proxy em rede Docker isolada."""
    tmp_dir = PROXY_DIR / ".tmp-test"
    persistent_dir = tmp_dir / "persistent"
    _cleanup_docker(tmp_dir)

    persistent_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(persistent_dir, 0o777)

    key_path = tmp_dir / "key.pem"
    cert_path = tmp_dir / "cert.pem"
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(key_path), "-out", str(cert_path),
            "-days", "1", "-subj", "/CN=llm-internal.softex",
        ],
        check=True,
        capture_output=True,
    )
    os.chmod(key_path, 0o644)
    os.chmod(cert_path, 0o644)

    mock_conf = tmp_dir / "mock-upstream.conf"
    mock_conf.write_text(MOCK_UPSTREAM_CONF, encoding="utf-8")

    try:
        subprocess.run(["docker", "network", "create", TEST_NET], check=True, capture_output=True)

        subprocess.run(
            [
                "docker", "run", "-d",
                "--name", MOCK_CONTAINER,
                "--network", TEST_NET,
                "--network-alias", "llm-internal.softex",
                "--entrypoint", "nginx",
                "-v", f"{tmp_dir}:/mock:ro",
                "-v", f"{mock_conf}:/etc/nginx/conf.d/default.conf:ro",
                IMAGE_NAME, "-g", "daemon off;",
            ],
            check=True,
            capture_output=True,
        )

        subprocess.run(
            [
                "docker", "run", "-d",
                "--name", PROXY_CONTAINER,
                "--network", TEST_NET,
                "-e", "PORT=8085",
                "-e", f"PROXY_API_KEY={TEST_SECRET}",
                "-e", "PROXY_TIMEOUT=10s",
                "-v", f"{persistent_dir}:/persistent",
                IMAGE_NAME,
            ],
            check=True,
            capture_output=True,
        )

        env = ProxyEnv(
            base_url=f"http://{PROXY_CONTAINER}:8085",
            secret=TEST_SECRET,
            log_dir=persistent_dir / "logs",
        )
        _wait_for_health(env)
        yield env
    finally:
        _cleanup_docker(tmp_dir)


def test_recusa_iniciar_sem_proxy_api_key() -> None:
    res = subprocess.run(["docker", "run", "--rm", IMAGE_NAME], capture_output=True, text=True)
    assert res.returncode != 0
    assert "PROXY_API_KEY" in (res.stdout + res.stderr)


@pytest.mark.parametrize(
    "chave_invalida",
    [
        "sk-proxy com-espaco",
        'sk-proxy-"aspas"',
        r"sk-proxy-\barra",
    ],
)
def test_recusa_iniciar_com_proxy_api_key_invalida(chave_invalida: str) -> None:
    res = subprocess.run(
        ["docker", "run", "--rm", "-e", f"PROXY_API_KEY={chave_invalida}", IMAGE_NAME],
        capture_output=True,
        text=True,
    )
    assert res.returncode != 0
    assert "PROXY_API_KEY" in (res.stdout + res.stderr)


def test_health_sem_autenticacao(proxy_env: ProxyEnv) -> None:
    status, body = proxy_env.request("GET", "/health")
    assert status == 200
    assert json.loads(body) == {"status": "ok"}


def test_rejeita_sem_token(proxy_env: ProxyEnv) -> None:
    status, body = proxy_env.request("GET", "/v1/models")
    assert status == 401
    assert json.loads(body)["error"]["type"] == "authentication_error"


def test_rejeita_token_invalido(proxy_env: ProxyEnv) -> None:
    status, body = proxy_env.request("GET", "/v1/models", token="token-invalido")
    assert status == 401
    assert json.loads(body)["error"]["type"] == "authentication_error"


def test_proxy_models_via_https_autoassinado(proxy_env: ProxyEnv) -> None:
    status, body = proxy_env.request("GET", "/v1/models", token=proxy_env.secret)
    data = json.loads(body)
    assert status == 200
    assert data["data"][0]["id"] == "qwen3.5:9b-q4_K_M"
    assert data["received_auth"] == "Bearer anything"
    assert data["received_host"] == "llm-internal.softex:9001"


def test_proxy_chat_completions(proxy_env: ProxyEnv) -> None:
    status, body = proxy_env.request(
        "POST",
        "/v1/chat/completions",
        token=proxy_env.secret,
        json_body={
            "model": "qwen3.5:9b-q4_K_M",
            "messages": [{"role": "user", "content": "ping"}],
        },
    )
    assert status == 200
    assert json.loads(body)["choices"][0]["message"]["content"] == "pong"


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/login",
        "/api/v1/models",
        "/health/",
        "/robots.txt",
        "/docs",
        "/.env",
        "/.git/config",
    ],
)
def test_rota_desconhecida_retorna_404(proxy_env: ProxyEnv, path: str) -> None:
    status, body = proxy_env.request("GET", path)
    assert status == 404
    assert json.loads(body)["error"]["code"] == "not_found"


def test_logs_persistentes_json_sem_vazar_segredo(proxy_env: ProxyEnv) -> None:
    status, _ = proxy_env.request("GET", "/v1/models", token=proxy_env.secret)
    assert status == 200

    access_log = proxy_env.log_dir / "access.log"
    error_log = proxy_env.log_dir / "error.log"

    assert access_log.is_file() and access_log.stat().st_size > 0
    assert error_log.is_file()

    access_text = access_log.read_text(encoding="utf-8")
    assert proxy_env.secret not in access_text
    assert proxy_env.secret not in error_log.read_text(encoding="utf-8")

    container_logs = subprocess.run(
        ["docker", "logs", PROXY_CONTAINER], capture_output=True, text=True, check=True
    )
    assert proxy_env.secret not in (container_logs.stdout + container_logs.stderr)

    linhas = access_text.splitlines()
    assert linhas
    entradas = [json.loads(line) for line in linhas]
    for entry in entradas:
        for key in ("time", "method", "uri", "status", "request_time"):
            assert key in entry

    assert any(
        entry["method"] == "GET" and entry["uri"] == "/v1/models" and entry["status"] == 200
        for entry in entradas
    )
