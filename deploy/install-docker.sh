#!/usr/bin/env bash
set -euo pipefail

# Administrator bootstrap for the explicitly selected Alibaba Cloud Linux host.
# Uses the distribution's signed repository, never curl | sh or an open daemon.
[[ $(id -u) == 0 ]] || { echo 'Run as root.' >&2; exit 1; }
[[ -f /etc/alinux-release ]] || grep -q '^ID="alinux"' /etc/os-release
command -v dnf >/dev/null
if ! command -v docker >/dev/null; then
    dnf install -y docker docker-compose-plugin
fi
docker compose version >/dev/null
install -d -m 0755 /etc/docker
if [[ ! -e /etc/docker/daemon.json ]]; then
    cat > /etc/docker/daemon.json <<'EOF'
{
  "log-driver": "json-file",
  "log-opts": {"max-size": "10m", "max-file": "3"},
  "live-restore": true
}
EOF
    chmod 0644 /etc/docker/daemon.json
fi
systemctl enable --now docker
docker version --format 'Client={{.Client.Version}} Server={{.Server.Version}}'
docker compose version
docker info --format 'OS={{.OSType}} CPUs={{.NCPU}} Memory={{.MemTotal}} Driver={{.Driver}}'
install -d -m 0750 /opt/fsm /opt/fsm/releases /opt/fsm/builds
install -d -m 0700 /opt/fsm/backups
free -m
