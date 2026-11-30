#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

if [[ "${CODESPACES:-}" != true ]]; then
    echo "This launcher is for a private GitHub Codespace." >&2
    exit 1
fi

mkdir -p .local
exec 9>.local/codespace-start.lock
flock -n 9 || exit 0
uv run --locked --no-dev python -c 'from app.codespace import forwarded_origin; forwarded_origin(8000)'

if [[ ! -e .env ]]; then
    uv run --locked --no-dev python -m scripts.configure_local
fi

export DOCKER_BACKEND=native LOCAL_PREVIEW=false PROVIDER=ollama
export OPENAI_API_KEY= LIVE_CALL_LIMIT=0
export OLLAMA_URL=http://127.0.0.1:11434 OLLAMA_MODEL=qwen3.5:9b OLLAMA_CONTEXT_TOKENS=16384
export LOCAL_CALL_LIMIT=30 WEB_BUILD_MODE=guided

stack=(docker compose -f compose.yaml -f .devcontainer/ollama.yaml)
"${stack[@]}" up -d --wait mysql ollama
if ! docker image inspect ai-agent-team-sandbox:1 >/dev/null 2>&1; then
    docker build --tag ai-agent-team-sandbox:1 sandbox
fi
uv run --locked --no-dev python -m alembic upgrade head

curl --silent --show-error --fail --retry 20 --retry-all-errors --retry-max-time 40 \
    --max-time 3 "${OLLAMA_URL}/api/version" >/dev/null
if ! "${stack[@]}" exec -T ollama ollama show "$OLLAMA_MODEL" >/dev/null 2>&1; then
    echo "Downloading the local AI model on first start. This can take several minutes."
    "${stack[@]}" exec -T ollama ollama pull "$OLLAMA_MODEL"
fi
uv run --locked --no-dev python -m scripts.start_project 9>&-
