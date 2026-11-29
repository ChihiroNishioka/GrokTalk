from __future__ import annotations

import os
from pathlib import Path
import select
import signal
import subprocess
import time
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
from threading import Event, Lock, Thread
from typing import Literal

from groktalk.errors import CommandError
from groktalk.logs import log_event


_PublicCode = Literal["timeout", "cancelled", "too_long", "failed"]
_ErrorCode = Literal["timeout", "cancelled", "too_long", "failed", "start_failed", "encoding"]
_ERROR_DETAILS: dict[_ErrorCode, tuple[_PublicCode, str]] = {
    "timeout": ("timeout", "External command timed out."),
    "cancelled": ("cancelled", "External command was cancelled."),
    "too_long": ("too_long", "External command output is too long."),
    "failed": ("failed", "External command failed."),
    "start_failed": ("failed", "External command could not start."),
    "encoding": ("failed", "External command text must be UTF-8."),
}


class _Failure(Exception):
    def __init__(self, code: _ErrorCode) -> None:
        super().__init__(code)
        self.code = code


class _InputPipe:
    def __init__(self, fd: int) -> None:
        self.fd: int | None = fd
        self.lock = Lock()
        self.closed = Event()
        self.failed = False

    def close(self) -> None:
        with self.lock:
            fd, self.fd = self.fd, None
            self.closed.set()
            if fd is not None:
                _close_fd(fd)


@dataclass
class _RunState:
    process: subprocess.Popen[bytes] | None = None
    pid: int | None = None
    stdin: _InputPipe | None = None
    stdout: int | None = None
    stdin_bytes: int = 0
    raw_total: int = 0
    chunks: list[bytes] = field(default_factory=list)
    returncode: int | None = None


def normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def run_command(
    argv: list[str] | tuple[str, ...],
    *,
    input: str | bytes | None,
    timeout: float,
    kind: str = "command",
    cancel_event: Event | None = None,
    max_bytes: int | None = None,
) -> bytes:
    state = _RunState()
    started = time.monotonic()
    code: _ErrorCode | None = "failed"
    output = b""
    try:
        text_mode = isinstance(input, str)
        if text_mode:
            state.stdin_bytes = len(input.encode("utf-8", errors="replace"))
            stdin = input.encode("utf-8")
        else:
            stdin = input or b""
            state.stdin_bytes = len(stdin)
        _execute(state, argv, stdin, timeout, cancel_event, max_bytes)
        if state.stdin is not None and state.stdin.failed:
            raise _Failure("failed")
        output = _finish_output(state, text_mode)
        code = None if state.returncode == 0 else "failed"
    except Exception as exc:
        code = _classify(exc, state)
    finally:
        if state.process is not None and state.returncode is None:
            _terminate(state)
        else:
            _close_pipes(state)
        with suppress(Exception):
            stdout_bytes = state.raw_total
            if state.returncode is not None and code != "encoding":
                stdout_bytes = len(output)
            log_event(
                "command_end",
                kind=kind,
                status=code or "ok",
                returncode=state.returncode,
                elapsed_ms=(time.monotonic() - started) * 1000,
                stdin_bytes=state.stdin_bytes,
                stdout_bytes=stdout_bytes,
            )

    if code is not None:
        raise _safe_error(code) from None
    return output


def _classify(exc: Exception, state: _RunState) -> _ErrorCode:
    if isinstance(exc, _Failure):
        return exc.code
    if isinstance(exc, (UnicodeEncodeError, UnicodeDecodeError)):
        return "encoding"
    if state.process is None and isinstance(exc, (OSError, ValueError)):
        return "start_failed"
    return "failed"


def _safe_error(code: _ErrorCode) -> CommandError:
    public_code, message = _ERROR_DETAILS[code]
    return CommandError(message, code=public_code)


def _finish_output(state: _RunState, text_mode: bool) -> bytes:
    output = b"".join(state.chunks)
    if text_mode:
        return normalize_newlines(output.decode("utf-8")).encode("utf-8")
    return output


def _close_fd(fd: int) -> None:
    with suppress(Exception):
        os.close(fd)


def _close_pipes(state: _RunState) -> None:
    if state.stdin is not None:
        with suppress(Exception):
            state.stdin.close()
    if state.stdout is not None:
        _close_fd(state.stdout)


def _write_stdin(pipe: _InputPipe, data: bytes) -> None:
    try:
        pending = memoryview(data)
        while pending:
            try:
                with pipe.lock:
                    if pipe.fd is None:
                        return
                    pending = pending[os.write(pipe.fd, pending):]
            except BlockingIOError:
                pipe.closed.wait(0.01)
    except Exception:
        if not pipe.closed.is_set():
            pipe.failed = True
    finally:
        with suppress(Exception):
            pipe.close()


