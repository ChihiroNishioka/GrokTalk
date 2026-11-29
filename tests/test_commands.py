import ast
import errno
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from threading import Event, Thread, Timer
import traceback

import pytest

from groktalk import commands
from groktalk.commands import run_command
from groktalk.errors import CommandError
from groktalk.logs import configure_logging, reset_logging
from test_logs import assert_no_canaries


def test_run_command_passes_input_and_returns_output():
    result = run_command(
        (sys.executable, "-c", "import sys; print(sys.stdin.read().strip())"),
        input="こんにちは\n",
        timeout=5,
    )
    assert result == "こんにちは\n".encode()


def test_timeout_raises_without_leaking_arguments_or_leaving_process(tmp_path, monkeypatch):
    pid_file = tmp_path / "pid"
    code = "import os, time; open(os.environ['PID_FILE'], 'w').write(str(os.getpid())); time.sleep(20)"
    monkeypatch.setenv("PID_FILE", str(pid_file))
    with pytest.raises(CommandError) as raised:
        run_command(
            (sys.executable, "-c", code),
            input=None,
            timeout=0.2,
        )
    assert str(pid_file) not in str(raised.value)
    process_id = int(pid_file.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(process_id, 0)


def test_timeout_kills_descendant_and_hides_argv_from_traceback(tmp_path):
    marker = tmp_path / "child-survived"
    child_code = (
        "import pathlib, time; time.sleep(1); "
        f"pathlib.Path({str(marker)!r}).write_text('alive')"
    )
    parent_code = (
        "import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-c', {child_code!r}]); "
        "time.sleep(20)"
    )
    secret_argv_value = "private-argv-test-value"
    with pytest.raises(CommandError) as raised:
        run_command((sys.executable, "-c", parent_code, secret_argv_value), input=None, timeout=0.2)
    time.sleep(1.1)
    formatted = "".join(traceback.format_exception(raised.value))
    assert not marker.exists()
    assert secret_argv_value not in formatted


ROOT = Path(__file__).resolve().parents[1]
ARGV_SENTINEL = "private-argv-sentinel"
TEXT_SENTINEL = "private-text-sentinel"
REPLY_SENTINEL = "private-reply-sentinel"
STDERR_SENTINEL = "private-stderr-sentinel"
SENTINELS = (ARGV_SENTINEL, TEXT_SENTINEL, REPLY_SENTINEL, STDERR_SENTINEL)
MESSAGES = {
    "timeout": "External command timed out.",
    "cancelled": "External command was cancelled.",
    "too_long": "External command output is too long.",
    "failed": "External command failed.",
    "start_failed": "External command could not start.",
    "encoding": "External command text must be UTF-8.",
}


def chain_text(exc):
    pending = [exc]
    seen = set()
    parts = []
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        parts.extend((
            str(current), repr(current), repr(current.args), repr(vars(current)),
            repr(getattr(current, "filename", None)), repr(getattr(current, "object", None)),
            "".join(traceback.format_exception(current, chain=True)),
        ))
        pending.extend((current.__cause__, current.__context__))
    return "\n".join(parts)


def assert_safe_chain(exc, message, *, context=None):
    assert str(exc) == message
    assert exc.args == (message,)
    assert all(sentinel not in chain_text(exc) for sentinel in SENTINELS)
    assert exc.__cause__ is None
    assert exc.__context__ is context


@pytest.fixture
def command_logs(tmp_path):
    configure_logging(tmp_path / "logs")
    try:
        yield tmp_path / "logs" / "groktalk.log"
    finally:
        reset_logging()


def assert_command_log(path, status):
    content = path.read_text()
    assert_no_canaries(path.parent, *SENTINELS)
    rows = [json.loads(line) for line in content.splitlines()]
    assert len(rows) == 1
    assert rows[0]["event"] == "command_end"
    assert rows[0]["status"] == status
    return rows[0]


def child_argv(code):
    return (sys.executable, "-c", code, ARGV_SENTINEL)


def wait_until_ready(path):
    deadline = time.monotonic() + 2
    while not path.exists() and time.monotonic() < deadline:
        time.sleep(0.005)
    return path.exists()


@pytest.mark.parametrize("status", MESSAGES)
def test_command_error_boundary(status, command_logs, tmp_path):
    ready = tmp_path / "ready"
    code = (
        "import pathlib, sys, time\n"
        f"print({STDERR_SENTINEL!r}, file=sys.stderr)\n"
        f"sys.stdout.buffer.write({REPLY_SENTINEL.encode()!r})\n"
    )
    if status in {"timeout", "cancelled"}:
        code += f"sys.stdout.flush()\npathlib.Path({str(ready)!r}).touch()\ntime.sleep(20)"
    elif status == "too_long":
        code += f"sys.stdout.buffer.write(b'a' * {65537 - len(REPLY_SENTINEL)})\nsys.stdout.flush()\ntime.sleep(20)"
    else:
        code += "raise SystemExit(3)"
    argv = child_argv(code)
    stdin = TEXT_SENTINEL
    if status == "start_failed":
        argv = (str(tmp_path / ARGV_SENTINEL),)
    elif status == "encoding":
        stdin += "\ud800"

    event = Event()
    timer = None
    if status == "cancelled":
        def cancel_after_output():
            if wait_until_ready(ready):
                # Let the reader take the flushed bytes before cancellation.
                time.sleep(0.05)
                event.set()

        timer = Thread(target=cancel_after_output)
        timer.start()
    try:
        with pytest.raises(CommandError) as caught:
            run_command(
                argv, input=stdin, timeout=0.3 if status == "timeout" else 3,
                cancel_event=event, max_bytes=65536,
            )
    finally:
        if timer is not None:
            timer.join()
    assert_safe_chain(caught.value, MESSAGES[status])
    assert caught.value.code == (status if status in {"timeout", "cancelled", "too_long"} else "failed")
    row = assert_command_log(command_logs, status)
    if status in {"timeout", "cancelled"}:
        assert ready.exists()
        assert row["stdout_bytes"] == len(REPLY_SENTINEL)
        assert row["returncode"] is None
    elif status == "too_long":
        assert row["stdout_bytes"] == 65537


@pytest.mark.parametrize("status", ["timeout", "cancelled"])
@pytest.mark.parametrize("fault", ["killpg_permission", "killpg_runtime", "kill", "close", "wait"])
def test_cleanup_failures_preserve_command_error(monkeypatch, command_logs, status, fault):
    argv = child_argv("import time; time.sleep(20)")
    processes = []
    original_popen = subprocess.Popen
    original_kill = os.kill
    original_close = os.close
    attempts = []
    event = Event()

    def fail(error):
        attempts.append(fault)
        raise error(ARGV_SENTINEL)

    def spawn(args, *pos, **kwargs):
        process = original_popen(args, *pos, **kwargs)
        if tuple(args) == argv:
            processes.append(process)
            if fault == "wait":
                def expire(timeout):
                    attempts.append(fault)
                    time.sleep(timeout)
                    raise subprocess.TimeoutExpired(argv, timeout)

                monkeypatch.setattr(process, "wait", expire)
        return process

    def close(fd):
        original_close(fd)
        if processes and fault == "close":
            fail(OSError)

    monkeypatch.setattr(subprocess, "Popen", spawn)
    if fault.startswith("killpg"):
        error = PermissionError if fault.endswith("permission") else RuntimeError
        monkeypatch.setattr(os, "killpg", lambda *_: fail(error))
    if fault == "kill":
        # Force the direct-child fallback and then fail its signal.
        def signal_group(*_):
            raise PermissionError

        monkeypatch.setattr(os, "killpg", signal_group)
        monkeypatch.setattr(os, "kill", lambda *_: fail(OSError))
    if fault == "close":
        monkeypatch.setattr(os, "close", close)

    timer = Timer(0.15, event.set) if status == "cancelled" else None
    if timer is not None:
        timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(CommandError) as caught:
            run_command(argv, input=TEXT_SENTINEL, timeout=0.25, cancel_event=event)
        assert time.monotonic() - started < 2.25
        assert_safe_chain(caught.value, MESSAGES[status])
        assert caught.value.code == status
        assert attempts
        assert_command_log(command_logs, status)
        if fault.startswith("killpg"):
            with pytest.raises(ProcessLookupError):
                original_kill(processes[0].pid, 0)
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()
        for process in processes:
            if process.poll() is None:
                original_kill(process.pid, signal.SIGKILL)
                original_popen.wait(process, timeout=1)


@pytest.mark.parametrize("fault", ["start", "read", "poll", "interrupt", "exit"])
def test_running_command_cleans_up_on_unexpected_failure(monkeypatch, command_logs, fault):
    argv = child_argv(f"import os, time; os.write(1, {REPLY_SENTINEL.encode()!r}); time.sleep(20)")
    processes = []
    original_popen = subprocess.Popen
    error = {
        "start": RuntimeError, "read": OSError, "poll": OSError,
        "interrupt": KeyboardInterrupt, "exit": SystemExit,
    }[fault]

    def fail(*_args):
        raise error(TEXT_SENTINEL if issubclass(error, Exception) else 7)

    with monkeypatch.context() as patch:
        def capture(args, *pos, **kwargs):
            process = original_popen(args, *pos, **kwargs)
            if tuple(args) == argv:
                processes.append(process)
                if fault in {"read", "interrupt", "exit"}:
                    original_read = os.read

                    def read_once(*args):
                        patch.setattr(os, "read", original_read)
                        fail(*args)

                    patch.setattr(os, "read", read_once)
            return process

        patch.setattr(subprocess, "Popen", capture)
        if fault == "start":
            patch.setattr(commands.Thread, "start", fail)
        if fault == "poll":
            patch.setattr(commands.select, "poll", fail)
        try:
            expected = CommandError if issubclass(error, Exception) else error
            with pytest.raises(expected) as caught:
                run_command(argv, input=TEXT_SENTINEL, timeout=0.5)
            if expected is CommandError:
                assert_safe_chain(caught.value, MESSAGES["failed"])
            assert_command_log(command_logs, "failed")
            with pytest.raises(ProcessLookupError):
                os.kill(processes[0].pid, 0)
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=1)


