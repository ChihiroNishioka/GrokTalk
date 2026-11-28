import os
import signal
import subprocess

from groktalk.errors import CommandError


def run_command(argv: list[str] | tuple[str, ...], *, input: str | bytes | None, timeout: float) -> bytes:
    try:
        process = subprocess.Popen(
            list(argv),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=isinstance(input, str),
            shell=False,
            start_new_session=True,
        )
        output, _ = process.communicate(input=input, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.communicate()
        raise CommandError("External command timed out.") from None
    except OSError:
        raise CommandError("External command could not start.") from None
    if process.returncode != 0:
        raise CommandError("External command failed.")
    if isinstance(output, str):
        return output.encode("utf-8")
    return output
