#!/usr/bin/env bash
# Sourced only by these deployment entrypoints. Never source an environment file.
set -euo pipefail
umask 077
FSM_ROOT=/opt/fsm
FSM_RELEASES=$FSM_ROOT/releases
FSM_BACKUPS=$FSM_ROOT/backups
FSM_DATABASE=/data/fsm.sqlite3
FSM_COMMON=$(realpath -e "${BASH_SOURCE[0]}")

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
validate_tag() { [[ "$1" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$ ]] || fail 'Invalid release tag'; }
validate_sha() { [[ "$1" =~ ^[a-f0-9]{64}$ ]] || fail 'Invalid SHA-256'; }

require_environment() {
    local command endpoint
    for command in docker flock sha256sum realpath readlink stat mktemp install mv date; do
        command -v "$command" >/dev/null || fail "Missing command: $command"
    done
    [[ -d "$FSM_ROOT" && ! -L "$FSM_ROOT" && "$(realpath -e "$FSM_ROOT")" == "$FSM_ROOT" ]] || fail 'Prepare /opt/fsm as an ordinary directory first'
    [[ -d "$FSM_RELEASES" && ! -L "$FSM_RELEASES" ]] || fail 'Missing ordinary releases directory'
    [[ ! -L "$FSM_BACKUPS" ]] || fail 'Backups directory may not be a symlink'
    install -d -m 0700 "$FSM_BACKUPS"
    [[ "$(realpath -e "$FSM_BACKUPS")" == "$FSM_BACKUPS" ]] || fail 'Unexpected backup path'
    if [[ -n ${DOCKER_CONTEXT:-} ]]; then
        endpoint=$(docker context inspect "$DOCKER_CONTEXT" --format '{{.Endpoints.docker.Host}}')
    elif [[ -n ${DOCKER_HOST:-} ]]; then
        endpoint=$DOCKER_HOST
    else
        endpoint=$(docker context inspect "$(docker context show)" --format '{{.Endpoints.docker.Host}}')
    fi
    [[ "$endpoint" == unix:///* && "$endpoint" != *$'\n'* ]] || fail 'Deployment requires a local Docker Unix socket'
    unset DOCKER_CONTEXT
    export DOCKER_HOST="$endpoint"
    [[ "$(docker info --format '{{.OSType}}')" == linux ]] || fail 'Linux Docker is required'
    docker compose version >/dev/null
}

lock_deployment() {
    [[ ! -L "$FSM_ROOT/.deploy.lock" ]] || fail 'Deployment lock may not be a symlink'
    exec 9>"$FSM_ROOT/.deploy.lock"
    flock -n 9 || fail 'Another deployment or backup operation is running'
}

# A fresh Bash preserves errexit inside recovery operations even when their
# caller deliberately catches failure with `if` / `!` / `&&`.
try_operation() {
    case "$1" in stop_services|start_services|verify_release|backup_database|restore_database) ;; *) return 2 ;; esac
    bash -c 'set -euo pipefail; source "$1"; operation=$2; shift 2; "$operation" "$@"' bash "$FSM_COMMON" "$@"
}

