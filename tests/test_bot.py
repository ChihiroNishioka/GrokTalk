import ast
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from threading import Event, Timer
import time
import traceback

import pytest

from groktalk import bot as bot_module
from groktalk.audio import write_wav
from groktalk.bot import CommandBot, MockBot
from groktalk.cli import main
from groktalk.codec import RawPcmCodec
from groktalk.commands import run_command
from groktalk.errors import BotError, CommandError
from groktalk.link.mock import MockTransport
from groktalk.pipeline import run_turn
from groktalk.stt import MockStt
from groktalk.tts import MockTts
from groktalk.types import AudioClip, BotHealth
from test_commands import assert_command_log, assert_safe_chain, command_logs


ROOT = Path(__file__).resolve().parents[1]
ARGV_SENTINEL = "private-argv-sentinel"
TEXT_SENTINEL = "private-text-sentinel"
REPLY_SENTINEL = "private-reply-sentinel"
STDERR_SENTINEL = "private-stderr-sentinel"


def command_bot(code, *, timeout=5):
    return CommandBot((sys.executable, "-c", code, ARGV_SENTINEL), timeout=timeout)


def test_mock_default_reply_compat():
    assert MockBot().ask("x").text == "答え:x"


def test_mock_fixed_reply_and_calls():
    bot = MockBot("  固定応答\n")
    assert bot.calls == 0
    assert bot.ask("質問").text == "固定応答"
    assert bot.ask("別の質問").text == "固定応答"
    assert bot.calls == 2


@pytest.mark.parametrize("healthy,reason", [(True, "ready"), (False, "unhealthy")])
def test_mock_health(healthy, reason):
    bot = MockBot(healthy=healthy)
    assert bot.health() == BotHealth(healthy, reason)
    assert bot.calls == 0


def test_command_passes_stdin_utf8(monkeypatch):
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("PYTHONUTF8", "0")
    monkeypatch.setenv("PYTHONCOERCECLOCALE", "0")
    bot = command_bot(
        "import sys; data = sys.stdin.buffer.read(); "
        "assert data.endswith(b'\\n') and not data.endswith(b'\\n\\n'); "
        "sys.stdout.buffer.write(b'  ' + data + b'  ')"
    )
    assert bot.ask("日本語の質問\n").text == "日本語の質問"


def test_command_no_text_in_argv():
    bot = command_bot("import sys; print(sys.argv[1:])")
    assert bot.ask(TEXT_SENTINEL).text == repr([ARGV_SENTINEL])


def test_command_health_missing(tmp_path):
    missing = tmp_path / "missing"
    assert CommandBot((str(missing),)).health() == BotHealth(False, "not_executable")
    missing.touch()
    assert CommandBot((str(missing),)).health() == BotHealth(False, "not_executable")
    assert CommandBot(()).health() == BotHealth(False, "not_configured")


def test_command_health_ok(tmp_path, monkeypatch):
    assert CommandBot((sys.executable,)).health() == BotHealth(True, "ready")
    executable = tmp_path / "bot-fixture"
    executable.touch()
    executable.chmod(0o700)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert CommandBot((executable.name,)).health() == BotHealth(True, "ready")
    assert CommandBot(("missing",)).health() == BotHealth(False, "not_executable")


@pytest.mark.parametrize("size", [65536, 65537])
def test_command_too_long(size):
    bot = command_bot(f"import sys; sys.stdout.buffer.write(b'x' * {size})")
    if size == 65536:
        assert len(bot.ask("質問").text) == size
    else:
        with pytest.raises(BotError) as raised:
            bot.ask("質問")
        assert raised.value.code == "too_long"
        assert str(raised.value) == "Bot reply is too long."


@pytest.mark.parametrize("adapter", ["mock", "command"])
def test_cancel_idle_is_noop(adapter):
    bot = MockBot("応答") if adapter == "mock" else command_bot("print('ok')")
    bot.cancel()
    bot.cancel()
    assert bot.ask("質問").text


