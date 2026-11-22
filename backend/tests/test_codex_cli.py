"""Real subprocess lifecycle tests; model traffic uses a tiny local fake CLI."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.core.config import Settings
from backend.app.core.errors import AppError
from backend.app.db.seed import demo_models
from backend.app.services.agents import AgentService
from backend.app.services.codex_cli import CodexCli, parse_completion


def configuration(tmp_path, **changes):
    return Settings(
        llm_api_style="codex_cli",
        llm_api_key="fixture-key",
        llm_model="fixture",
        codex_temp_root=tmp_path / "jobs",
        **changes,
    )


def wire_fake(monkeypatch, tmp_path, behavior, before_input=""):
    script = tmp_path / "fake.py"
    script.write_text(
        "import sys,json,time,os\n" + before_input + "\nsys.stdin.buffer.read()\n" + behavior,
        encoding="utf-8",
    )
    original = asyncio.create_subprocess_exec
    processes, commands = [], []

    async def spawn(*args, **kwargs):
        commands.append((args, kwargs))
        process = await original(sys.executable, "-u", str(script), **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    return processes, commands


SUCCESS = """
print(json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"answer"}}))
print(json.dumps({"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":3}}))
"""
MESSAGES = [
    {"role": "system", "content": "system instruction"},
    {"role": "user", "content": "private input"},
]


def test_cli_deadlines_are_bounded_and_do_not_expand_http_defaults():
    cli = Settings(llm_api_style="codex_cli")
    assert (cli.agent1_timeout, cli.agent2_timeout, cli.agent3_timeout) == (90, 90, 60)
    assert (cli.agent1_total_timeout, cli.agent2_total_timeout, cli.agent3_total_timeout) == (
        195,
        195,
        70,
    )
    assert Settings(llm_api_style="codex_cli", agent1_timeout=1).agent1_timeout == 1
    assert Settings().agent1_timeout == 30
    with pytest.raises(ValidationError):
        Settings(llm_api_style="codex_cli", agent1_timeout=91)
    with pytest.raises(ValidationError):
        Settings(agent1_timeout=31)


def test_real_child_success_environment_and_cleanup(monkeypatch, tmp_path):
    monkeypatch.setenv("SESSION_SECRET", "must-not-inherit")
    processes, commands = wire_fake(monkeypatch, tmp_path, SUCCESS)

    async def run():
        runner = CodexCli(configuration(tmp_path))
        assert await runner.complete(MESSAGES, timeout=3, json_output=True) == (
            "answer",
            {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
        )
        await runner.aclose()

    asyncio.run(run())
    command, options = commands[0]
    assert command[-1] == "-" and "private input" not in " ".join(command)
    assert "fixture-key" not in " ".join(command)
    assert "SESSION_SECRET" not in options["env"]
    assert options["env"]["FSM_CODEX_API_KEY"] == "fixture-key"
    assert not list((tmp_path / "jobs").iterdir())
    assert all(process.returncode is not None for process in processes)


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_real_child_output_overflow_does_not_deadlock(monkeypatch, tmp_path, stream):
    processes, _ = wire_fake(
        monkeypatch,
        tmp_path,
        f"sys.{stream}.write('x'*1048576)\nsys.{stream}.flush()\ntime.sleep(60)",
    )

    async def run():
        with pytest.raises(AppError) as caught:
            await CodexCli(configuration(tmp_path)).complete(MESSAGES, timeout=3, json_output=True)
        assert caught.value.code == "codex_output_too_large"

    asyncio.run(asyncio.wait_for(run(), 5))
    assert all(process.returncode is not None for process in processes)
    assert not list((tmp_path / "jobs").iterdir())


def test_real_child_timeout_is_reaped(monkeypatch, tmp_path):
    processes, _ = wire_fake(monkeypatch, tmp_path, "time.sleep(60)")

    async def run():
        with pytest.raises(AppError) as caught:
            await CodexCli(configuration(tmp_path)).complete(
                MESSAGES, timeout=0.15, json_output=True
            )
        assert caught.value.code == "llm_timeout"

    asyncio.run(asyncio.wait_for(run(), 5))
    assert all(process.returncode is not None for process in processes)
    assert not list((tmp_path / "jobs").iterdir())


def test_real_child_cancellation_and_close(monkeypatch, tmp_path):
    processes, _ = wire_fake(monkeypatch, tmp_path, "time.sleep(60)")

    async def run():
        runner = CodexCli(configuration(tmp_path))
        task = asyncio.create_task(runner.complete(MESSAGES, timeout=10, json_output=False))
        while not processes:
            await asyncio.sleep(0.01)
        await runner.aclose()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not runner.tasks

    asyncio.run(asyncio.wait_for(run(), 5))
    assert all(process.returncode is not None for process in processes)
    assert not list((tmp_path / "jobs").iterdir())


def test_repeated_cancellation_cannot_interrupt_cleanup(monkeypatch, tmp_path):
    processes, _ = wire_fake(monkeypatch, tmp_path, "time.sleep(60)")
    entered = asyncio.Event()
    release = asyncio.Event()

    async def run():
        runner = CodexCli(configuration(tmp_path))
        request = asyncio.create_task(runner.complete(MESSAGES, timeout=10, json_output=False))
        while not processes:
            await asyncio.sleep(0.01)
        process = processes[0]
        original_wait = process.wait

        async def delayed_wait():
            entered.set()
            await release.wait()
            return await original_wait()

        process.wait = delayed_wait
        request.cancel()
        await entered.wait()
        request.cancel()
        await asyncio.sleep(0)
        request.cancel()
        await asyncio.sleep(0)
        assert not request.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await request
        assert not runner.tasks

    asyncio.run(asyncio.wait_for(run(), 5))
    assert all(process.returncode is not None for process in processes)
    assert not list((tmp_path / "jobs").iterdir())


@pytest.mark.skipif(os.name != "posix", reason="Linux production process-group ownership")
def test_spawn_cancellation_reaps_process_group(monkeypatch, tmp_path):
    marker = tmp_path / "child-pid"
    processes, _ = wire_fake(
        monkeypatch,
        tmp_path,
        "time.sleep(60)",
        "child=os.fork()\nif child==0: time.sleep(60)\n"
        f"open({str(marker)!r}, 'w').write(str(child))\n",
    )
    normal = asyncio.create_subprocess_exec

    async def delayed(*args, **kwargs):
        process = await normal(*args, **kwargs)
        await asyncio.sleep(0.1)
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", delayed)

    async def run():
        runner = CodexCli(configuration(tmp_path))
        task = asyncio.create_task(runner.complete(MESSAGES, timeout=10, json_output=False))
        while not processes:
            await asyncio.sleep(0.01)
        while not marker.exists():
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(run(), 5))
    assert all(process.returncode is not None for process in processes)
    # A killed descendant can briefly be an init-owned zombie, but it must not
    # remain running or retain the output pipes after cancellation.
    stat = Path(f"/proc/{int(marker.read_text())}/stat")
    assert not stat.exists() or stat.read_text().split()[2] == "Z"


def test_queue_is_bounded_and_cancelled_waiter_releases_count(tmp_path):
    async def run():
        service = AgentService(configuration(tmp_path, codex_queue_limit=1))
        assert service._model_slots is service._review_slots
        async with service._slot(service._model_slots):

            async def waiting():
                async with service._slot(service._review_slots):
                    raise AssertionError("must not enter while occupied")

            waiter = asyncio.create_task(waiting())
            await asyncio.sleep(0)
            with pytest.raises(AppError) as caught:
                async with service._slot(service._model_slots):
                    pass
            assert caught.value.code == "llm_busy"
            waiter.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiter
            assert service._waiting == 0
        async with service._slot(service._review_slots):
            pass
        await service.aclose()

    asyncio.run(run())


def test_model_repair_holds_global_slot_against_review(tmp_path, monkeypatch):
    document = demo_models()["traffic_light"].model_dump()

    async def run():
        service = AgentService(configuration(tmp_path))
        repaired = asyncio.Event()
        release = asyncio.Event()
        calls = []

        async def completion(messages, *, timeout, json_output):
            calls.append(json_output)
            if len(calls) == 1:
                return "invalid JSON", {}
            if len(calls) == 2:
                repaired.set()
                await release.wait()
            return (json.dumps(document) if json_output else "review"), {}

        monkeypatch.setattr(service._codex, "complete", completion)
        model = asyncio.create_task(service.generate("traffic", "natural_language"))
        await asyncio.wait_for(repaired.wait(), 3)
        review = asyncio.create_task(
            service.review(
                document,
                {
                    "trace_id": "t",
                    "model_version_id": "v",
                    "version": 0,
                    "current_state": "red",
                    "trace_logs": [],
                },
            )
        )
        await asyncio.sleep(0)
        assert calls == [True, True]
        release.set()
        assert (await model).can_confirm
        assert (await review)["text"] == "review"
        assert calls == [True, True, False]
        await service.aclose()

    asyncio.run(run())


@pytest.mark.parametrize(
    "content",
    [
        b"{}",
        b'{"type":"turn.failed"}',
        b'{"type":"item.completed","item":{"type":"command_execution"}}',
        b'{"type":"turn.completed","usage":{}}',
    ],
)
def test_incomplete_or_tool_events_never_become_valid_completion(content):
    with pytest.raises(AppError):
        parse_completion(content, 0)


def test_startup_notice_is_allowed_but_runtime_error_fails_closed():
    notice = '{"type":"item.completed","item":{"type":"error","message":"startup"}}\n'
    start = '{"type":"turn.started"}\n'
    answer = (
        '{"type":"item.completed","item":{"type":"agent_message","text":"answer"}}\n'
        '{"type":"turn.completed","usage":{}}\n'
    )
    assert parse_completion((notice + start + answer).encode(), 0) == ("answer", {})
    with pytest.raises(AppError):
        parse_completion((start + notice + answer).encode(), 0)
    with pytest.raises(AppError):
        parse_completion((start + answer).encode(), 1)