@pytest.mark.parametrize("error_number", [None, errno.EBADF, errno.ECONNRESET])
def test_stdin_write_failure_does_not_reach_excepthook(monkeypatch, capsys, error_number):
    import threading

    attempted = Event()
    joined = Event()
    unhandled = []
    argv = child_argv("import time; time.sleep(0.1)")
    original_write = os.write

    def fail(*_args):
        attempted.set()
        if error_number is None:
            raise RuntimeError(TEXT_SENTINEL)
        raise OSError(error_number, TEXT_SENTINEL)

    def write(fd, data):
        if data == TEXT_SENTINEL.encode():
            fail()
        return original_write(fd, data)

    class Writer(Thread):
        def join(self, timeout=None):
            super().join(timeout)
            if not self.is_alive():
                joined.set()

    monkeypatch.setattr(os, "write", write)
    monkeypatch.setattr(commands, "Thread", Writer)
    monkeypatch.setattr(threading, "excepthook", unhandled.append)
    with pytest.raises(CommandError, match=r"^External command failed\.$") as caught:
        run_command(argv, input=TEXT_SENTINEL, timeout=1)
    assert attempted.is_set()
    assert joined.is_set()
    assert not unhandled
    assert TEXT_SENTINEL not in capsys.readouterr().err
    assert_safe_chain(caught.value, MESSAGES["failed"])