@pytest.mark.parametrize("interrupt", ["cancel", "timeout"])
def test_run_command_cancel_event_kills_group(tmp_path, interrupt):
    pid_file = tmp_path / "pid"
    ready = tmp_path / "ready"
    survived = tmp_path / "survived"
    child_code = (
        "import pathlib, time; "
        f"pathlib.Path({str(ready)!r}).touch(); time.sleep(1); "
        f"pathlib.Path({str(survived)!r}).touch()"
    )
    parent_code = (
        "import os, pathlib, subprocess, sys, time; "
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid())); "
        f"subprocess.Popen([sys.executable, '-c', {child_code!r}]); "
        "time.sleep(20)"
    )
    cancel_event = Event()

    def cancel_after_ready():
        deadline = time.monotonic() + 2
        while not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        cancel_event.set()

    if interrupt == "cancel":
        timer = Timer(0, cancel_after_ready)
        timer.start()
        try:
            with pytest.raises(CommandError, match=r"^External command was cancelled\.$"):
                run_command(
                    (sys.executable, "-c", parent_code),
                    input=None, timeout=4, cancel_event=cancel_event,
                )
        finally:
            timer.join()
    else:
        with pytest.raises(BotError) as raised:
            command_bot(parent_code, timeout=0.4).ask(TEXT_SENTINEL)
        assert raised.value.code == "timeout"
    assert ready.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    assert time.time() - ready.stat().st_mtime < 1
    time.sleep(max(0, ready.stat().st_mtime + 1.1 - time.time()))
    assert not survived.exists()


def test_bot_module_has_no_network_imports():
    for path in (ROOT / "src").rglob("*.py"):
        modules = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                modules.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
                modules.update(f"{node.module}.{alias.name}" for alias in node.names)
        assert not any(
            name == blocked or name.startswith(blocked + ".")
            for name in modules for blocked in ("socket", "http.server", "urllib.request")
        ), path.relative_to(ROOT)


