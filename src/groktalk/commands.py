from __future__ import annotations

import errno
import json
import os
import select
import struct
import subprocess
import sys
import time
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal

from groktalk.errors import CommandError
from groktalk.logs import log_event


_SUPERVISOR = Path(__file__).resolve().with_name("_supervisor.py")
_CLEANUP_SECONDS = 1
_WriteResult = Literal["done", "epipe", "failed", "aborted"]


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
        self.result: _WriteResult = "aborted"

    def close(self) -> None:
        with self.lock:
            fd, self.fd = self.fd, None
            self.closed.set()
            if fd is not None:
                _close_fd(fd)


@dataclass
class _RunState:
    process: subprocess.Popen[bytes] | None = None
    control: int | None = None
    status: int | None = None
    stdin: _InputPipe | None = None
    stdout: int | None = None
    writer: Thread | None = None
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
        completed = False
        try:
            _execute(state, argv, stdin, timeout, cancel_event, max_bytes)
            completed = True
        finally:
            finished = _cleanup(state, completed, cancel_event)
        if not finished:
            if cancel_event is not None and cancel_event.is_set():
                raise _Failure("cancelled")
            raise _Failure("failed")
        output = _finish_output(state, text_mode)
        code = None if state.returncode == 0 else "failed"
    except Exception as exc:
        code = _classify(exc, state)
    finally:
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
        pipe.result = "done"
    except BrokenPipeError:
        pipe.result = "epipe"
    except OSError as exc:
        pipe.result = "epipe" if exc.errno == errno.EPIPE else "failed"
    except BaseException:
        pipe.result = "failed"
    finally:
        with suppress(Exception):
            pipe.close()


def _poll_interval(deadline: float, cancel_event: Event | None) -> int:
    if cancel_event is not None and cancel_event.is_set():
        raise _Failure("cancelled")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise _Failure("timeout")
    return int(min(0.05, remaining) * 1000)


def _send_spec(
    fd: int,
    argv: list[str] | tuple[str, ...],
    deadline: float,
    cancel_event: Event | None,
) -> None:
    spec = json.dumps({"argv": list(argv), "deadline": deadline + 2 * _CLEANUP_SECONDS}).encode("ascii")
    pending = memoryview(struct.pack(">I", len(spec)) + spec)
    os.set_blocking(fd, False)
    poller = select.poll()
    poller.register(fd, select.POLLOUT)
    while pending:
        if poller.poll(_poll_interval(deadline, cancel_event)):
            try:
                pending = pending[os.write(fd, pending):]
            except BlockingIOError:
                continue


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
        control_read, control_write = os.pipe()
        state.control = control_write
        child_ends.callback(_close_fd, control_read)
        status_read, status_write = os.pipe()
        state.status = status_read
        child_ends.callback(_close_fd, status_write)
        state.process = subprocess.Popen(
            [sys.executable, "-I", str(_SUPERVISOR), str(control_read), str(status_write)],
            stdin=stdin_read, stdout=stdout_write, stderr=subprocess.DEVNULL,
            shell=False, start_new_session=True, pass_fds=(control_read, status_write),
        )

    deadline = time.monotonic() + timeout
    writer = Thread(target=_write_stdin, args=(pipe, stdin), daemon=True)
    writer.start()
    state.writer = writer
    _send_spec(control_write, argv, deadline, cancel_event)

    poller = select.poll()
    for fd in (status_read, stdout_read):
        poller.register(fd, select.POLLIN | select.POLLHUP | select.POLLERR)
    stdout_open = True
    command_started = False
    returncode = None
    while stdout_open or returncode is None:
        for fd, _events in poller.poll(_poll_interval(deadline, cancel_event)):
            if fd == status_read:
                if not command_started:
                    record = os.read(fd, 1)
                    if record != b"S":
                        raise _Failure("start_failed" if record == b"E" else "failed")
                    command_started = True
                else:
                    record = os.read(fd, 5)
                    if len(record) != 5 or record[:1] != b"X":
                        raise _Failure("failed")
                    returncode, = struct.unpack(">i", record[1:])
                    poller.unregister(fd)
                continue

            data = os.read(fd, 4096)
            if data:
                state.raw_total += len(data)
                if max_bytes is not None and state.raw_total > max_bytes:
                    raise _Failure("too_long")
                state.chunks.append(data)
            else:
                stdout_open = False
                poller.unregister(fd)
    state.returncode = returncode


def _cancelled(cancel_event: Event | None) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def _cleanup(state: _RunState, completed: bool, cancel_event: Event | None) -> bool:
    deadline = time.monotonic() + _CLEANUP_SECONDS
    writer = state.writer
    finished = False
    try:
        if completed and writer is not None and state.stdin is not None:
            while writer.is_alive() and time.monotonic() < deadline:
                if _cancelled(cancel_event):
                    break
                writer.join(timeout=min(0.05, max(0, deadline - time.monotonic())))
            writer.join(timeout=0)
            finished = (
                not writer.is_alive()
                and state.stdin.result in {"done", "epipe"}
                and not _cancelled(cancel_event)
            )
        if finished and state.control is not None:
            os.write(state.control, b"F")
        return finished
    finally:
        if state.control is not None:
            _close_fd(state.control)
        if state.stdin is not None:
            with suppress(Exception):
                state.stdin.close()
        for fd in (state.stdout, state.status):
            if fd is not None:
                _close_fd(fd)
        try:
            if not completed and writer is not None:
                with suppress(Exception):
                    writer.join(timeout=max(0, deadline - time.monotonic()))
        finally:
            if state.process is not None:
                with suppress(Exception):
                    state.process.wait(timeout=max(0, deadline - time.monotonic()))