resolve_release() {
    local candidate=$1 tag file
    tag=${candidate##*/}
    validate_tag "$tag"
    [[ "$candidate" == "$FSM_RELEASES/$tag" && -d "$candidate" && ! -L "$candidate" ]] || fail 'Release must be one ordinary directory under /opt/fsm/releases'
    [[ "$(realpath -e "$candidate")" == "$candidate" ]] || fail 'Release path traverses a symlink'
    for file in docker-compose.yml .env.prod deploy/common.sh deploy/sqlite_admin.py; do
        [[ -f "$candidate/$file" && ! -L "$candidate/$file" ]] || fail "Missing ordinary release file: $file"
        [[ "$(realpath -e "$candidate/$file")" == "$candidate/$file" ]] || fail 'Release file traverses a symlink'
    done
    printf '%s\n' "$candidate"
}

read_current() {
    if [[ -L "$FSM_ROOT/current" ]]; then
        resolve_release "$(readlink -f "$FSM_ROOT/current")"
    elif [[ -e "$FSM_ROOT/current" ]]; then
        fail 'current must be a symbolic link'
    fi
}

compose() {
    local release=$1
    shift
    # Shell variables must not override the immutable release environment.
    env -i PATH="$PATH" HOME="$HOME" DOCKER_HOST="$DOCKER_HOST" \
        DOCKER_CONFIG="${DOCKER_CONFIG:-$HOME/.docker}" \
        docker compose -p fsm --env-file "$release/.env.prod" -f "$release/docker-compose.yml" "$@"
}

python_tool() {
    local release=$1 image=$2
    shift 2
    docker run --rm -i --network none --user 10001:10001 --read-only \
        --memory 128m --cpus 0.5 --pids-limit 32 --cap-drop ALL \
        --security-opt no-new-privileges:true \
        --mount "type=bind,src=$release/deploy/sqlite_admin.py,dst=/ops/sqlite_admin.py,readonly" \
        --entrypoint python "$image" /ops/sqlite_admin.py "$@"
}

database_tool() {
    local release=$1 image=$2
    shift 2
    docker volume inspect fsm_data >/dev/null </dev/null
    local -a options=(
        run --rm --network none --user 10001:10001 --read-only
        --memory 128m --cpus 0.5 --pids-limit 32 --cap-drop ALL
        --security-opt no-new-privileges:true
        --mount type=volume,src=fsm_data,dst=/data
        --mount "type=bind,src=$release/deploy/sqlite_admin.py,dst=/ops/sqlite_admin.py,readonly"
        --entrypoint python
    )
    if [[ "${1:-}" == restore ]]; then
        # Restore alone consumes a binary snapshot from the caller's stdin.
        docker "${options[@]}" -i "$image" /ops/sqlite_admin.py "$@"
    else
        # In `ssh ... bash -s`, stdin contains the remaining deployment script.
        # Do not attach it to read-only/removal helpers or Docker may drain it.
        docker "${options[@]}" "$image" /ops/sqlite_admin.py "$@" </dev/null
    fi
}

image_schema() {
    docker run --rm --network none --user 10001:10001 --read-only \
        --memory 128m --cpus 0.5 --pids-limit 32 --cap-drop ALL \
        --security-opt no-new-privileges:true --entrypoint python "$1" \
        -c 'from backend.app.db.repository import SCHEMA_VERSION; print(SCHEMA_VERSION)'
}

validate_images_config() {
    local release=$1 tag arch image
    tag=${release##*/}
    case "$(uname -m)" in x86_64) arch=amd64 ;; aarch64) arch=arm64 ;; *) fail 'Unsupported server architecture'; return 1 ;; esac
    for image in "fsm-api:$tag" "fsm-web:$tag"; do
        [[ "$(docker image inspect "$image" --format '{{.Os}}/{{.Architecture}}')" == "linux/$arch" ]] || fail 'Image architecture does not match the server'
    done
    # Configuration JSON includes secrets. It is piped only to a parser and never logged.
    compose "$release" config --quiet 2>/dev/null || fail 'Invalid Compose configuration'
    compose "$release" config --format json 2>/dev/null | python_tool "$release" "fsm-api:$tag" config "$tag" >/dev/null
}

assert_database_schema() {
    local release=$1 schema
    if ! docker volume inspect fsm_data >/dev/null 2>&1; then return; fi
    schema=$(image_schema "fsm-api:${release##*/}")
    [[ "$schema" =~ ^[1-9][0-9]*$ ]] || fail 'Invalid target database schema'
    database_tool "$release" "fsm-api:${release##*/}" inspect "$FSM_DATABASE" "$schema" >/dev/null
}

assert_no_writers() {
    [[ -z "$(docker ps -q --filter volume=fsm_data)" ]] || fail 'A container still has the database volume open; stop it before recovery'
}

stop_services() {
    compose "$1" stop web >/dev/null
    compose "$1" stop api >/dev/null
    assert_no_writers
}