def _execute(
    state: _RunState,
    argv: list[str] | tuple[str, ...],
    stdin: bytes,
    timeout: float,
    cancel_event: Event | None,
    max_bytes: int | None,
) -> None:
    with ExitStack() as child_ends:
        stdin_read, stdin_write = os.pipe()
        child_ends.callback(_close_fd, stdin_read)
        pipe = _InputPipe(stdin_write)
        state.stdin = pipe
        os.set_blocking(stdin_write, False)
        stdout_read, stdout_write = os.pipe()
        state.stdout = stdout_read
        child_ends.callback(_close_fd, stdout_write)
        process = subprocess.Popen(
            list(argv), stdin=stdin_read, stdout=stdout_write,
            stderr=subprocess.DEVNULL, shell=False, start_new_session=True,
        )
        state.process = process
        state.pid = process.pid  # start_new_session makes this the pgid as well.

    deadline = time.monotonic() + timeout
    Thread(target=_write_stdin, args=(pipe, stdin), daemon=True).start()
    poller = select.poll()
    poller.register(stdout_read, select.POLLIN | select.POLLHUP | select.POLLERR)
    stdout_open = True
    while True:
        # Keep the pid reserved while a descendant may still hold stdout open.
        if not stdout_open:
            state.returncode = process.poll()
            if state.returncode is not None:
                return
        if cancel_event is not None and cancel_event.is_set():
            raise _Failure("cancelled")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _Failure("timeout")
        if poller.poll(int(min(0.05, remaining) * 1000)):
            data = os.read(stdout_read, 4096)
            if data:
                state.raw_total += len(data)
                if max_bytes is not None and state.raw_total > max_bytes:
                    raise _Failure("too_long")
                state.chunks.append(data)
            else:
                stdout_open = False
                poller.unregister(stdout_read)


def _ps_command() -> str | None:
    for path in ("/bin/ps", "/usr/bin/ps"):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _start_token(pid: int) -> str | None:
    try:
        body = Path(f"/proc/{pid}/stat").read_text()
        return body.rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError, ValueError):
        pass
    ps = _ps_command()
    if ps is None:
        return None
    try:
        completed = subprocess.run(
            [ps, "-axo", "pid=,lstart="], capture_output=True, text=True,
            check=False, timeout=0.2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    for line in completed.stdout.splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2 and parts[0].isdigit() and int(parts[0]) == pid:
            return parts[1]
    return None


def _descendants(root_pid: int, deadline: float) -> list[tuple[int, int, str]]:
    ps = _ps_command()
    if ps is None:
        return []
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return []
    completed = subprocess.run(
        [ps, "-axo", "pid=,ppid=,pgid="], capture_output=True, check=True,
        timeout=remaining,
    )
    children: dict[int, list[tuple[int, int]]] = {}
    for line in completed.stdout.splitlines():
        if time.monotonic() >= deadline:
            return []
        with suppress(ValueError):
            pid, parent, group = map(int, line.split())
            children.setdefault(parent, []).append((pid, group))
    found: list[tuple[int, int, str]] = []
    stack = [root_pid]
    seen = {root_pid}
    while stack and time.monotonic() < deadline:
        for pid, group in children.get(stack.pop(), ()):
            if pid not in seen:
                seen.add(pid)
                token = _start_token(pid)
                if token is None:
                    continue
                found.append((pid, group, token))
                stack.append(pid)
    return found


def _terminate(state: _RunState) -> None:
    deadline = time.monotonic() + 1
    process, pid = state.process, state.pid
    if process is not None and pid is not None:
        # Read parentage while the direct child can still identify detached descendants.
        descendants: list[tuple[int, int, str]] = []
        with suppress(Exception):
            descendants = _descendants(pid, min(deadline, time.monotonic() + 0.25))
        group_killed = False
        try:
            os.killpg(pid, signal.SIGKILL)
            group_killed = True
        except Exception:
            if process.returncode is None:
                with suppress(Exception):
                    os.kill(pid, signal.SIGKILL)
        for descendant, group, token in descendants:
            if time.monotonic() >= deadline:
                break
            if group_killed and group == pid:
                continue
            with suppress(Exception):
                if os.getpgid(descendant) == group and _start_token(descendant) == token:
                    os.kill(descendant, signal.SIGKILL)
    _close_pipes(state)
    if process is not None:
        with suppress(Exception):
            remaining = deadline - time.monotonic()
            if remaining > 0:
                process.wait(timeout=remaining)
