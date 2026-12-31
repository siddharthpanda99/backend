#!/usr/bin/env bash

# clean-start.sh — Start the backend API server with config.ini environment variables loaded.
# This script loads environment variables from resources/config.ini before starting uvicorn.
# Infra compose files (db/minio/vllm) are resolved at the repo root first, then
# under resources/ (where they actually live), then a verified service in a
# root docker-compose.<x>.yml — see resolve_compose_file() in section 2.

set -euo pipefail

# --- CONFIGURATION ---
RESOURCES_DIR="../../resources"
DB_COMPOSE="db.compose.yml"
MINIO_COMPOSE="minio.compose.yml"
VLLM_COMPOSE="vllm.compose.yml"
DOWN_ON_EXIT=0

# --- Runtime profile (which backend modules load) -------------------------------
# Edit this ONE line to choose: none (all modules, default) | game | creative | genai | <any of the 30 profiles> | comma-union e.g. game,creative
_CALLER_PLATFORM_PROFILE="${PLATFORM_PROFILE:-}"
PLATFORM_PROFILE="none"
# An exported PLATFORM_PROFILE in the caller's environment wins over the
# in-script value above, so automation can override without editing this file.
if [[ -n "${_CALLER_PLATFORM_PROFILE}" ]]; then
    PLATFORM_PROFILE="${_CALLER_PLATFORM_PROFILE}"
fi
# Valid names + module lists live in app/core/profiles.json (the SSOT, read by
# the Python pruning too) — see docs/PLATFORM_PROFILES.md. Section 1c below
# validates this value against that file and prints it in the startup banner.

# `set -e` is deliberately NOT enabled. This script is a linear orchestration of steps
# that are individually allowed to fail on a developer machine — no container runtime,
# `populate_db.py` warning about an already-seeded DB, `pkill` finding nothing. With
# `-e` the script would abort at the first tolerated hiccup, which is a behaviour change
# for every existing invocation. `-u` and `pipefail` are on: they only catch real bugs
# (unexpanded variables, a swallowed failure in a pipeline).
set -uo pipefail

# Initialised here so `cleanup`'s `[ -z "$SKIP_CONTAINER" ]` is safe under `set -u`.
# FU-42: preserve a caller-provided SKIP_CONTAINER=1 (previously clobbered to
# "", which dead-hatched the documented container-skip escape on MinIO hangs).
SKIP_CONTAINER="${SKIP_CONTAINER:-}"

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

Runtime profile (which backend modules load):
  Edit PLATFORM_PROFILE in the CONFIGURATION section of this script
  (default "none" = load all modules). An exported PLATFORM_PROFILE
  environment variable overrides the in-script value. Comma-separated
  unions are allowed (game,creative). Valid profiles (30): none, minimal,
  game, creative, genai, audio, vision, video, agents, memory, knowledge,
  data, automation, security, admin, marketplace, docs, mobile, economy,
  workflows, media3d, research, commerce, social, iot, education,
  simulation, testing, devtools, full-lite.
  Module lists are the SSOT in app/core/profiles.json (this script validates
  against it and prints the resolved module count) — see
  docs/PLATFORM_PROFILES.md. Profile selection is by variable/env only
  (above), never by argument — the positional CONFIG_PATH keeps its
  historical meaning.

Precedence for the config (highest first):
  1. CONFIG_PATH / --config PATH
  2. $PLATFORM_FEATURE_CONFIG
  3. the shipped reference (resolved via common_lib.modules.common.feature_config)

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

# --- 1c. Runtime profile validation + banner (fail fast, before containers) ---
# PLATFORM_PROFILE was resolved in the CONFIGURATION section (caller env wins
# over the in-script value; config.ini/.env above may also have set it).
# Validate every comma-separated name against the SSOT map
# (app/core/profiles.json — the same file the Python pruning reads) and print
# the active profile + resolved module count. Unknown names exit 2 BEFORE any
# container or uvicorn starts: a typo must fail fast at startup, not silently
# load everything. Validated with python3 (primary); grep fallback otherwise.
PROFILE_MAP_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/app/core/profiles.json"
export PLATFORM_PROFILE
if [[ -f "${PROFILE_MAP_FILE}" ]] && command -v python3 >/dev/null 2>&1; then
    if ! PROFILE_BANNER="$(python3 - "${PROFILE_MAP_FILE}" "${PLATFORM_PROFILE}" <<'PYEOF'