def test_child_can_close_stdin_without_reading_and_return_output():
    argv = child_argv("import os, time; os.close(0); time.sleep(0.1); print('ok')")
    assert run_command(argv, input=b"x" * 1048576, timeout=2) == b"ok\n"


def test_stdin_writer_still_alive_after_join_fails_command(monkeypatch, command_logs):
    release = Event()
    started = Event()
    writers = []

    class Writer(Thread):
        def run(self):
            started.set()
            release.wait(3)
            super().run()

        def join(self, timeout=None):
            assert started.wait(1)
            assert self.is_alive()
            writers.append(self)

    monkeypatch.setattr(commands, "Thread", Writer)
    try:
        with pytest.raises(CommandError) as caught:
            run_command(child_argv("print('ok')"), input=b"x", timeout=1)
        assert writers
        assert caught.value.code == "failed"
        assert_command_log(command_logs, "failed")
    finally:
        release.set()
        for writer in writers:
            Thread.join(writer, timeout=2)


@pytest.mark.parametrize("stdin,exit_code,payload,expected,status", [
    ("x", 0, b"a\r\nb\rc\n", b"a\nb\nc\n", "ok"),
    (b"x", 0, b"a\r\nb\rc\n", b"a\r\nb\rc\n", "ok"),
    ("x", 3, b"a\r\nb\rc\n", b"a\nb\nc\n", "failed"),
    ("x", 0, REPLY_SENTINEL.encode() + b"\xff", None, "encoding"),
    ("x", 3, REPLY_SENTINEL.encode() + b"\xff", None, "encoding"),
])
def test_completed_command_output_and_no_signals(
    monkeypatch, command_logs, stdin, exit_code, payload, expected, status,
):
    signals = []
    monkeypatch.setattr(os, "killpg", lambda *args: signals.append(args))
    monkeypatch.setattr(os, "kill", lambda *args: signals.append(args))
    argv = child_argv(f"import sys; sys.stdout.buffer.write({payload!r}); raise SystemExit({exit_code})")
    if status == "ok":
        assert run_command(argv, input=stdin, timeout=1) == expected
    else:
        with pytest.raises(CommandError) as caught:
            run_command(argv, input=stdin, timeout=1)
        assert_safe_chain(caught.value, MESSAGES[status])
    assert not signals
    row = assert_command_log(command_logs, status)
    assert row["stdout_bytes"] == len(payload if expected is None else expected)


