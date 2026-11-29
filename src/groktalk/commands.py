import os
import signal
import subprocess
from threading import Event
import time

from groktalk.errors import CommandError


def run_command(
    argv: list[str] | tuple[str, ...],
    *,
    input: str | bytes | None,
    timeout: float,
    cancel_event: Event | None = None,
) -> bytes:
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if cancel_event is None else subprocess.DEVNULL,
            text=isinstance(input, str),
            shell=False,
            start_new_session=True,
        )
    except (OSError, ValueError):
        raise CommandError("External command could not start.") from None

    try:
        if cancel_event is None:
            output, _ = process.communicate(input=input, timeout=timeout)
        else:
            output = _communicate_until_done(process, input, timeout, cancel_event)
    except subprocess.TimeoutExpired:
        _kill_and_reap(process)
        raise CommandError("External command timed out.", code="timeout") from None
    except CommandError:
        _kill_and_reap(process)
        raise
    except OSError:
        _kill_and_reap(process)
        raise CommandError("External command could not start.") from None
    if process.returncode != 0:
        raise CommandError("External command failed.")
    if isinstance(output, str):
        return output.encode("utf-8")
    return output


def _communicate_until_done(
    process: subprocess.Popen,
    input: str | bytes | None,
    timeout: float,
    cancel_event: Event,
) -> str | bytes:
    deadline = time.monotonic() + timeout
    while True:
        if cancel_event.is_set():
            raise CommandError("External command was cancelled.", code="cancelled")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(process.args, timeout)
        try:
            output, _ = process.communicate(input=input, timeout=min(0.05, remaining))
        except subprocess.TimeoutExpired:
            input = None
        else:
            if cancel_event.is_set():
                raise CommandError("External command was cancelled.", code="cancelled")
            return output


def _kill_and_reap(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None:
            stream.close()
    process.wait()
