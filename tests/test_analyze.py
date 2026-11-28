import importlib
from unittest.mock import patch

from groktalk.analyze import analyze


def test_analyze_counts_matching_udp_fields():
    output = "192.0.2.10,5008,198.51.100.20,5008,278\n" * 2
    with patch.object(importlib.import_module("groktalk.analyze").subprocess, "run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = output
        rows = analyze("sample.pcap")
    assert rows == [{
        "src": "192.0.2.10",
        "sport": "5008",
        "dst": "198.51.100.20",
        "dport": "5008",
        "udp_length": "278",
        "count": 2,
    }]
