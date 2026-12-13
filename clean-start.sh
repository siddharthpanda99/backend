#!/usr/bin/env bash

# clean-start.sh — Start the backend API server with config.ini environment variables loaded.
# This script loads environment variables from resources/config.ini before starting uvicorn.

set -euo pipefail

# --- CONFIGURATION ---
RESOURCES_DIR="../../resources"
DB_COMPOSE="db.compose.yml"
MINIO_COMPOSE="minio.compose.yml"
VLLM_COMPOSE="vllm.compose.yml"
DOWN_ON_EXIT=0

# `set -e` is deliberately NOT enabled. This script is a linear orchestration of steps
# that are individually allowed to fail on a developer machine — no container runtime,
# `populate_db.py` warning about an already-seeded DB, `pkill` finding nothing. With
# `-e` the script would abort at the first tolerated hiccup, which is a behaviour change
# for every existing invocation. `-u` and `pipefail` are on: they only catch real bugs
# (unexpanded variables, a swallowed failure in a pipeline).
set -uo pipefail

# Initialised here so `cleanup`'s `[ -z "$SKIP_CONTAINER" ]` is safe under `set -u`.
SKIP_CONTAINER=""

FEATURE_CONFIG=""
SHOW_FEATURE_CONFIG=0

usage() {
    cat <<'USAGE'
Usage: ./clean-start.sh [OPTIONS] [CONFIG_PATH]

Start the backend API server on :8000 with watchfiles reload, optionally driven by a
per-instance feature-flag config.

Options:
  -c, --config PATH   Per-instance feature config to apply (JSON).
      --show-config   Print the resolved config path + boot summary and exit.
  -h, --help          Show this help.

Precedence for the config (highest first):
  1. CONFIG_PATH / --config PATH
  2. $PLATFORM_FEATURE_CONFIG
  3. the shipped reference (resources/feature_flags.reference.json, every flag on)

With no arguments the reference is used, so an unchanged invocation behaves exactly as
before this feature existed. See docs/duplication-audit/FEATURE-CONFIG.md.
USAGE
}

# Parse arguments
while [[ "$#" -gt 0 ]]; do
    case $1 in
        --down-on-exit) DOWN_ON_EXIT=1 ;;
        -c|--config)
            if [[ "$#" -lt 2 ]]; then
                echo "ERROR: $1 requires a path argument" >&2
                exit 2
            fi
            FEATURE_CONFIG="$2"
            shift
            ;;
        --config=*) FEATURE_CONFIG="${1#*=}" ;;
        --show-config) SHOW_FEATURE_CONFIG=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: Unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

# --- 1. LOAD ENVIRONMENT VARIABLES FROM resources/config.ini ---
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
CONFIG_FILE="${REPO_ROOT}/resources/config.ini"

