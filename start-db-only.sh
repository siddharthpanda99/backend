#!/usr/bin/env bash

# Start only the repo's PostgreSQL `db` service; do not start API, pgadmin,
# MinIO, vLLM, workers, or any other services.

set -euo pipefail

CONTAINER_NAME="${CONTAINER_NAME:-nexus_db}"

if ! docker inspect "${CONTAINER_NAME}" >/dev/null 2>&1; then
    echo "ERROR: existing container not found: ${CONTAINER_NAME}; not creating a new one." >&2
    exit 1
fi

if [[ "$(docker inspect -f '{{.State.Running}}' "${CONTAINER_NAME}" 2>/dev/null || echo false)" == "true" ]]; then
    echo "DB already running (container: ${CONTAINER_NAME}); no server started."
    exit 0
fi

docker start "${CONTAINER_NAME}"
echo "Started existing DB only (container: ${CONTAINER_NAME}); no server started."