def test_no_grokwatch_ports_or_labels():
    blocked = re.compile(rb"8765|8767|8443|com\.grokwatch")
    for folder in ("src", "deploy"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                assert not blocked.search(path.read_bytes()), path.relative_to(ROOT)


CASES = [
    ("timeout", {"delay": 1, "timeout": 0.2}, "import time; time.sleep(20)", "Bot timed out."),
    ("empty", {"reply": ""}, "print('  ')", "Bot returned no reply."),
    ("failed", {"error": "failed"}, f"print({REPLY_SENTINEL!r}); raise SystemExit(3)", "Bot command failed."),
    ("cancelled", {"delay": 5}, "import time; time.sleep(20)", "Bot request was cancelled."),
    ("encoding", {"error": "encoding"}, f"sys.stdout.buffer.write({REPLY_SENTINEL.encode()!r} + b'\\xff')", "Bot output must be UTF-8."),
]


@pytest.mark.parametrize("code,mock_options,child_code,message", CASES)
@pytest.mark.parametrize("adapter", ["mock", "command"])
def test_adapters_report_same_safe_errors(code, mock_options, child_code, message, adapter, command_logs):
    child_code = f"import sys; print({STDERR_SENTINEL!r}, file=sys.stderr); {child_code}"
    bot = (
        MockBot(**mock_options)
        if adapter == "mock"
        else command_bot(child_code, timeout=mock_options.get("timeout", 5))
    )
    timer = None
    if code == "cancelled":
        timer = Timer(0.1, bot.cancel)
        timer.start()
    try:
        with pytest.raises(BotError) as raised:
            bot.ask(TEXT_SENTINEL)
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
    assert raised.value.code == code
    assert str(raised.value) == message
    formatted = "".join(traceback.format_exception(raised.value))
    for sentinel in (ARGV_SENTINEL, TEXT_SENTINEL, REPLY_SENTINEL, STDERR_SENTINEL):
        assert sentinel not in formatted
    assert_safe_chain(raised.value, message)
    if adapter == "mock":
        assert not command_logs.read_text()
        if code == "cancelled":
            assert bot.calls == 1
    else:
        assert_command_log(command_logs, "ok" if code in {"empty", "encoding"} else code)


@pytest.mark.parametrize("executable", ["missing", "bad\x00argument"])
def test_command_start_failure_hides_path(tmp_path, executable):
    path = str(tmp_path / f"{ARGV_SENTINEL}-{executable}")
    with pytest.raises(BotError) as raised:
        CommandBot((path,)).ask(TEXT_SENTINEL)
    assert raised.value.code == "failed"
    assert str(raised.value) == "Bot command failed."
    formatted = "".join(traceback.format_exception(raised.value))
    assert ARGV_SENTINEL not in formatted
    assert TEXT_SENTINEL not in formatted


@pytest.mark.parametrize(
    "code,message",
    [
        ("timeout", "Bot timed out."),
        ("empty", "Bot returned no reply."),
        ("cancelled", "Bot request was cancelled."),
    ],
)
def test_pipeline_bot_error_no_send(code, message):
    link = MockTransport()
    result = run_turn(link, RawPcmCodec(), MockStt(), MockBot(error=code), MockTts())
    assert not result.ok
    assert result.error == message
    assert link.sent_audio == []


@pytest.mark.parametrize("with_output", [False, True])
def test_cli_bot_failure_hides_sentinels(tmp_path, monkeypatch, capsys, with_output):
    input_wav = tmp_path / "input.wav"
    write_wav(input_wav, AudioClip(b"\x00\x00" * 160))
    monkeypatch.setenv(
        "GROKTALK_STT_COMMAND", json.dumps([sys.executable, "-c", f"print({TEXT_SENTINEL!r})"])
    )
    child_code = (
        "import sys; "
        f"print({REPLY_SENTINEL!r}); print({STDERR_SENTINEL!r}, file=sys.stderr); "
        "print(sys.stdin.read(), file=sys.stderr); raise SystemExit(3)"
    )
    monkeypatch.setenv(
        "GROKTALK_BOT_COMMAND", json.dumps([sys.executable, "-c", child_code, ARGV_SENTINEL])
    )
    args = ["conversation", str(input_wav)]
    if with_output:
        args.extend(["--output", str(tmp_path / "output.aiff")])
    assert main(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "Conversation command failed.\n" if with_output else "Bot command failed.\n"
    )
    for sentinel in (ARGV_SENTINEL, TEXT_SENTINEL, REPLY_SENTINEL, STDERR_SENTINEL):
        assert sentinel not in captured.err


def test_docs_bot_contract():
    doc = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    bot_section = doc.split("## Bot アダプタ", 1)[1].split("\n## ", 1)[0]
    protocol, webhook = bot_section.split("### 将来の webhook", 1)
    assert all(name in protocol for name in ("ask", "health", "cancel", "未確認"))
    assert all(name in webhook for name in ("reply_token", "未確認"))
    assert not re.search(r"https?://", doc)


def test_too_long_stops_a_running_command():
    code = (
        "import sys, time; sys.stdout.buffer.write(b'a' * 65537); sys.stdout.buffer.flush(); "
        "time.sleep(20)"
    )
    bot = CommandBot((sys.executable, "-c", code), timeout=8)
    started = time.monotonic()
    with pytest.raises(BotError) as raised:
        bot.ask("q")
    assert raised.value.code == "too_long"
    assert time.monotonic() - started < 4


def test_timeout_leaves_grandchild_in_new_session(tmp_path):
    marker = tmp_path / "grandchild-pid"
    heartbeat = tmp_path / "heartbeat"
    script = tmp_path / "spawn.py"
    script.write_text(
        "import os, time, pathlib, sys\n"
        "child = os.fork()\n"
        "if child == 0:\n"
        "    os.setsid()\n"
        "    pathlib.Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "    until = time.monotonic() + 20\n"
        "    while time.monotonic() < until:\n"
        "        pathlib.Path(sys.argv[2]).touch()\n"
        "        time.sleep(0.01)\n"
        "else:\n"
        "    os.waitpid(child, 0)\n"
    )
    # A heartbeat also distinguishes a running grandchild from a zombie.
    argv = (sys.executable, str(script), str(marker), str(heartbeat))
    try:
        with pytest.raises(CommandError, match=r"^External command timed out\.$"):
            run_command(argv, input=None, timeout=0.5)
        before = heartbeat.stat().st_mtime_ns
        deadline = time.monotonic() + 1
        while heartbeat.stat().st_mtime_ns == before and time.monotonic() < deadline:
            time.sleep(0.01)
        assert heartbeat.stat().st_mtime_ns > before
    finally:
        if marker.exists():
            try:
                os.kill(int(marker.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_timeout_after_stdout_is_closed():
    code = "import os, time; os.close(1); time.sleep(20)"
    started = time.monotonic()
    with pytest.raises(CommandError, match=r"^External command timed out\.$"):
        run_command((sys.executable, "-c", code), input=None, timeout=0.3)
    assert time.monotonic() - started < 2


def test_cancel_after_stdout_is_closed():
    code = "import os, time; os.close(1); time.sleep(20)"
    event = Event()
    Timer(0.15, event.set).start()
    started = time.monotonic()
    with pytest.raises(CommandError, match=r"^External command was cancelled\.$"):
        run_command((sys.executable, "-c", code), input=None, timeout=8, cancel_event=event)
    assert time.monotonic() - started < 2


def test_timeout_hides_argv_if_wait_after_kill_expires(monkeypatch):
    original = subprocess.Popen.wait
    argv = (sys.executable, "-c", "import time; time.sleep(20)", ARGV_SENTINEL)

    expired = Event()

    def wait_or_expire(self, timeout=None, *args, **kwargs):
        if timeout is not None and self.args[1:2] == ["-I"]:
            expired.set()
            original(self, timeout=timeout, *args, **kwargs)
            raise subprocess.TimeoutExpired(argv, timeout)
        return original(self, timeout=timeout, *args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "wait", wait_or_expire)
    with pytest.raises(CommandError, match=r"^External command timed out\.$") as caught:
        run_command(argv, input=None, timeout=0.25)
    formatted = "".join(traceback.format_exception(caught.value))
    assert ARGV_SENTINEL not in str(caught.value)
    assert ARGV_SENTINEL not in formatted
    assert expired.is_set()


@pytest.mark.parametrize("case", ["empty_argv", "invalid_question", "unexpected"])
def test_command_bot_failures_before_command_log(case, monkeypatch, command_logs):
    question = TEXT_SENTINEL
    bot = command_bot("print('unused')")
    if case == "empty_argv":
        bot = CommandBot(())
    if case == "invalid_question":
        question += "\ud800"
    if case == "unexpected":
        def fail(*args, **kwargs):
            raise RuntimeError(TEXT_SENTINEL)

        monkeypatch.setattr(bot_module, "run_command", fail)
    with pytest.raises(BotError) as caught:
        bot.ask(question)
    assert caught.value.code == "failed"
    assert_safe_chain(caught.value, "Bot command failed.")
    assert not command_logs.read_text()


@pytest.mark.parametrize("stage", ["enter", "exit", "interrupt"])
def test_command_bot_request_boundary(monkeypatch, stage):
    @contextmanager
    def request():
        if stage == "enter":
            raise RuntimeError(TEXT_SENTINEL)
        yield Event()
        if stage == "interrupt":
            raise KeyboardInterrupt
        raise RuntimeError(TEXT_SENTINEL)

    bot = command_bot("print('ok')")
    monkeypatch.setattr(bot, "_request", request)
    if stage == "interrupt":
        with pytest.raises(KeyboardInterrupt):
            bot.ask(TEXT_SENTINEL)
    else:
        with pytest.raises(BotError) as caught:
            bot.ask(TEXT_SENTINEL)
        assert_safe_chain(caught.value, "Bot command failed.")
        assert caught.value.code == "failed"


def test_command_bot_normalizes_response_newlines():
    bot = command_bot("import sys; sys.stdout.buffer.write(b'a\\r\\nb\\r\\n')")
    assert bot.ask(TEXT_SENTINEL).text == "a\nb"


def test_command_bot_constructs_public_error_after_handling_internal_errors():
    module = ast.parse((ROOT / "src" / "groktalk" / "bot.py").read_text())
    bot = next(node for node in module.body if isinstance(node, ast.ClassDef) and node.name == "CommandBot")
    ask = next(node for node in bot.body if isinstance(node, ast.FunctionDef) and node.name == "ask")
    calls = [
        node for node in ast.walk(bot)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "BotError"
    ]
    raises = [
        node for statement in ask.body if not isinstance(statement, (ast.Try, ast.With))
        for node in ast.walk(statement) if isinstance(node, ast.Raise)
    ]
    assert len(calls) == 1
    assert len(raises) == 1
    assert raises[0].exc is calls[0]
    assert isinstance(raises[0].cause, ast.Constant) and raises[0].cause.value is None
