import os
import select
import signal
import subprocess
import time
from contextlib import suppress
from threading import Event, Thread

from groktalk.errors import CommandError
from groktalk.logs import log_event


def run_command(
    argv: list[str] | tuple[str, ...],
    *,
    input: str | bytes | None,
    timeout: float,
    kind: str = "command",
    cancel_event: Event | None = None,
    max_bytes: int | None = None,
) -> bytes:
    started = time.monotonic()
    status = "failed"
    returncode = None
    output_bytes = b""
    process = None
    try:
        if isinstance(input, str):
            stdin = input.encode("utf-8")
        else:
            stdin = input
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=False,
            shell=False,
            start_new_session=True,
        )
        output_bytes = _communicate(
            process, stdin, timeout, cancel_event=cancel_event, max_bytes=max_bytes,
        )
        returncode = process.returncode
        if returncode != 0:
            raise CommandError("External command failed.")
        status = "ok"
        return output_bytes
    except UnicodeEncodeError:
        status = "failed"
        raise CommandError("External command text must be UTF-8.") from None
    except subprocess.TimeoutExpired:
        status = "timeout"
        if process is not None:
            _kill_tree(process)
        raise CommandError("External command timed out.", code="timeout") from None
    except CommandError as exc:
        status = exc.code
        if process is not None and exc.code in {"timeout", "cancelled", "too_long"}:
            _kill_tree(process)
        raise
    except (OSError, ValueError):
        status = "start_failed"
        if process is not None:
            _kill_tree(process)
        raise CommandError("External command could not start.") from None
    finally:
        stdin_bytes = input.encode("utf-8", errors="replace") if isinstance(input, str) else input
        log_event(
            "command_end",
            kind=kind,
            status=status,
            returncode=returncode,
            elapsed_ms=(time.monotonic() - started) * 1000,
            stdin_bytes=len(stdin_bytes or b""),
            stdout_bytes=len(output_bytes),
        )



def _write_stdin(stream, data: bytes) -> None:
    with suppress(OSError):
        if data:
            stream.write(data)
        stream.close()


def _communicate(
    process: subprocess.Popen,
    stdin: bytes | None,
    timeout: float,
    *,
    cancel_event: Event | None,
    max_bytes: int | None,
) -> bytes:
    if stdin is None:
        stdin = b""
    if process.stdin is not None:
        writer = Thread(target=_write_stdin, args=(process.stdin, stdin), daemon=True)
        writer.start()
        process.stdin = None

    deadline = time.monotonic() + timeout
    chunks: list[bytes] = []
    total = 0
    stdout = process.stdout
    if stdout is None:
        raise CommandError("External command could not start.")

    stdout_open = True
    while True:
        if cancel_event is not None and cancel_event.is_set():
            raise CommandError("External command was cancelled.", code="cancelled")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(process.args, timeout)
        poller = select.poll()
        if stdout_open:
            poller.register(stdout, select.POLLIN | select.POLLHUP | select.POLLERR)
        events = poller.poll(int(min(0.05, remaining) * 1000))
        if stdout_open and events:
            data = os.read(stdout.fileno(), 4096)
            if not data:
                stdout_open = False
            else:
                total += len(data)
                if max_bytes is not None and total > max_bytes:
                    raise CommandError("External command output is too long.", code="too_long")
                chunks.append(data)
        if process.poll() is not None and not stdout_open:
            break

    process.returncode = process.poll()
    return b"".join(chunks)


def _ps_command() -> str | None:
    for path in ("/bin/ps", "/usr/bin/ps"):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _descendants(root_pid: int) -> list[int]:
    ps = _ps_command()
    if ps is None:
        return [root_pid]
    try:
        completed = subprocess.run(
            [ps, "-axo", "pid=,ppid="],
            capture_output=True,
            text=True,
            check=False,
            timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return [root_pid]
    children: dict[int, list[int]] = {}
    for line in completed.stdout.splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        children.setdefault(ppid, []).append(pid)
    found = [root_pid]
    stack = [root_pid]
    seen = {root_pid}
    while stack:
        current = stack.pop()
        for child in children.get(current, []):
            if child not in seen:
                seen.add(child)
                found.append(child)
                stack.append(child)
    return found


def _kill_tree(process: subprocess.Popen) -> None:
    pids = _descendants(process.pid)
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    for pid in pids:
        with suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)
    # A late fork can appear after the first pass.
    for pid in _descendants(process.pid):
        with suppress(ProcessLookupError, PermissionError):
            os.kill(pid, signal.SIGKILL)
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None:
            with suppress(OSError):
                stream.close()
    with suppress(OSError, subprocess.TimeoutExpired):
        process.wait(timeout=1)