def test_split_crlf_normalizes_once(tmp_path, monkeypatch):
    ready = tmp_path / "read-first-chunk"
    original_read = os.read

    def read(fd, size):
        data = original_read(fd, size)
        if data == b"a\r":
            ready.touch()
        return data

    monkeypatch.setattr(os, "read", read)
    argv = child_argv(
        "import os, pathlib, time\n"
        "os.write(1, b'a\\r')\n"
        f"while not pathlib.Path({str(ready)!r}).exists(): time.sleep(0.005)\n"
        "os.write(1, b'\\nb\\rc\\n')\n"
    )
    assert run_command(argv, input="x", timeout=2) == b"a\nb\nc\n"
    assert ready.exists()


def test_caller_exception_context_has_no_internal_details(tmp_path):
    try:
        raise ValueError("caller is handling an error")
    except ValueError as caller_error:
        with pytest.raises(CommandError) as caught:
            run_command((str(tmp_path / ARGV_SENTINEL),), input=TEXT_SENTINEL, timeout=1)
        assert_safe_chain(caught.value, MESSAGES["start_failed"], context=caller_error)


@pytest.mark.parametrize("fail", [False, True])
def test_logging_failure_preserves_command_result(monkeypatch, fail):
    def broken_log(*args, **kwargs):
        raise RuntimeError(TEXT_SENTINEL)

    monkeypatch.setattr(commands, "log_event", broken_log)
    argv = child_argv(f"print('ok'); raise SystemExit({int(fail)})")
    if fail:
        with pytest.raises(CommandError) as caught:
            run_command(argv, input=None, timeout=1)
        assert_safe_chain(caught.value, MESSAGES["failed"])
    else:
        assert run_command(argv, input=None, timeout=1) == b"ok\n"


def test_command_boundary_does_not_forward_internal_exceptions():
    source = ROOT / "src" / "groktalk"
    module = ast.parse((source / "commands.py").read_text())
    errors = []
    for function in (node for node in ast.walk(module) if isinstance(node, ast.FunctionDef)):
        for node in ast.walk(function):
            if isinstance(node, ast.Attribute) and node.attr == "args":
                errors.append(node.lineno)
            if isinstance(node, ast.Raise) and node.exc is None:
                errors.append(node.lineno)
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", None))
                if name == "TimeoutExpired" or (name == "CommandError" and function.name != "_safe_error"):
                    errors.append(node.lineno)
    assert not errors


