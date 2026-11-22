"""Bounded, tool-free Codex CLI inference. Never invoke user code or a shell."""

import asyncio
import contextlib
import json
import os
import shutil
import signal
from pathlib import Path
from uuid import uuid4

from backend.app.core.errors import AppError

STDOUT_LIMIT = 512 * 1024
STDERR_LIMIT = 64 * 1024
TEXT_LIMIT = 256 * 1024

# Verified against the pinned CLI and an actual captured Responses request.
# The runtime must advertise no tools; an adversarial unadvertised tool call
# is tested separately. No user config, MCP servers or project instructions.
DISABLED_FEATURES = (
    "shell_tool",
    "unified_exec",
    "shell_snapshot",
    "apply_patch_freeform",
    "apps",
    "multi_agent",
    "multi_agent_v2",
    "image_generation",
    "computer_use",
    "browser_use",
    "in_app_browser",
    "hooks",
    "memories",
    "js_repl",
    "code_mode",
    "code_mode_host",
    "code_mode_only",
    "skill_search",
    "skill_mcp_dependency_install",
    "plugins",
    "view_image",
    "sleep_tool",
    "request_permissions_tool",
    "goals",
)


def cli_command(settings, directory: Path) -> list[str]:
    options = {
        "model_provider": "fsm",
        "model_providers.fsm.name": "FSM Codex provider",
        "model_providers.fsm.base_url": settings.llm_base_url,
        "model_providers.fsm.env_key": "FSM_CODEX_API_KEY",
        "model_providers.fsm.wire_api": "responses",
        "model_providers.fsm.request_max_retries": 0,
        "model_providers.fsm.stream_max_retries": 0,
        "model_providers.fsm.stream_idle_timeout_ms": 20000,
        "model_reasoning_effort": "low",
        "model_instructions_file": str(directory / "instructions.md"),
        "history.persistence": "none",
        "project_doc_max_bytes": 0,
        "web_search": "disabled",
        "tools.update_plan.enabled": False,
        **{f"features.{feature}": False for feature in DISABLED_FEATURES},
    }
    command = [
        settings.codex_executable,
        "exec",
        "--ignore-user-config",
        "--ephemeral",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--color",
        "never",
        "--json",
        "-C",
        str(directory / "project"),
        "-m",
        settings.llm_model,
    ]
    for name, value in options.items():
        command.extend(["-c", name + "=" + json.dumps(value)])
    return [*command, "-"]


def cli_environment(settings, directory: Path) -> dict[str, str]:
    # Deliberately do not inherit the API's shared password, session secret,
    # database path, proxy variables, debug settings or other credentials.
    environment = {
        "PATH": os.defpath,
        "HOME": str(directory / "home"),
        "CODEX_HOME": str(directory / "home"),
        "TMPDIR": str(directory / "temp"),
        "TMP": str(directory / "temp"),
        "TEMP": str(directory / "temp"),
        "FSM_CODEX_API_KEY": settings.llm_api_key,
        "TOKIO_WORKER_THREADS": "1",
        "RUST_LOG": "off",
        "NO_COLOR": "1",
    }
    if os.name == "nt":
        for name in ("SystemRoot", "SYSTEMDRIVE", "WINDIR"):
            if name in os.environ:
                environment[name] = os.environ[name]
    return environment


def kill_process(process) -> None:
    # Kill the process group even when the direct child already exited: a
    # descendant retaining stdout must not outlive request cancellation.
    if os.name == "posix":
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
    elif process.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            process.kill()


async def finish_cleanup(task):
    """Finish an owned operation despite repeated cancellation of its caller."""
    interrupted = False
    while True:
        try:
            return await asyncio.shield(task), interrupted
        except asyncio.CancelledError:
            if task.done():
                return task.result(), True
            interrupted = True


def parse_completion(content: bytes, returncode: int) -> tuple[str, dict[str, int]]:
    if returncode != 0:
        raise AppError(502, "codex_failed", "Codex 调用失败，请稍后重试。")
    text = None
    usage = None
    completed = False
    turn_started = False
    try:
        for line in content.decode("utf-8").splitlines():
            event = json.loads(line)
            kind = event["type"]
            if kind == "turn.started":
                turn_started = True
            if kind in {"error", "turn.failed"}:
                raise ValueError("failed turn")
            if kind in {"item.started", "item.updated", "item.completed"}:
                item = event["item"]
                # The pinned CLI encodes startup configuration notices using
                # error items. A notice before the turn is not a failed turn;
                # errors during inference still fail closed and are not echoed.
                if item["type"] == "error" and not turn_started:
                    continue
                if item["type"] not in {"agent_message", "reasoning"}:
                    raise ValueError("unexpected tool item")
                if kind == "item.completed" and item["type"] == "agent_message":
                    text = item["text"]
            if kind == "turn.completed":
                completed = True
                usage = event.get("usage", {})
        if not completed or not isinstance(text, str) or not text.strip():
            raise ValueError("missing final answer")
        if len(text.encode()) > TEXT_LIMIT:
            raise ValueError("answer too large")
        counts = {}
        for source, target in (
            ("input_tokens", "prompt_tokens"),
            ("output_tokens", "completion_tokens"),
        ):
            if isinstance(usage, dict) and type(usage.get(source)) is int and usage[source] >= 0:
                counts[target] = usage[source]
        if "prompt_tokens" in counts and "completion_tokens" in counts:
            counts["total_tokens"] = counts["prompt_tokens"] + counts["completion_tokens"]
        return text, counts
    except (ValueError, TypeError, KeyError, AttributeError):
        raise AppError(502, "codex_invalid_response", "Codex 响应无效，请重试。") from None


