#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 2 && "$1" == --release ]] || { printf 'Usage: verify.sh --release DIRECTORY\n' >&2; exit 2; }
require_environment
lock_deployment
release=$(resolve_release "$2")
verify_release "$release"
printf 'Server-side verification passed. Public browser and real LLM checks are separate.\n'