@pytest.mark.parametrize("status", ["timeout", "cancelled", "too_long"])
def test_interrupted_command_is_reaped(tmp_path, command_logs, status):
    ready = tmp_path / "ready"
    argv = child_argv(
        "import os, pathlib, time\n"
        "os.write(1, b'abcde')\n"
        f"pathlib.Path({str(ready)!r}).write_text(str(os.getpid()))\n"
        + ("os.write(1, b'x' * 65532)\n" if status == "too_long" else "")
        + "time.sleep(20)"
    )
    event = Event()

    def cancel_when_ready():
        if wait_until_ready(ready):
            event.set()

    timer = Timer(0.15, cancel_when_ready) if status == "cancelled" else None
    if timer is not None:
        timer.start()
    try:
        started = time.monotonic()
        with pytest.raises(CommandError) as caught:
            run_command(
                argv, input=None, timeout=0.3 if status == "timeout" else 3,
                cancel_event=event, max_bytes=65536,
            )
        assert caught.value.code == status
        assert time.monotonic() - started < (4 if status == "too_long" else 2)
        with pytest.raises(ProcessLookupError):
            os.kill(int(ready.read_text()), 0)
        assert assert_command_log(command_logs, status)["stdout_bytes"] == (
            65537 if status == "too_long" else 5
        )
    finally:
        if timer is not None:
            timer.cancel()
            timer.join()


