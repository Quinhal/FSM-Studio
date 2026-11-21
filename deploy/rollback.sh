#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 2 || $# == 4 ]] || { printf 'Usage: rollback.sh --tag TAG [--restore BACKUP]\n' >&2; exit 2; }
[[ "$1" == --tag ]] || fail 'Expected --tag'
validate_tag "$2"
restore=''
if [[ $# == 4 ]]; then [[ "$3" == --restore ]] || fail 'Expected --restore'; restore=$4; fi
require_environment
lock_deployment
target=$(resolve_release "$FSM_RELEASES/$2")
previous=$(read_current)
[[ -n "$previous" ]] || fail 'There is no current release to roll back'
validate_images_config "$previous"
validate_images_config "$target"
if [[ -n "$restore" ]]; then restore=$(resolve_backup "$restore"); else assert_database_schema "$target"; fi
changed=0
restored=0
committed=0
emergency=''
recover() {
    local status=$? failed_snapshot=''
    trap - EXIT
    if [[ $status != 0 && $changed == 1 && $committed == 0 ]]; then
        printf 'Rollback failed; recovering previous configuration.\n' >&2
        if ! try_operation stop_services "$target"; then printf 'Could not stop writers; manual recovery required.\n' >&2; exit "$status"; fi
        if [[ $restored == 1 ]]; then
            # Preserve even candidate-era writes before returning to the emergency snapshot.
            if ! failed_snapshot=$(try_operation backup_database "$target"); then
                printf 'Could not preserve the failed candidate database; refusing another restore.\nEmergency backup: %s\n' "$emergency" >&2
                exit "$status"
            fi
            printf 'Failed candidate data preserved: %s\n' "$failed_snapshot" >&2
            if ! try_operation restore_database "$previous" "$emergency"; then
                printf 'Emergency restore failed; keep services stopped. Snapshot: %s\n' "$emergency" >&2
                exit "$status"
            fi
        fi
        if try_operation start_services "$previous" && try_operation verify_release "$previous"; then
            printf 'Previous release recovered: %s\n' "$previous" >&2
        else
            printf 'Recovery needs operator action. Emergency backup: %s\n' "$emergency" >&2
        fi
    fi
    exit "$status"
}
trap recover EXIT
changed=1
stop_services "$previous"
emergency=$(backup_database "$previous")
printf 'Pre-rollback emergency backup: %s\n' "$emergency"
if [[ -n "$restore" ]]; then
    # Mark before the operation: a late failure may occur after atomic replacement.
    restored=1
    restore_database "$target" "$restore"
fi
start_services "$target"
verify_release "$target"
switch_current "$target"
committed=1
printf 'Rollback verified: %s\n' "$target"
if [[ -n "$restore" ]]; then
    printf 'Point-in-time restore used: %s\nLater data remains in: %s\n' "$restore" "$emergency"
fi
