FROM node:22-bookworm-slim AS web
WORKDIR /web
RUN npm install -g pnpm@10.34.5
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
ARG RENDER_EXTERNAL_URL
ARG TASKPURSE_ORIGIN
ENV NEXT_TELEMETRY_DISABLED=1 TASKPURSE_CONTAINER=1
RUN TASKPURSE_ORIGIN="${TASKPURSE_ORIGIN:-$RENDER_EXTERNAL_URL}" pnpm build

FROM python:3.13-slim-bookworm AS deps
WORKDIR /app/api
RUN pip install --no-cache-dir uv==0.11.15
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-15 libstdc++6 \
    && rm -rf /var/lib/apt/lists/* && useradd --create-home demo
ENV PATH="/usr/lib/postgresql/15/bin:/app/api/.venv/bin:$PATH" \
    NEXT_TELEMETRY_DISABLED=1 NODE_ENV=production PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=web /web/.next/standalone/ ./web/
COPY --from=web /web/.next/static/ ./web/.next/static/
COPY --from=deps /app/api/.venv ./api/.venv
COPY api/taskpurse/ ./api/taskpurse/
COPY serve ./
RUN python -m compileall -q api/taskpurse api/.venv/lib/python3.13/site-packages && mkdir -p .local/pg web/.next/cache && chown -R demo:demo .local web/.next/cache
ARG RENDER_EXTERNAL_URL
ARG TASKPURSE_ORIGIN
ENV TASKPURSE_ORIGIN=${TASKPURSE_ORIGIN:-$RENDER_EXTERNAL_URL}
USER demo
EXPOSE 10000
CMD ["bash", "serve"]