@pytest.mark.parametrize("status,detached", [
    ("timeout", False), ("cancelled", False), ("timeout", True),
])
def test_grandchild_keeps_stdout_after_parent_exits(tmp_path, status, detached):
    pid_file = tmp_path / "grandchild"
    argv = child_argv(
        "import os, pathlib, time\n"
        "parent = os.getpid()\n"
        "if os.fork(): os._exit(0)\n"
        + ("os.setsid()\n" if detached else "")
        + "while os.getppid() == parent: time.sleep(0.005)\n"
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(20)"
    )
    event = Event()
    timer = None
    if status == "cancelled":
        def cancel_after_parent_exit():
            if wait_until_ready(pid_file):
                event.set()

        timer = Thread(target=cancel_after_parent_exit)
        timer.start()
    started = time.monotonic()
    try:
        with pytest.raises(CommandError) as caught:
            run_command(
                argv, input=None, timeout=0.4 if status == "timeout" else 3,
                cancel_event=event,
            )
        assert caught.value.code == status
        assert time.monotonic() - started < 2
        assert pid_file.exists()
        pid = int(pid_file.read_text())
        if detached:
            os.kill(pid, 0)
        else:
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.01)
            else:
                pytest.fail("Grandchild was not reaped")
    finally:
        if timer is not None:
            timer.join()
        if pid_file.exists():
            try:
                os.kill(int(pid_file.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass


@pytest.mark.parametrize("group_signal_fails", [False, True])
def test_terminate_signals_only_its_group_or_its_unreaped_child(monkeypatch, group_signal_fails):
    argv = child_argv("import time; time.sleep(20)")
    group_signals, pid_signals, scans, children = [], [], [], []
    original_popen = subprocess.Popen
    original_killpg, original_kill = os.killpg, os.kill

    def spawn(*args, **kwargs):
        child = original_popen(*args, **kwargs)
        children.append(child)
        return child

    def killpg(pgid, sig):
        group_signals.append((pgid, sig))
        if group_signal_fails:
            raise PermissionError
        original_killpg(pgid, sig)

    def kill(pid, sig):
        pid_signals.append((pid, sig))
        if pid == children[0].pid:
            original_kill(pid, sig)

    victim = original_popen(argv, start_new_session=True)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(subprocess, "Popen", spawn)
            patch.setattr(subprocess, "run", lambda *args, **kwargs: scans.append(args))
            patch.setattr(os, "killpg", killpg)
            patch.setattr(os, "kill", kill)
            with pytest.raises(CommandError, match=r"^External command timed out\.$"):
                run_command(argv, input=None, timeout=0.2)
        child, = children
        assert group_signals == [(child.pid, signal.SIGKILL)]
        assert pid_signals == ([(child.pid, signal.SIGKILL)] if group_signal_fails else [])
        assert not scans
        assert child.returncode == -signal.SIGKILL
        assert victim.poll() is None
    finally:
        victim.kill()
        victim.wait(timeout=2)
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=1)


@pytest.mark.parametrize("child_state,expected", [
    ("returncode", []),
    ("child_process_error", ["waitid"]),
    ("echild", ["waitid"]),
    ("running", ["waitid", "killpg", "wait"]),
    ("zombie", ["waitid", "killpg", "wait"]),
    ("reaped_after_killpg_failure", ["waitid", "killpg", "waitid"]),
    ("waitid_missing_running", ["poll", "killpg", "wait"]),
    ("waitid_missing_reaped", ["poll"]),
    ("waitid_enosys", ["waitid", "poll", "killpg", "wait"]),
    ("waitid_error", ["waitid"]),
])
def test_cleanup_signals_only_unreaped_children(monkeypatch, child_state, expected):
    calls = []
    for name, default in (("P_PID", 1), ("WEXITED", 4), ("WNOHANG", 1), ("WNOWAIT", 8)):
        monkeypatch.setattr(os, name, getattr(os, name, default), raising=False)

    class Child:
        pid = 42
        returncode = 0 if child_state == "returncode" else None

        def poll(self):
            calls.append("poll")
            if child_state == "waitid_missing_reaped":
                self.returncode = 0
            return self.returncode

        def wait(self, *, timeout):
            calls.append("wait")
            assert timeout >= 0
            self.returncode = -signal.SIGKILL
            return self.returncode

    def waitid(idtype, pid, options):
        assert (idtype, pid, options) == (os.P_PID, Child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        calls.append("waitid")
        if child_state == "child_process_error":
            raise ChildProcessError
        if child_state == "echild" or (
            child_state == "reaped_after_killpg_failure" and "killpg" in calls
        ):
            raise OSError(errno.ECHILD, "no child")
        if child_state == "waitid_enosys":
            raise OSError(errno.ENOSYS, "unavailable")
        if child_state == "waitid_error":
            raise OSError(errno.EIO, "unexpected error")
        return object() if child_state == "zombie" else None

    def killpg(pgid, sig):
        calls.append("killpg")
        assert (pgid, sig) == (Child.pid, signal.SIGKILL)
        if child_state == "reaped_after_killpg_failure":
            raise ProcessLookupError

    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Child())
    if child_state.startswith("waitid_missing"):
        monkeypatch.delattr(os, "waitid", raising=False)
    else:
        monkeypatch.setattr(os, "waitid", waitid, raising=False)
    monkeypatch.setattr(os, "killpg", killpg)
    monkeypatch.setattr(os, "kill", lambda *_: calls.append("kill"))

    with pytest.raises(CommandError) as caught:
        run_command(child_argv(""), input=None, timeout=0)
    assert caught.value.code == "timeout"
    assert calls == expected


@pytest.mark.parametrize("status", ["timeout", "cancelled"])
def test_interrupted_command_shares_one_second_between_join_and_wait(monkeypatch, status):
    waits = []
    joins = []
    event = Event()
    if status == "cancelled":
        event.set()

    class Child:
        pid = 42
        returncode = None

        def poll(self):
            return None

        def wait(self, *, timeout):
            waits.append(timeout)
            time.sleep(timeout)
            raise subprocess.TimeoutExpired([], timeout)

    class Writer(Thread):
        def join(self, timeout=None):
            joins.append(timeout)
            time.sleep(min(0.55, timeout))
            super().join(timeout=0)

    monkeypatch.setattr(commands, "Thread", Writer)
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **kwargs: Child())
    monkeypatch.setattr(os, "waitid", lambda *_: None, raising=False)
    monkeypatch.setattr(os, "killpg", lambda *_: time.sleep(0.05))
    started = time.monotonic()
    with pytest.raises(CommandError) as caught:
        run_command(child_argv(""), input=None, timeout=0 if status == "timeout" else 2, cancel_event=event)
    elapsed = time.monotonic() - started
    assert caught.value.code == status
    assert len(joins) == 1
    assert 0.9 <= joins[0] <= 1
    assert len(waits) == 1
    assert 0 < waits[0] <= 0.45
    assert 0.9 <= elapsed <= 1.2
