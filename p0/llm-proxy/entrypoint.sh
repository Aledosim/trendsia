#!/bin/sh
set -eu

if [ -z "${PROXY_API_KEY:-}" ]; then
    echo "[llm-proxy] ERRO: A variavel de ambiente obrigatoria PROXY_API_KEY nao foi definida." >&2
    echo "[llm-proxy] Defina PROXY_API_KEY antes de iniciar o container." >&2
    exit 1
fi

case "${PROXY_API_KEY}" in
    *\"*|*\\*|*[[:space:]]*)
        echo "[llm-proxy] ERRO: PROXY_API_KEY nao deve conter espacos, aspas ou barras invertidas." >&2
        exit 1
        ;;
esac

export PORT="${PORT:-8080}"
# O nginx.conf.template já adiciona "/v1/" ao final de UPSTREAM_URL.
# Normaliza a URL removendo "/" ou "/v1" do fim caso venham na variável de ambiente.
UPSTREAM_RAW="${UPSTREAM_URL:-https://llm-internal.softex:9001}"
UPSTREAM_RAW="${UPSTREAM_RAW%/}"
export UPSTREAM_URL="${UPSTREAM_RAW%/v1}"
export UPSTREAM_API_KEY="${UPSTREAM_API_KEY:-anything}"
export PROXY_TIMEOUT="${PROXY_TIMEOUT:-300s}"
export LOG_DIR="${LOG_DIR:-/persistent/logs}"
export CLIENT_MAX_BODY_SIZE="${CLIENT_MAX_BODY_SIZE:-20m}"

mkdir -p "${LOG_DIR}"
chown -R nginx:nginx "${LOG_DIR}" 2>/dev/null || true

envsubst '${PORT} ${UPSTREAM_URL} ${PROXY_API_KEY} ${UPSTREAM_API_KEY} ${PROXY_TIMEOUT} ${LOG_DIR} ${CLIENT_MAX_BODY_SIZE}' \
    < /etc/nginx/llm-proxy.conf.template \
    > /etc/nginx/conf.d/default.conf

nginx -t

echo "[llm-proxy] Iniciando Nginx na porta ${PORT} -> upstream ${UPSTREAM_URL}/v1/ (logs em ${LOG_DIR})"
exec nginx -g 'daemon off;'
