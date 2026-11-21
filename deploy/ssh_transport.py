"""Pinned-host SSH upload for one immutable FSM release; no local Docker.

Use Upload.ps1 to initialize workspace caches. Passwords come from an explicitly
named file. Unknown or changed SSH host keys are rejected, never enrolled here.
"""

import argparse
import codecs
import hashlib
import json
import re
import shlex
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

import paramiko
from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TAG_PATTERN = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}\Z")
SERVER_PATTERN = re.compile(r"([a-zA-Z_][a-zA-Z0-9_-]*)@([a-zA-Z0-9][a-zA-Z0-9.-]*)\Z")
DEPLOY_FILES = (
    "common.sh",
    "sqlite_admin.py",
    "smoke.py",
    "server-start.sh",
    "verify.sh",
    "backup.sh",
    "rollback.sh",
)
SECRET_NAMES = {"SHARED_PASSWORD", "SESSION_SECRET", "LLM_API_KEY"}


def ordinary_file(path: Path, *, boundary: Path | None = None) -> Path:
    candidate = path.absolute()
    if not candidate.is_file():
        raise ValueError(f"Required local file is missing: {candidate.name}")
    if boundary is not None:
        boundary = boundary.resolve()
        if not candidate.resolve().is_relative_to(boundary):
            raise ValueError("Release input resolves outside its designated project directory")
    for item in [candidate, *candidate.parents]:
        if item.is_symlink() or item.is_junction():
            raise ValueError("Release input paths may not traverse links")
        if item == PROJECT_ROOT or item == boundary:
            break
    return candidate.resolve()


def sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


class RedactedStream:
    """Incrementally redact known secrets across received chunk boundaries."""

    def __init__(self, target: TextIO, secrets: list[str]):
        self.target = target
        self.secrets = sorted({value for value in secrets if value}, key=len, reverse=True)
        self.pending = ""
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.tail = max((len(value) - 1 for value in self.secrets), default=0)

    def write(self, content: bytes, *, final: bool = False) -> None:
        self.pending += self.decoder.decode(content, final=final)
        safe_end = len(self.pending) if final else max(0, len(self.pending) - self.tail)
        cursor = 0
        result = []
        while cursor < safe_end:
            match = next(
                (secret for secret in self.secrets if self.pending.startswith(secret, cursor)), None
            )
            if match:
                result.append("[REDACTED]")
                cursor += len(match)
            else:
                result.append(self.pending[cursor])
                cursor += 1
        self.pending = self.pending[cursor:]
        if result:
            self.target.write("".join(result))
            self.target.flush()


def execute(client: paramiko.SSHClient, command: str, timeout: int, secrets: list[str]) -> int:
    stdin, stdout, _ = client.exec_command(command, timeout=min(timeout, 30))
    stdin.close()
    channel = stdout.channel
    channel.settimeout(min(timeout, 30))
    out = RedactedStream(sys.stdout, secrets)
    error = RedactedStream(sys.stderr, secrets)
    deadline = time.monotonic() + timeout
    try:
        while True:
            if channel.recv_ready():
                out.write(channel.recv(65536))
            if channel.recv_stderr_ready():
                error.write(channel.recv_stderr(65536))
            if (
                channel.exit_status_ready()
                and not channel.recv_ready()
                and not channel.recv_stderr_ready()
            ):
                return channel.recv_exit_status()
            if time.monotonic() >= deadline:
                raise TimeoutError("Remote command deadline reached; inspect state before retry")
            time.sleep(0.05)
    finally:
        out.write(b"", final=True)
        error.write(b"", final=True)
        channel.close()


