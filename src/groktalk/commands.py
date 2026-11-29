import os
import signal
import subprocess
import time
from contextlib import suppress

from groktalk.errors import CommandError
from groktalk.logs import log_event


def run_command(
    argv: list[str] | tuple[str, ...], *, input: str | bytes | None, timeout: float,
    kind: str = "command",
) -> bytes:
    started = time.monotonic()
    status = "failed"
    returncode = None
    output_bytes = b""
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=isinstance(input, str),
            shell=False,
            start_new_session=True,
        )
        output, _ = process.communicate(input=input, timeout=timeout)
        returncode = process.returncode
        output_bytes = output.encode("utf-8") if isinstance(output, str) else output
        if returncode != 0:
            raise CommandError("External command failed.")
        status = "ok"
        return output_bytes
    except subprocess.TimeoutExpired as exc:
        status = "timeout"
        output_bytes = exc.output or b""
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        with suppress(UnicodeError):
            process.communicate()
        raise CommandError("External command timed out.") from None
    except OSError:
        status = "start_failed"
        raise CommandError("External command could not start.") from None
    except UnicodeError:
        raise CommandError("External command text must be UTF-8.") from None
    finally:
        stdin = input.encode("utf-8", errors="replace") if isinstance(input, str) else input
        log_event(
            "command_end", kind=kind, status=status, returncode=returncode,
            elapsed_ms=(time.monotonic() - started) * 1000,
            stdin_bytes=len(stdin or b""), stdout_bytes=len(output_bytes),
        )