class CodexCli:
    def __init__(self, settings):
        self.settings = settings
        self.tasks: set[asyncio.Task] = set()
        self.closed = False

    async def aclose(self):
        self.closed = True
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def complete(self, messages, *, timeout: float, json_output: bool):
        if self.closed:
            raise AppError(503, "codex_unavailable", "Codex 服务已关闭。")
        task = asyncio.current_task()
        self.tasks.add(task)
        directory = self.settings.codex_temp_root / uuid4().hex
        process = None
        readers = []
        try:
            directory.mkdir(parents=True, mode=0o700 if os.name != "nt" else 0o777)
            for name in ("home", "project", "temp"):
                (directory / name).mkdir()
            system = "\n\n".join(item["content"] for item in messages if item["role"] == "system")
            system += "\n仅处理输入文本并返回答案。不得调用工具或读取任何文件。"
            if json_output:
                system += "\n最终答案必须是完整的纯JSON对象，不要Markdown围栏。"
            (directory / "instructions.md").write_text(system, encoding="utf-8")
            prompt = json.dumps(
                [item for item in messages if item["role"] != "system"], ensure_ascii=False
            ).encode()

            async def collect(stream, maximum, keep):
                data = bytearray()
                size = 0
                while chunk := await stream.read(4096):
                    size += len(chunk)
                    if size > maximum:
                        raise AppError(502, "codex_output_too_large", "Codex 输出超过大小限制。")
                    if keep:
                        data.extend(chunk)
                return bytes(data)

            async def send():
                try:
                    process.stdin.write(prompt)
                    await process.stdin.drain()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                finally:
                    process.stdin.close()

            try:
                async with asyncio.timeout(timeout):
                    spawn = asyncio.create_task(
                        asyncio.create_subprocess_exec(
                            *cli_command(self.settings, directory),
                            cwd=directory / "project",
                            env=cli_environment(self.settings, directory),
                            stdin=asyncio.subprocess.PIPE,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE,
                            start_new_session=os.name == "posix",
                        )
                    )
                    try:
                        process = await asyncio.shield(spawn)
                    except asyncio.CancelledError:
                        # A process can have started before cancellation of the
                        # spawn await. Always obtain its handle for cleanup.
                        process, _ = await finish_cleanup(spawn)
                        raise
                    readers = [
                        asyncio.create_task(collect(process.stdout, STDOUT_LIMIT, True)),
                        asyncio.create_task(collect(process.stderr, STDERR_LIMIT, False)),
                        asyncio.create_task(send()),
                    ]
                    results = await asyncio.gather(*readers, process.wait())
                return parse_completion(results[0], process.returncode)
            except TimeoutError:
                raise AppError(504, "llm_timeout", "Codex 调用超时。") from None
            except OSError:
                raise AppError(502, "codex_unavailable", "无法启动 Codex 服务。") from None
        finally:

            async def cleanup():
                try:
                    if process is not None:
                        kill_process(process)
                    for reader in readers:
                        reader.cancel()
                    await asyncio.gather(*readers, return_exceptions=True)
                    if process is not None:

                        async def discard(stream):
                            while await stream.read(4096):
                                pass

                        # Drain killed children before wait: a pipe filled when
                        # the bounded reader rejected output must not deadlock.
                        await asyncio.gather(
                            discard(process.stdout), discard(process.stderr), process.wait()
                        )
                    if directory.exists():
                        shutil.rmtree(directory)
                except OSError:
                    raise AppError(
                        503, "codex_cleanup_failed", "Codex 临时目录清理失败。"
                    ) from None
                finally:
                    self.tasks.discard(task)

            # The request timeout, API total deadline and shutdown can cancel
            # the same request in succession. Cleanup owns a separate task and
            # is awaited to completion before any cancellation escapes.
            _, interrupted = await finish_cleanup(asyncio.create_task(cleanup()))
            if interrupted:
                raise asyncio.CancelledError
