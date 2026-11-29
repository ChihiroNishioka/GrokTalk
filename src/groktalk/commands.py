from __future__ import annotations

import errno
import os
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
    pgid: int | None = None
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
        try:
            _execute(state, argv, stdin, timeout, cancel_event, max_bytes)
        finally:
            writer_finished = _cleanup(state)
        if not writer_finished or (state.stdin is not None and state.stdin.failed):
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
    except BrokenPipeError:
        pass
    except OSError as exc:
        if exc.errno != errno.EPIPE:
            pipe.failed = True
    except Exception:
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
        state.pgid = process.pid  # start_new_session makes the child the group leader.

    deadline = time.monotonic() + timeout
    writer = Thread(target=_write_stdin, args=(pipe, stdin), daemon=True)
    writer.start()
    state.writer = writer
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


def _cleanup(state: _RunState) -> bool:
    # Closing our end wakes the writer even if a descendant still has stdin open.
    _close_pipes(state)
    writer = state.writer
    deadline = time.monotonic() + 1
    try:
        if writer is None:
            return True
        writer.join(timeout=max(0, deadline - time.monotonic()))
        return not writer.is_alive()
    finally:
        if state.process is not None and state.pgid is not None:
            _terminate(state.process, state.pgid, deadline)


def _child_is_unreaped(process: subprocess.Popen[bytes]) -> bool:
    if process.returncode is not None:
        return False
    try:
        os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        return True
    except ChildProcessError:
        return False
    except OSError as exc:
        if exc.errno != errno.ENOSYS:
            return False
    except (AttributeError, NotImplementedError):
        pass
    return process.poll() is None


def _terminate(process: subprocess.Popen[bytes], pgid: int, deadline: float) -> None:
    with suppress(Exception):
        # Leave an exited child unreaped until after signaling its group.
        if not _child_is_unreaped(process):
            return
        try:
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            with suppress(Exception):
                if _child_is_unreaped(process):
                    os.kill(process.pid, signal.SIGKILL)
                else:
                    return
        process.wait(timeout=max(0, deadline - time.monotonic()))
