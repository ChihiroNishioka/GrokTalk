import json
import importlib
import os
import pathlib
import subprocess
import sys
import wave
from unittest.mock import patch

from groktalk import analyze, converse


def test_initial_conversation_behavior_is_preserved(tmp_path):
    wav_path = tmp_path / "sample.wav"
    with wave.open(str(wav_path), "wb") as target:
        target.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        target.writeframes(b"\x00\x00" * 160)
    assert "GrokTalk" in converse(wav_path, True)
    with patch.dict(os.environ, {
        "GROKTALK_STT_COMMAND": json.dumps([sys.executable, "-c", "print('hello')"]),
        "GROKTALK_BOT_COMMAND": json.dumps([sys.executable, "-c", "import sys; print(sys.stdin.read().strip()+' world')"]),
    }):
        assert converse(wav_path) == "hello world"

    with patch.dict(os.environ, {
        "GROKTALK_STT_COMMAND": json.dumps([sys.executable, "-c", "import sys; print(sys.stdin.read().strip().endswith('sample.wav'))"]),
        "GROKTALK_BOT_COMMAND": json.dumps([sys.executable, "-c", "import sys; print(sys.stdin.read().strip())"]),
    }):
        assert converse(wav_path) == "True"


def test_initial_analyze_result_shape_and_count():
    with patch.object(importlib.import_module("groktalk.analyze").subprocess, "run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = "192.0.2.1,5008,198.51.100.2,5008,278\n" * 2
        assert analyze("sample.pcap")[0]["count"] == 2


def test_initial_script_entry_point_accepts_conversation(tmp_path):
    wav_path = tmp_path / "sample.wav"
    with wave.open(str(wav_path), "wb") as target:
        target.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        target.writeframes(b"\x00\x00" * 160)
    result = subprocess.run(
        [sys.executable, str(pathlib.Path(__file__).parents[1] / "groktalk.py"), "conversation", str(wav_path), "--mock"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "GrokTalk" in result.stdout
