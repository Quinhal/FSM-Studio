"""Run isolated HTTP APIs and a deterministic HTTP provider for browser tests.

Launch only through the acceptance runner. The secure-cookie API remains on
loopback HTTP behind the runner's local TLS proxy, just like a deployment proxy.
No production module exposes fixture controls or imports this entrypoint.
"""

import asyncio
import os
import signal
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import uvicorn

from backend.app.core.config import PROJECT_ROOT, Settings
from backend.tests.e2e_provider import FIXTURE_KEY, create_provider

FIXTURE_PASSWORD = "e2e-shared-password"
FIXTURE_SECRET = "e2e-session-secret-fixed-only-for-local-tests"


@dataclass(frozen=True)
class FixtureConfig:
    run_dir: Path
    api_port: int
    provider_port: int
    secure_api_port: int
    http_port: int
    https_port: int


def load_fixture_config(environment: Mapping[str, str] | None = None) -> FixtureConfig:
    environment = os.environ if environment is None else environment
    raw_directory = environment.get("FSM_E2E_RUN_DIR")
    if not raw_directory:
        raise ValueError("FSM_E2E_RUN_DIR is required; production storage is never a fallback")
    run_dir = Path(raw_directory).resolve()
    safe_root = (PROJECT_ROOT / ".tmp" / "e2e").resolve()
    if (
        not safe_root.is_relative_to(PROJECT_ROOT.resolve())
        or run_dir == safe_root
        or not run_dir.is_relative_to(safe_root)
    ):
        raise ValueError("FSM_E2E_RUN_DIR must resolve to a run folder inside .tmp/e2e")
    ports = {
        "api_port": int(environment.get("FSM_E2E_API_PORT", "18767")),
        "provider_port": int(environment.get("FSM_E2E_PROVIDER_PORT", "18768")),
        "secure_api_port": int(environment.get("FSM_E2E_SECURE_API_PORT", "18769")),
        "http_port": int(environment.get("FSM_E2E_HTTP_PORT", "18765")),
        "https_port": int(environment.get("FSM_E2E_HTTPS_PORT", "18766")),
    }
    if any(port < 1024 or port > 65535 for port in ports.values()):
        raise ValueError("Fixture ports must be unprivileged TCP ports")
    if len(set(ports.values())) != len(ports):
        raise ValueError("Fixture ports must be distinct")
    if environment.get("FSM_E2E_KEY", FIXTURE_KEY) != FIXTURE_KEY:
        raise ValueError("The local provider accepts only the documented dummy fixture key")
    return FixtureConfig(run_dir=run_dir, **ports)


def fixture_settings(config: FixtureConfig, *, secure: bool) -> Settings:
    return Settings(
        database_path=config.run_dir / ("secure.sqlite3" if secure else "fsm.sqlite3"),
        shared_password=FIXTURE_PASSWORD,
        session_secret=FIXTURE_SECRET,
        cookie_secure=secure,
        demo_entry_enabled=True,
        allowed_origins=(
            (f"https://127.0.0.1:{config.https_port}",)
            if secure
            else (f"http://127.0.0.1:{config.http_port}",)
        ),
        llm_base_url=f"http://127.0.0.1:{config.provider_port}/v1",
        llm_api_key=FIXTURE_KEY,
        llm_model="deterministic-e2e-model",
        llm_queue_timeout=0.2,
        agent1_timeout=0.6,
        agent2_timeout=0.6,
        agent3_timeout=5,
        agent1_total_timeout=2,
        agent2_total_timeout=2,
        agent3_total_timeout=6,
    )


class ManagedServer(uvicorn.Server):
    @contextmanager
    def capture_signals(self) -> Iterator[None]:
        # One shared handler shuts down all three servers, including on Windows.
        yield


async def serve(config: FixtureConfig) -> None:
    settings = fixture_settings(config, secure=False)
    # main.py also constructs an unused module-level app. Keep even that import
    # independent of real user keys or invalid production environment settings.
    with patch.object(Settings, "from_env", return_value=settings):
        from backend.app.main import create_app

    config.run_dir.mkdir(parents=True, exist_ok=True)
    apps = (
        (create_provider(), config.provider_port),
        (create_app(settings), config.api_port),
        (create_app(fixture_settings(config, secure=True)), config.secure_api_port),
    )
    servers = [
        ManagedServer(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                log_level="warning",
                access_log=False,
                timeout_graceful_shutdown=3,
            )
        )
        for app, port in apps
    ]
    signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGBREAK"):
        signals.append(signal.SIGBREAK)
    previous_handlers = {sig: signal.getsignal(sig) for sig in signals}

    def stop(*_args: object) -> None:
        for server in servers:
            server.should_exit = True

    for sig in signals:
        signal.signal(sig, stop)
    tasks = [asyncio.create_task(server.serve()) for server in servers]
    try:
        while not all(server.started for server in servers):
            if any(task.done() for task in tasks):
                raise RuntimeError("An E2E fixture server exited before readiness")
            await asyncio.sleep(0.02)
        print(
            f"E2E ready: API={config.api_port}, secure API={config.secure_api_port}, "
            f"provider={config.provider_port}; loopback only",
            flush=True,
        )
        # Completion of any server must stop its siblings as well.
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stop()
        await asyncio.gather(*tasks, return_exceptions=True)
        for sig, previous in previous_handlers.items():
            signal.signal(sig, previous)


def main() -> None:
    asyncio.run(serve(load_fixture_config()))


if __name__ == "__main__":
    main()