backup_database() (
    set -euo pipefail
    local release=$1 image="fsm-api:${1##*/}" token container='' temporary='' target checksum
    token=$(cat /proc/sys/kernel/random/uuid)
    token=${token//-/}
    temporary="/data/.backup-$token.sqlite3"
    target="$FSM_BACKUPS/$(date -u +%Y%m%dT%H%M%SZ)-${release##*/}-$token.sqlite3"
    cleanup() {
        if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null 2>&1 || true; fi
    }
    trap cleanup EXIT
    docker volume inspect fsm_data >/dev/null
    container=$(docker create --network none --user 10001:10001 --read-only \
        --memory 128m --cpus 0.5 --pids-limit 32 --cap-drop ALL \
        --security-opt no-new-privileges:true \
        --mount type=volume,src=fsm_data,dst=/data \
        --mount "type=bind,src=$release/deploy/sqlite_admin.py,dst=/ops/sqlite_admin.py,readonly" \
        --entrypoint python "$image" /ops/sqlite_admin.py backup "$FSM_DATABASE" "$temporary")
    docker start -a "$container" >"$target.json.partial"
    [[ "$(docker inspect "$container" --format '{{.State.ExitCode}}')" == 0 ]] || fail 'SQLite backup failed'
    docker cp "$container:$temporary" "$target.partial"
    chmod 600 "$target.partial" "$target.json.partial"
    checksum=$(sha256sum "$target.partial")
    checksum=${checksum%% *}
    # Validate exported snapshot and its hash with the same Python implementation.
    docker run --rm -i --network none --user 10001:10001 --read-only \
        --memory 128m --cpus 0.5 --pids-limit 32 --cap-drop ALL \
        --security-opt no-new-privileges:true \
        --entrypoint python "$image" -c \
        'import json,sys; assert json.load(sys.stdin)["sha256"]==sys.argv[1]' "$checksum" <"$target.json.partial"
    mv -T -- "$target.partial" "$target"
    mv -T -- "$target.json.partial" "$target.json"
    printf '%s  %s\n' "$checksum" "${target##*/}" >"$target.sha256"
    database_tool "$release" "$image" remove "$temporary" >/dev/null
    printf '%s\n' "$target"
)

resolve_backup() {
    local candidate=$1
    [[ "$candidate" == "$FSM_BACKUPS/"* && "${candidate#"$FSM_BACKUPS/"}" != */* ]] || fail 'Backup must be directly under /opt/fsm/backups'
    [[ -f "$candidate" && ! -L "$candidate" && "$(realpath -e "$candidate")" == "$candidate" ]] || fail 'Backup must be an ordinary file'
    [[ -f "$candidate.sha256" && ! -L "$candidate.sha256" ]] || fail 'Backup checksum sidecar is required'
    printf '%s\n' "$candidate"
}

restore_database() {
    local release=$1 snapshot=$2 checksum schema recorded
    snapshot=$(resolve_backup "$snapshot")
    assert_no_writers
    read -r recorded _ <"$snapshot.sha256"
    validate_sha "$recorded"
    checksum=$(sha256sum "$snapshot")
    checksum=${checksum%% *}
    [[ "$checksum" == "$recorded" ]] || fail 'Backup checksum does not match its sidecar'
    schema=$(image_schema "fsm-api:${release##*/}")
    database_tool "$release" "fsm-api:${release##*/}" restore "$FSM_DATABASE" "$schema" "$checksum" <"$snapshot" >/dev/null
}

start_services() {
    local release=$1
    # Keep the public Web entry closed until the candidate API initializes cleanly.
    compose "$release" up -d --no-build --wait --wait-timeout 90 api >/dev/null
    assert_database_schema "$release"
    compose "$release" up -d --no-build --wait --wait-timeout 90 web >/dev/null
}

verify_release() {
    local release=$1 api web api_image web_image
    validate_images_config "$release"
    api=$(compose "$release" ps --quiet api)
    web=$(compose "$release" ps --quiet web)
    [[ "$api" =~ ^[a-f0-9]{12,64}$ && "$web" =~ ^[a-f0-9]{12,64}$ ]] || fail 'Expected two running containers'
    api_image=$(docker image inspect "fsm-api:${release##*/}" --format '{{.Id}}')
    web_image=$(docker image inspect "fsm-web:${release##*/}" --format '{{.Id}}')
    docker inspect "$api" "$web" | python_tool "$release" "fsm-api:${release##*/}" containers "$api_image" "$web_image"
    compose "$release" exec -T --interactive=false web wget -q -O /dev/null http://127.0.0.1:8080/ </dev/null
    compose "$release" exec -T --interactive=false web wget -q -O /dev/null http://127.0.0.1:8080/api/health </dev/null
    assert_database_schema "$release"
    docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}\t{{.PIDs}}' "$api" "$web"
    free -m
    df -h "$FSM_ROOT"
}

switch_current() {
    local release=$1 temporary
    temporary="$FSM_ROOT/.current-$(cat /proc/sys/kernel/random/uuid)"
    ln -s -- "$release" "$temporary"
    if ! mv -Tf -- "$temporary" "$FSM_ROOT/current"; then
        rm -f -- "$temporary"
        return 1
    fi
    [[ "$(readlink -f "$FSM_ROOT/current")" == "$release" ]]
}
