import os
import sys
import time
import traceback

import pytest

from groktalk.commands import run_command
from groktalk.errors import CommandError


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
