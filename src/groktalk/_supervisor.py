"""Run one command in the isolated session started by GrokTalk."""

import json
import os
import select
import signal
import struct
import subprocess
import sys
import time


def _read_exact(fd: int, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = os.read(fd, min(65536, size - len(data)))
        if not chunk:
            raise EOFError
        data.extend(chunk)
    return bytes(data)


def _supervise(control: int, status: int) -> None:
    size, = struct.unpack(">I", _read_exact(control, 4))
    spec = json.loads(_read_exact(control, size))
    try:
        child = subprocess.Popen(
            spec["argv"], stdin=0, stdout=1, stderr=subprocess.DEVNULL, close_fds=True,
        )
    except (OSError, ValueError):
        os.write(status, b"E")
        return

    # Only the command and its descendants should hold the I/O pipes open.
    with open(os.devnull, "r+b", buffering=0) as null:
        os.dup2(null.fileno(), 0)
        os.dup2(null.fileno(), 1)
    os.write(status, b"S")

    poller = select.poll()
    poller.register(control, select.POLLIN | select.POLLHUP | select.POLLERR)
    returncode = None
    while True:
        remaining = spec["deadline"] - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        if poller.poll(int(min(0.05, remaining) * 1000)):
            if os.read(control, 1) == b"F" and returncode is not None:
                return
            raise EOFError

        if returncode is None:
            returncode = child.poll()  # waitpid(WNOHANG) for the direct child.
            if returncode is not None:
                os.write(status, b"X" + struct.pack(">i", returncode))


if __name__ == "__main__":
    try:
        signal.signal(signal.SIGCHLD, signal.SIG_DFL)
        _supervise(int(sys.argv[1]), int(sys.argv[2]))
    except BaseException:
        os.kill(0, signal.SIGKILL)
