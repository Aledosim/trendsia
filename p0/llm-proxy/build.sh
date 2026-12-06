#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "${SCRIPT_DIR}")"
IMAGE_NAME="${IMAGE_NAME:-llm-proxy:latest}"
DIST_DIR="${SCRIPT_DIR}/dist"
TAR_PATH="${DIST_DIR}/llm-proxy.tar"

check_requirements() {
    local missing=()
    for cmd in docker openssl awk du; do
        if ! command -v "${cmd}" >/dev/null 2>&1; then
            missing+=("${cmd}")
        fi
    done

    if [[ -x "${PROJECT_DIR}/.venv/bin/pytest" ]]; then
        PYTEST_BIN="${PROJECT_DIR}/.venv/bin/pytest"
    elif command -v pytest >/dev/null 2>&1; then
        PYTEST_BIN="pytest"
    else
        missing+=("pytest (no .venv ou no PATH)")
    fi

    if (( ${#missing[@]} > 0 )); then
        echo "[ERRO] Requisitos ausentes no sistema: ${missing[*]}" >&2
        echo "       Instale os itens acima (para pytest, use requirements-dev.txt no .venv)." >&2
        exit 1
    fi

    if ! docker info >/dev/null 2>&1; then
        echo "[ERRO] Docker instalado, mas o daemon nao esta acessivel ou em execucao." >&2
        exit 1
    fi
}

echo "==> [0/4] Verificando requisitos do sistema..."
check_requirements

echo "==> [1/4] Construindo imagem Docker '${IMAGE_NAME}'..."
docker build -t "${IMAGE_NAME}" "${SCRIPT_DIR}"

echo ""
echo "==> [2/4] Executando testes automatizados (pytest)..."
IMAGE_NAME="${IMAGE_NAME}" "${PYTEST_BIN}" -v "${SCRIPT_DIR}/test_proxy.py"

echo ""
echo "==> [3/4] Empacotando imagem com 'docker save'..."
mkdir -p "${DIST_DIR}"
docker save -o "${TAR_PATH}" "${IMAGE_NAME}"
TAR_SIZE="$(du -h "${TAR_PATH}" | cut -f1)"
IMAGE_SIZE="$(docker image inspect "${IMAGE_NAME}" --format '{{.Size}}' | awk '{printf "%.1f MB", $1/1024/1024}')"
echo "     Imagem salva em: ${TAR_PATH} (${TAR_SIZE}, imagem descomprimida: ${IMAGE_SIZE})"

echo ""
echo "==> [4/4] Gerando configuracao pronta para deploy..."
GENERATED_KEY="sk-proxy-$(openssl rand -hex 24)"

cat <<EOF

================================================================================
 DEPLOY DO LLM-PROXY PRONTO!
================================================================================

1. Acesse: https://devel-llm.eastus.cloudapp.azure.com
2. Faca o upload do arquivo da imagem:
   ${TAR_PATH}

3. No campo separado de PORTA do container na interface web, informe:
   8080

4. No campo de VARIAVEIS DE AMBIENTE (uma por linha), copie e cole o bloco abaixo
   (guarde o valor de PROXY_API_KEY para usar no .env da aplicacao):

PORT=8080
UPSTREAM_URL=https://llm-internal.softex:9001
PROXY_API_KEY=${GENERATED_KEY}
UPSTREAM_API_KEY=anything
PROXY_TIMEOUT=300s
LOG_DIR=/persistent/logs
CLIENT_MAX_BODY_SIZE=20m

5. Apos iniciar o container e obter a <PORTA_PUBLICA>, valide no terminal:

   # Verifica se o container esta no ar (deve retornar {"status":"ok"})
   curl http://devel-llm.eastus.cloudapp.azure.com:<PORTA_PUBLICA>/health

   # Lista os modelos disponiveis na LLM institucional
   curl -H "Authorization: Bearer ${GENERATED_KEY}" \\
        http://devel-llm.eastus.cloudapp.azure.com:<PORTA_PUBLICA>/v1/models

================================================================================
EOF