if [[ -f "${CONFIG_FILE}" ]]; then
    echo "[STARTUP] Loading environment variables from ${CONFIG_FILE}"
    
    # Export all variables from config.ini
    # We use a while loop to properly handle values with special characters
    while IFS='=' read -r key value; do
        # Skip comments and empty lines
        [[ -z "${key}" ]] && continue
        [[ "${key}" =~ ^#.*$ ]] && continue
        [[ "${key}" =~ ^[[:space:]]*$ ]] && continue
        
        # Remove leading/trailing whitespace
        key=$(echo "${key}" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
        value=$(echo "${value}" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
        
        # Skip if no key
        [[ -z "${key}" ]] && continue
        
        # Validate key is a valid bash identifier (only alphanumeric and underscore, not starting with digit)
        # Dotted/hyphenated keys are config.ini (INI) keys read by Python's
        # ConfigParser, not environment variables — skip them silently. This
        # used to print one [STARTUP WARN] per such key (17+ lines of noise).
        if [[ ! "${key}" =~ ^[a-zA-Z_][a-zA-Z0-9_]*$ ]]; then
            continue
        fi
        
        # Export the variable
        export "${key}"="${value}"
        
    done < <(grep -E '^[^#]' "${CONFIG_FILE}" | grep -E '=')
    
    echo "[STARTUP] Environment variables loaded from config.ini"
else
    echo "[STARTUP WARN] Config file not found at ${CONFIG_FILE}, using existing environment"
fi

# Also source the .env file if it exists (for backwards compatibility)
ENV_FILE="${REPO_ROOT}/.env"
if [[ -f "${ENV_FILE}" ]]; then
    echo "[STARTUP] Loading additional environment from ${ENV_FILE}"
    set -a
    source "${ENV_FILE}"
    set +a
fi

# Override with feature config if provided
if [[ -n "${FEATURE_CONFIG}" ]]; then
    export PLATFORM_FEATURE_CONFIG="${FEATURE_CONFIG}"
fi

# --- 1b. RAM/thread hygiene (defaults only; explicit env always wins) ---
# Cap BLAS/OpenMP thread pools at 1: this backend serves from a single
# uvicorn worker, and uncapped pools (torch/BLAS default to one thread pool
# per core, plus glibc malloc arenas per thread) inflate RSS and cause
# context-switch churn without speeding the single-worker event loop.
# TOKENIZERS_PARALLELISM=false avoids the tokenizers fork-warning/worker
# oversubscription. MALLOC_ARENA_MAX bounds glibc arena retention.
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-1}"
export MKL_NUM_THREADS="${MKL_NUM_THREADS:-1}"
export OPENBLAS_NUM_THREADS="${OPENBLAS_NUM_THREADS:-1}"
export TOKENIZERS_PARALLELISM="${TOKENIZERS_PARALLELISM:-false}"
export MALLOC_ARENA_MAX="${MALLOC_ARENA_MAX:-2}"

# --- 2. OPTIONAL: Start infrastructure containers ---
if [[ -z "${SKIP_CONTAINER}" ]]; then
    if [[ -f "${REPO_ROOT}/${DB_COMPOSE}" ]]; then
        echo "[STARTUP] Starting database..."
        docker compose -f "${REPO_ROOT}/${DB_COMPOSE}" up -d
    fi
    
    if [[ -f "${REPO_ROOT}/${MINIO_COMPOSE}" ]]; then
        echo "[STARTUP] Starting MinIO..."
        docker compose -f "${REPO_ROOT}/${MINIO_COMPOSE}" up -d
    fi
    
    if [[ -f "${REPO_ROOT}/${VLLM_COMPOSE}" ]]; then
        echo "[STARTUP] Starting vLLM..."
        docker compose -f "${REPO_ROOT}/${VLLM_COMPOSE}" up -d
    fi
    
    # Wait for services to be ready
    echo "[STARTUP] Waiting for services to be ready..."
    sleep 3
fi

# --- 3. START THE API SERVER ---
cd "$(dirname "${BASH_SOURCE[0]}")"

echo "[STARTUP] Starting API server on :8000..."

# The backend_dir is where this script lives
BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Canonical common_lib source tree, derived from the absolute BACKEND_DIR.
# The previous dirname-chain over "${BASH_SOURCE[0]}" resolved relative to the
# caller's cwd when invoked as ./clean-start.sh, producing
# "<Backend>/Python Libs/common_lib/src" — a near-empty tree (templates only),
# so --reload never watched the real common_lib sources.
COMMON_LIB_DIR="$(dirname "${BACKEND_DIR}")/Python Libs/common_lib/src"
VENV_DIR="${BACKEND_DIR}/.venv"

# Activate virtual environment
if [[ -f "${VENV_DIR}/bin/activate" ]]; then
    echo "[STARTUP] Activating virtual environment..."
    source "${VENV_DIR}/bin/activate"
else
    echo "[STARTUP WARN] Virtual environment not found at ${VENV_DIR}/bin/activate"
fi

# Export PYTHONPATH
export PYTHONPATH="${BACKEND_DIR}:${COMMON_LIB_DIR}:${PYTHONPATH:-}"

# Start uvicorn (single worker always — multiple workers multiply RSS on
# this RAM-limited setup). Watchfiles reload is ON by default for dev
# parity (parent watcher ≈30MB); set BACKEND_RELOAD=0 for a leaner run.
RELOAD_ARGS=()
if [[ "${BACKEND_RELOAD:-1}" != "0" ]]; then
    RELOAD_ARGS=(
        --reload
        --reload-dir "${BACKEND_DIR}/app"
        --reload-dir "${COMMON_LIB_DIR}"
    )
fi
exec uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    "${RELOAD_ARGS[@]}" \
    --reload-exclude "*.pyc" \
    --reload-exclude "*.pyo" \
    --reload-exclude "*.pyd" \
    --reload-exclude "*.log" \
    --reload-exclude "*.db*" \
    --reload-exclude ".pytest_cache" \
    --reload-exclude "__pycache__" \
    --reload-exclude ".git" \
    --log-level info