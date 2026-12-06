FROM nginx:stable-alpine

RUN rm -f /etc/nginx/conf.d/default.conf

COPY nginx.conf.template /etc/nginx/llm-proxy.conf.template
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENV PORT=8080 \
    UPSTREAM_URL=https://llm-internal.softex:9001 \
    PROXY_TIMEOUT=300s \
    LOG_DIR=/persistent/logs \
    CLIENT_MAX_BODY_SIZE=20m

EXPOSE 8080

ENTRYPOINT ["/entrypoint.sh"]
