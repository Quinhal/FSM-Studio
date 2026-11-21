#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 2 ]] || { printf 'Usage: server-start.sh TAG SHA256\n' >&2; exit 2; }
validate_tag "$1"
validate_sha "$2"
require_environment
lock_deployment
release=$(resolve_release "$FSM_RELEASES/$1")
previous=$(read_current)
[[ "$previous" != "$release" ]] || fail 'This release is already current; use a fresh tag'
chmod 600 "$release/.env.prod"
archive="$release/fsm-$1.tar.gz"
[[ -f "$archive" && ! -L "$archive" ]] || fail 'Release archive is missing'
[[ "$(realpath -e "$archive")" == "$archive" ]] || fail 'Archive path traverses a symlink'
actual=$(sha256sum "$archive")
[[ "${actual%% *}" == "$2" ]] || fail 'Release archive checksum mismatch'
previous_api_id=''
previous_web_id=''
if [[ -n "$previous" ]]; then
    validate_images_config "$previous"
    previous_api_id=$(docker image inspect "fsm-api:${previous##*/}" --format '{{.Id}}')
    previous_web_id=$(docker image inspect "fsm-web:${previous##*/}" --format '{{.Id}}')
fi
if ! docker load --input "$archive" >/dev/null; then
    if [[ -n "$previous" ]]; then
        docker tag "$previous_api_id" "fsm-api:${previous##*/}"
        docker tag "$previous_web_id" "fsm-web:${previous##*/}"
    fi
    fail 'Archive loading failed; previous image tag mappings were retained'
fi
if [[ -n "$previous" ]]; then
    if [[ "$(docker image inspect "fsm-api:${previous##*/}" --format '{{.Id}}')" != "$previous_api_id" ||
          "$(docker image inspect "fsm-web:${previous##*/}" --format '{{.Id}}')" != "$previous_web_id" ]]; then
        # Keep the still-running old containers and restore their immutable tag mapping.
        docker tag "$previous_api_id" "fsm-api:${previous##*/}"
        docker tag "$previous_web_id" "fsm-web:${previous##*/}"
        fail 'Archive overwrote previous image tags; mappings were restored and deployment stopped'
    fi
fi
validate_images_config "$release"
if [[ -n "$previous" ]]; then
    validate_images_config "$previous"
    assert_database_schema "$release"
elif docker volume inspect fsm_data >/dev/null 2>&1; then
    fail 'Existing database volume without current release; inspect and recover explicitly'
fi
changed=0
committed=0
snapshot=''
recover() {
    local status=$?
    trap - EXIT
    if [[ $status != 0 && $changed == 1 && $committed == 0 ]]; then
        printf 'Deployment failed; preserving data and restoring the previous configuration.\n' >&2
        if ! try_operation stop_services "$release"; then printf 'Could not stop candidate services; manual recovery required.\n' >&2; exit "$status"; fi
        if [[ -n "$previous" ]]; then
            if try_operation start_services "$previous" && try_operation verify_release "$previous"; then
                printf 'Previous release restored: %s\nBackup: %s\n' "$previous" "$snapshot" >&2
            else
                printf 'Previous release recovery failed. Preserve volume; backup: %s\n' "$snapshot" >&2
            fi
        fi
    fi
    exit "$status"
}
trap recover EXIT
changed=1
if [[ -n "$previous" ]]; then
    stop_services "$previous"
    snapshot=$(backup_database "$previous")
    printf '%s\n' "$previous" >"$release/previous-release.txt"
    printf '%s\n' "$snapshot" >"$release/pre-deploy-backup.txt"
fi
start_services "$release"
verify_release "$release"
switch_current "$release"
committed=1
printf 'Deployment verified: %s\n' "$release"