import json, sys
with open(sys.argv[1], encoding="utf-8") as fh:
    data = json.load(fh)
profiles = data.get("profiles", {})
names = [n.strip() for n in sys.argv[2].split(",") if n.strip()] or ["none"]
unknown = [n for n in names if n not in profiles]
if unknown:
    sys.stderr.write("[STARTUP ERROR] Unknown PLATFORM_PROFILE name(s): %s\n" % ", ".join(unknown))
    sys.stderr.write("[STARTUP ERROR] Valid profiles: %s\n" % ", ".join(profiles.keys()))
    sys.exit(2)
if "none" in names:
    print("[STARTUP] Platform profile: %s — all modules (none = load everything)" % sys.argv[2])
else:
    modules = set(data.get("alwaysCore", []))
    for n in names:
        modules.update(profiles.get(n) or [])
    print("[STARTUP] Platform profile: %s — %d modules (alwaysCore + specialty union)" % (sys.argv[2], len(modules)))
PYEOF
)"; then
        exit 2
    fi
    echo "${PROFILE_BANNER}"
elif [[ -f "${PROFILE_MAP_FILE}" ]]; then
    # python3-unavailable fallback: grep-validate the JSON keys, no count.
    for _profile_name in ${PLATFORM_PROFILE//,/ }; do
        if ! grep -q "\"${_profile_name}\":" "${PROFILE_MAP_FILE}"; then
            echo "[STARTUP ERROR] Unknown PLATFORM_PROFILE name: ${_profile_name}" >&2
            echo "[STARTUP ERROR] Valid profiles: none, minimal, game, creative, genai, audio, vision, video, agents, memory, knowledge, data, automation, security, admin, marketplace, docs, mobile, economy, workflows, media3d, research, commerce, social, iot, education, simulation, testing, devtools, full-lite" >&2
            exit 2
        fi
    done
    echo "[STARTUP] Platform profile: ${PLATFORM_PROFILE} (module count unavailable: python3 not found)"
else
    echo "[STARTUP WARN] ${PROFILE_MAP_FILE} not found — skipping profile validation (Python loads all modules)"
fi

# --- 2. OPTIONAL: Start infrastructure containers ---
# === compose-helpers-begin === (extracted by the verification harness)
# Compose discovery (resolve_compose_file): first existing path wins —
#   1. $REPO_ROOT/<name>.compose.yml           (historical location)
#   2. $REPO_ROOT/resources/<name>.compose.yml (where the files actually live;
#      W10 smoke 2026-12-14: root has none of db/minio/vllm .compose.yml, so
#      the DB silently never auto-started and uvicorn died on Postgres connect)
#   3. $REPO_ROOT/docker-compose.<x>.yml       (only when it verifiably defines
#      the expected service; started service-scoped so no unrelated stack runs)
# Tier-3 candidates verified against the root compose files on disk:
# docker-compose.yml defines gateway/music-server/voice-server/sfx-server (no
# db/postgres/minio/vllm) so it is never selected; docker-compose.full.yml
# defines `db` (container nexus_db, same image/port as resources/db.compose.yml);
# docker-compose.infra.yml defines `minio`; no root file defines `vllm`
# (docker-compose.vllm.yml does not exist — the service check guards it anyway).
# docker-compose.optimized.yml also defines `db` and docker-compose.etl-test.yml
# defines a different `postgres` stack — both deliberately excluded: exactly
# one unambiguous candidate per kind, and tier 3 is only reached if tiers 1-2 miss.
resolve_compose_file() {
    local fname="$1" service_name="$2" root_alt="${3:-}"
    if [[ -f "${REPO_ROOT}/${fname}" ]]; then
        printf '%s|\n' "${REPO_ROOT}/${fname}"
    elif [[ -f "${REPO_ROOT}/resources/${fname}" ]]; then
        printf '%s|\n' "${REPO_ROOT}/resources/${fname}"
    elif [[ -n "${root_alt}" && -f "${REPO_ROOT}/${root_alt}" ]] && \
         grep -qE "^  ${service_name}:" "${REPO_ROOT}/${root_alt}" 2>/dev/null; then
        printf '%s|%s\n' "${REPO_ROOT}/${root_alt}" "${service_name}"
    fi
    # No hit: prints nothing. Callers treat empty as "not configured here".
}

STARTED_COMPOSE_FILES=()
STARTED_COMPOSE_SERVICES=()
STARTED_COMPOSE_KINDS=()

# start_compose <label> <kind> <primary-service> <resolved "path|service">
# Tier-3 resolutions carry a service and are started service-scoped
# (`up -d <service>`); dedicated compose files (tiers 1-2) keep the historical
# whole-file `up -d`. Failures warn and continue (tolerant-failure philosophy).
start_compose() {
    local label="$1" kind="$2" service_name="$3" resolved="$4"
    [[ -z "${resolved}" ]] && return 0
    local file="${resolved%%|*}" only_service="${resolved#*|}"
    STARTED_COMPOSE_FILES+=("${file}")
    STARTED_COMPOSE_SERVICES+=("${service_name}")
    STARTED_COMPOSE_KINDS+=("${kind}")
    echo "[STARTUP] Starting ${label} (${file})..."
    if [[ -n "${only_service}" ]]; then
        docker compose -f "${file}" up -d "${only_service}" \
            || echo "[STARTUP WARN] ${label} failed to start via ${file} — continuing (the API may fail if it needs ${label})"
    else
        docker compose -f "${file}" up -d \
            || echo "[STARTUP WARN] ${label} failed to start via ${file} — continuing (the API may fail if it needs ${label})"
    fi
}

# compose_service_ready <file> <service> <kind> — 0 when the primary service's
# container is accepting work: `healthy` when a healthcheck exists; otherwise
# running, plus `pg_isready` via docker exec for the database (resources/
# db.compose.yml defines no healthcheck). All probes are guarded — a missing
# docker CLI or failed probe means "not ready yet", never a hard failure.
compose_service_ready() {
    local file="$1" service_name="$2" kind="$3"
    local ids id health running
    ids="$(docker compose -f "${file}" ps -q "${service_name}" 2>/dev/null)" || return 1
    [[ -n "${ids}" ]] || return 1
    id="$(printf '%s\n' "${ids}" | head -n 1)"
    health="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{end}}' "${id}" 2>/dev/null)" || health=""
    if [[ "${health}" == "healthy" ]]; then
        return 0
    fi
    [[ -z "${health}" ]] || return 1   # starting/unhealthy: not ready yet
    running="$(docker inspect -f '{{.State.Running}}' "${id}" 2>/dev/null)" || return 1
    [[ "${running}" == "true" ]] || return 1
    if [[ "${kind}" == "db" ]]; then
        docker exec "${id}" sh -c 'pg_isready -U "${POSTGRES_USER:-nexus}" -d "${POSTGRES_DB:-nexus_db}"' >/dev/null 2>&1 || return 1
    fi
    return 0
}

# wait_for_started_services — bounded readiness wait replacing the old fixed
# `sleep 3` (which raced slow Postgres starts, after which uvicorn died on
# connect). Polls up to ~30s; on timeout it WARNS and continues — starting the
# server is still attempted, per this script's tolerant-failure philosophy.
wait_for_started_services() {
    local waited=0 ready=1 i
    if [[ "${#STARTED_COMPOSE_FILES[@]}" -eq 0 ]]; then
        return 0
    fi
    if ! command -v docker >/dev/null 2>&1; then
        echo "[STARTUP WARN] docker not found on PATH — skipping readiness wait, continuing"
        return 0
    fi
    echo "[STARTUP] Waiting for services to be ready (max 30s)..."
    while [[ "${waited}" -lt 30 ]]; do
        ready=1
        for i in "${!STARTED_COMPOSE_FILES[@]}"; do
            if ! compose_service_ready "${STARTED_COMPOSE_FILES[$i]}" "${STARTED_COMPOSE_SERVICES[$i]}" "${STARTED_COMPOSE_KINDS[$i]}"; then
                ready=0
            fi
        done
        if [[ "${ready}" -eq 1 ]]; then
            echo "[STARTUP] Services ready after ~${waited}s"
            return 0
        fi
        sleep 1
        waited=$((waited + 1))
    done
    echo "[STARTUP WARN] Services not ready after 30s — continuing anyway (check 'docker compose ps'; the API may fail to connect to the DB)"
}
# === compose-helpers-end ===

# Infrastructure services — start Postgres (the only infra the API server needs).
# MinIO and vLLM are intentionally NOT started here; start them manually if required.
echo "[STARTUP] Checking Postgres..."
CONTAINER_CMD=""
if command -v docker >/dev/null 2>&1; then
    CONTAINER_CMD="docker"
elif command -v podman >/dev/null 2>&1; then
    CONTAINER_CMD="podman"
fi

if [[ -z "${CONTAINER_CMD}" ]]; then
    echo "[STARTUP WARN] Neither docker nor podman found on PATH — skipping Postgres start (the API may fail if it needs the database)."
elif ! ${CONTAINER_CMD} ps -a --format '{{.Names}}' 2>/dev/null | grep -q "^nexus_db$"; then
    # Container doesn't exist yet — create and start it.
    echo "[STARTUP] Creating Postgres container 'nexus_db'..."
    ${CONTAINER_CMD} run -d --name nexus_db \
        -e POSTGRES_USER=nexus \
        -e POSTGRES_PASSWORD=nexus_password \
        -e POSTGRES_DB=nexus_db \
        -p 5432:5432 \
        -v nexus_db_data:/var/lib/postgresql/data \
        nexus_db:latest >/dev/null 2>&1 || {
        echo "[STARTUP WARN] Failed to create Postgres container — the API may fail to connect to the database."
    }
else
    # Container exists (running or stopped) — start it.
    echo "[STARTUP] Starting existing Postgres container 'nexus_db'..."
    ${CONTAINER_CMD} start nexus_db >/dev/null 2>&1 || {
        echo "[STARTUP WARN] Failed to start Postgres container — the API may fail to connect to the database."
    }
fi

# Wait for Postgres to accept connections.
if [[ -n "${CONTAINER_CMD}" ]] && ${CONTAINER_CMD} ps --format '{{.Names}}' 2>/dev/null | grep -q "^nexus_db$"; then
    echo "[STARTUP] Waiting for Postgres to be ready..."
    waited=0
    while [[ "${waited}" -lt 30 ]]; do
        if ${CONTAINER_CMD} exec nexus_db pg_isready -U nexus -d nexus_db >/dev/null 2>&1; then
            echo "[STARTUP] Postgres is ready."
            break
        fi
        sleep 1
        waited=$((waited + 1))
    done
    if [[ "${waited}" -ge 30 ]]; then
        echo "[STARTUP WARN] Postgres not ready after 30s — the API may fail to connect to the database."
    fi
fi

# --- 3. START THE API SERVER ---
cd "$(dirname "${BASH_SOURCE[0]}")"

# Kill any existing process holding port 8000 for a clean fresh restart.
if command -v fuser >/dev/null 2>&1; then
    if fuser 8000/tcp >/dev/null 2>&1; then
        echo "[STARTUP] Port 8000 in use — killing existing process for a clean restart..."
        fuser -k 8000/tcp >/dev/null 2>&1
        sleep 2
    fi
elif command -v lsof >/dev/null 2>&1; then
    if pid="$(lsof -t -i:8000 2>/dev/null)"; then
        echo "[STARTUP] Port 8000 in use (pid ${pid}) — killing existing process for a clean restart..."
        kill "${pid}" 2>/dev/null
        sleep 2
    fi
fi

echo "[STARTUP] Starting API server on :8000..."

# The backend_dir is where this script lives
BACKEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Canonical common_lib source tree, derived from the absolute BACKEND_DIR.
# The previous dirname-chain over "${BASH_SOURCE[0]}" resolved relative to the
# caller's cwd when invoked as ./clean-start.sh, producing
# "<Backend>/Python Libs/common_lib/src" — a near-empty tree (templates only),
# so --reload never watched the real common_lib sources.
COMMON_LIB_DIR="$(dirname "${BACKEND_DIR}")/Python Libs/common_lib/src"
VENV_DIR="${BACKEND_DIR}/../../toolchains/backend/.venv"

# Activate virtual environment — install deps on first run, reuse on subsequent runs.
VENV_PY="${VENV_DIR}/bin/python"
if [[ ! -x "${VENV_PY}" ]]; then
    echo "[STARTUP] Virtual environment not found at ${VENV_DIR}; installing deps via toolchains/backend lockfile..."
    python3 "${BACKEND_DIR}/../../scripts/venv_bootstrap.py" --only backend || {
        echo "[STARTUP ERROR] Failed to bootstrap backend venv. Aborting." >&2
        exit 1
    }
fi

if [[ -f "${VENV_DIR}/bin/activate" ]]; then
    echo "[STARTUP] Activating virtual environment at ${VENV_DIR}..."
    source "${VENV_DIR}/bin/activate"
else
    echo "[STARTUP WARN] Virtual environment not found at ${VENV_DIR}/bin/activate after bootstrap — continuing with system python." >&2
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