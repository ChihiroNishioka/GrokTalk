import collections
import subprocess
from pathlib import Path

from groktalk.errors import CommandError


def analyze(path: str | Path) -> list[dict[str, str | int]]:
    command = [
        "tshark", "-r", str(path), "-Y", "udp", "-T", "fields", "-E", "separator=,",
        "-e", "ip.src", "-e", "udp.srcport", "-e", "ip.dst", "-e", "udp.dstport", "-e", "udp.length",
    ]
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=120, shell=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CommandError("Packet analyzer could not complete.") from exc
    if result.returncode != 0:
        raise CommandError("Packet analyzer failed.")
    counts: collections.Counter[tuple[str, str, str, str, str]] = collections.Counter()
    for line in result.stdout.splitlines():
        fields = line.split(",")
        if len(fields) == 5 and fields[0] and fields[2]:
            counts[tuple(fields)] += 1
    return [
        {"src": src, "sport": sport, "dst": dst, "dport": dport, "udp_length": length, "count": count}
        for (src, sport, dst, dport, length), count in counts.most_common()
    ]