def upload_file(
    sftp: paramiko.SFTPClient, source: Path, target: str, mode: int, deadline: float
) -> None:
    with source.open("rb") as local, sftp.open(target, "wx") as remote:
        remote.set_pipelined(True)
        while block := local.read(1024 * 1024):
            if time.monotonic() >= deadline:
                raise TimeoutError("Upload deadline reached; partial release retained")
            remote.write(block)
        remote.flush()
    sftp.chmod(target, mode)
    if sftp.stat(target).st_size != source.stat().st_size:
        raise ValueError("Uploaded file size differs from the local source")


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("server", "password-file", "known-hosts", "tag", "archive", "prod-env"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--port", type=int, default=22)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    if not TAG_PATTERN.fullmatch(args.tag) or not SERVER_PATTERN.fullmatch(args.server):
        parser.error("Use a safe release tag and user@host without shell metacharacters")
    if not 1 <= args.port <= 65535 or not 30 <= args.timeout <= 7200:
        parser.error("Invalid port or timeout outside 30-7200 seconds")
    return args


def main() -> int:
    args = parse_arguments()
    client = paramiko.SSHClient()
    password = None
    report = {
        "server": args.server,
        "tag": args.tag,
        "status": "preflight",
        "local_docker_used": False,
    }
    report_path = None
    try:
        password_path = Path(args.password_file)
        if not password_path.is_absolute():
            raise ValueError("Password file must be an explicit absolute path")
        password_path = ordinary_file(password_path)
        known_hosts = ordinary_file(Path(args.known_hosts))
        archive = ordinary_file(Path(args.archive), boundary=PROJECT_ROOT / ".artifacts")
        if archive.name != f"fsm-{args.tag}.tar.gz":
            raise ValueError("Archive filename must match the requested release tag")
        with archive.open("rb") as source:
            if source.read(2) != b"\x1f\x8b":
                raise ValueError("Release archive is not gzip data")
        checksum_file = ordinary_file(
            Path(str(archive) + ".sha256"), boundary=PROJECT_ROOT / ".artifacts"
        )
        checksum = checksum_file.read_text(encoding="utf-8-sig").strip()
        expected = re.fullmatch(r"([a-fA-F0-9]{64})\s+\*?([^\r\n]+)", checksum)
        if not expected or expected[2] != archive.name or sha256(archive) != expected[1].lower():
            raise ValueError("Archive checksum file/name/content does not match")
        archive_hash = expected[1].lower()
        environment = ordinary_file(Path(args.prod_env), boundary=PROJECT_ROOT)
        if environment != PROJECT_ROOT / ".env.prod":
            raise ValueError("Production configuration must be project/.env.prod")
        config = dotenv_values(environment, interpolate=False)
        if (
            config.get("APP_IMAGE_API") != f"fsm-api:{args.tag}"
            or config.get("APP_IMAGE_WEB") != f"fsm-web:{args.tag}"
        ):
            raise ValueError("Production image tags must match the release tag")
        if (
            len(config.get("SHARED_PASSWORD") or "") < 8
            or len(config.get("SESSION_SECRET") or "") < 32
        ):
            raise ValueError("Production authentication configuration is incomplete")
        deploy_sources = [
            ordinary_file(PROJECT_ROOT / "deploy" / name, boundary=PROJECT_ROOT / "deploy")
            for name in DEPLOY_FILES
        ]
        for source in deploy_sources:
            content = source.read_bytes()
            if b"\r" in content or content.startswith(b"\xef\xbb\xbf"):
                raise ValueError("Deployment scripts must use UTF-8 without BOM and LF")
        compose = ordinary_file(PROJECT_ROOT / "docker-compose.yml", boundary=PROJECT_ROOT)
        username, hostname = SERVER_PATTERN.fullmatch(args.server).groups()
        client.load_host_keys(str(known_hosts))
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        lookup = hostname if args.port == 22 else f"[{hostname}]:{args.port}"
        if client.get_host_keys().lookup(lookup) is None:
            raise ValueError("Known-hosts has no pinned key for this exact host and port")
        password = password_path.read_text(encoding="utf-8-sig").rstrip("\r\n")
        if not password:
            raise ValueError("Password file is empty")
        secrets = [password, *(config.get(name) or "" for name in SECRET_NAMES)]
        config = None
        client.connect(
            hostname,
            port=args.port,
            username=username,
            password=password,
            look_for_keys=False,
            allow_agent=False,
            timeout=15,
            banner_timeout=15,
            auth_timeout=15,
        )
        password = None
        client.get_transport().set_keepalive(15)
        report_path = (
            PROJECT_ROOT
            / ".artifacts"
            / f"upload-{args.tag}-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.json"
        )
        if report_path.exists():
            raise ValueError("Upload report already exists; no server mutation performed")
        report.update({"archive_sha256": archive_hash, "started_at": datetime.now(UTC).isoformat()})
        remote = f"/opt/fsm/releases/{args.tag}"
        preflight = "\n".join(
            [
                "set -euo pipefail",
                "[[ $(uname -s) == Linux ]]",
                "command -v docker >/dev/null",
                "docker compose version >/dev/null",
                "[[ $(docker info --format '{{.OSType}}') == linux ]]",
                "[[ -d /opt/fsm && ! -L /opt/fsm && $(realpath -e /opt/fsm) == /opt/fsm ]]",
                "[[ -d /opt/fsm/releases && ! -L /opt/fsm/releases ]]",
                "[[ $(realpath -e /opt/fsm/releases) == /opt/fsm/releases ]]",
                "printf 'Pinned SSH host and Linux Docker preflight passed.\\n'",
            ]
        )
        report["status"] = "remote-preflight"
        if execute(client, "bash -c " + shlex.quote(preflight), args.timeout, secrets):
            raise RuntimeError("Remote prerequisite validation failed")
        create = (
            f"set -euo pipefail; umask 077; mkdir -m 0700 -- {shlex.quote(remote)}; "
            f"mkdir -m 0700 -- {shlex.quote(remote + '/deploy')}"
        )
        if execute(client, "bash -c " + shlex.quote(create), args.timeout, secrets):
            raise RuntimeError("Remote release tag already exists or cannot be reserved")
        report["status"] = "uploading"
        deadline = time.monotonic() + args.timeout
        with client.open_sftp() as sftp:
            sftp.get_channel().settimeout(min(args.timeout, 30))
            sources = [
                (archive, f"{remote}/{archive.name}", 0o600),
                (checksum_file, f"{remote}/{checksum_file.name}", 0o600),
                (compose, f"{remote}/docker-compose.yml", 0o644),
                (environment, f"{remote}/.env.prod", 0o600),
            ]
            sources.extend(
                (source, f"{remote}/deploy/{source.name}", 0o644) for source in deploy_sources
            )
            for source, destination, mode in sources:
                upload_file(sftp, source, destination, mode, deadline)
                print(f"Uploaded {source.name}", flush=True)
        report["status"] = "starting"
        command = (
            f"bash {shlex.quote(remote + '/deploy/server-start.sh')} "
            f"{shlex.quote(args.tag)} {archive_hash}"
        )
        status = execute(client, command, args.timeout, secrets)
        report["remote_exit_code"] = status
        if status:
            raise RuntimeError("Remote verification failed; release evidence retained")
        report["status"] = "passed"
        print(f"Remote deployment passed: {remote}", flush=True)
        return 0
    except (OSError, ValueError, RuntimeError, paramiko.SSHException) as exc:
        report["failed_stage"] = report["status"]
        report["status"] = "failed"
        if isinstance(exc, paramiko.BadHostKeyException):
            reason = "Pinned SSH host key changed; connection rejected"
        elif isinstance(exc, paramiko.AuthenticationException):
            reason = "SSH authentication failed"
        elif isinstance(exc, TimeoutError):
            reason = "Deadline exceeded; remote action may still run. Inspect it before retrying"
        elif isinstance(exc, (ValueError, RuntimeError)):
            reason = str(exc)
        else:
            reason = type(exc).__name__
        print(f"Release transport failed: {reason}", file=sys.stderr)
        return 1
    finally:
        password = None
        client.close()
        if report_path:
            report["finished_at"] = datetime.now(UTC).isoformat()
            try:
                with report_path.open("x", encoding="utf-8", newline="\n") as stream:
                    json.dump(report, stream, indent=2)
                    stream.write("\n")
            except OSError:
                print(
                    "Could not save local evidence; server state was not changed again",
                    file=sys.stderr,
                )


if __name__ == "__main__":
    raise SystemExit(main())
