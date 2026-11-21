#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 2 && "$1" == --release ]] || { printf 'Usage: backup.sh --release DIRECTORY\n' >&2; exit 2; }
require_environment
lock_deployment
release=$(resolve_release "$2")
[[ "$(read_current)" == "$release" ]] || fail 'Online backup must use the current release'
validate_images_config "$release"
backup_database "$release"
