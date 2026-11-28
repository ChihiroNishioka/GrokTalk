import json
import os
import sys
import wave

from groktalk.audio import write_wav
from groktalk.cli import main
from groktalk.types import AudioClip
from groktalk.tts import CommandTts


def test_mock_output_is_readable_16khz_mono_wav_and_skips_say(tmp_path, monkeypatch):
    source = tmp_path / "input.wav"
    output = tmp_path / "reply.wav"
    write_wav(source, AudioClip(b"\x00\x00" * 160))
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _fake_say(fake_bin / "say")
    args_log = tmp_path / "args.json"
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    monkeypatch.setenv("SAY_ARGS_LOG", str(args_log))
    monkeypatch.setenv("SAY_STDIN_LOG", str(tmp_path / "stdin.txt"))
    assert main(["conversation", str(source), "--mock", "--output", str(output)]) == 0
    assert not args_log.exists()
    with wave.open(str(output), "rb") as wav:
        assert wav.getframerate() == 16000
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getnframes() > 0


def test_bare_mock_shortcut_is_rejected(capsys):
    try:
        main(["--mock"])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("bare --mock must be rejected")
    assert capsys.readouterr().out == ""


def test_mock_requires_a_wav_path(capsys):
    try:
        main(["conversation", "--mock"])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("mock conversation without a WAV must be rejected")
    assert capsys.readouterr().out == ""


def _fake_say(path):
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys, wave\n"
        "with open(os.environ['SAY_ARGS_LOG'], 'a', encoding='utf-8') as log:\n"
        "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "text = sys.stdin.read()\n"
        "pathlib.Path(os.environ['SAY_STDIN_LOG']).write_text(text)\n"
        "output = pathlib.Path(sys.argv[sys.argv.index('-o') + 1])\n"
        "with wave.open(str(output), 'wb') as target:\n"
        "    target.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))\n"
        "    target.writeframes(b'\\x00\\x00' * 16)\n",
        encoding="utf-8",
    )
    path.chmod(0o755)


def test_command_tts_uses_stdin_and_accepts_output_extension(tmp_path, monkeypatch):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    say = fake_bin / "say"
    args_log = tmp_path / "args.json"
    stdin_log = tmp_path / "stdin.txt"
    _fake_say(say)
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    monkeypatch.setenv("SAY_ARGS_LOG", str(args_log))
    monkeypatch.setenv("SAY_STDIN_LOG", str(stdin_log))
    output = tmp_path / "reply.aiff"
    answer = "private answer input"
    CommandTts(timeout=5).speak(answer, output)
    args = json.loads(args_log.read_text(encoding="utf-8").splitlines()[-1])
    assert args == ["-v", "Kyoko", "-o", str(output), "-f", "-"]
    assert answer not in args
    assert stdin_log.read_text(encoding="utf-8") == answer
    assert output.is_file()


def test_nonmock_output_calls_say_once_without_answer_in_argv(tmp_path, monkeypatch, capsys):
    source = tmp_path / "input.wav"
    output = tmp_path / "reply.aiff"
    write_wav(source, AudioClip(b"\x00\x00" * 160))
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    say = fake_bin / "say"
    args_log = tmp_path / "args.json"
    stdin_log = tmp_path / "stdin.txt"
    _fake_say(say)
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    monkeypatch.setenv("SAY_ARGS_LOG", str(args_log))
    monkeypatch.setenv("SAY_STDIN_LOG", str(stdin_log))
    monkeypatch.setenv("GROKTALK_STT_COMMAND", json.dumps([sys.executable, "-c", "print('recognized')"]))
    monkeypatch.setenv("GROKTALK_BOT_COMMAND", json.dumps([sys.executable, "-c", "import sys; print(sys.stdin.read().strip() + ' reply')"]))
    assert main(["conversation", str(source), "--output", str(output)]) == 0
    answer = "recognized reply"
    calls = [json.loads(line) for line in args_log.read_text(encoding="utf-8").splitlines()]
    assert len(calls) == 1
    args = calls[0]
    assert args.count("-o") == 1
    assert args[args.index("-o") + 1] == str(output)
    assert answer not in args
    assert stdin_log.read_text(encoding="utf-8") == answer
    assert output.is_file()
    assert answer in capsys.readouterr().out


def test_command_tts_synthesis_sends_answer_on_stdin(tmp_path, monkeypatch):
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    say = fake_bin / "say"
    args_log = tmp_path / "args.json"
    stdin_log = tmp_path / "stdin.txt"
    _fake_say(say)
    monkeypatch.setenv("PATH", f"{fake_bin}:{os.environ['PATH']}")
    monkeypatch.setenv("SAY_ARGS_LOG", str(args_log))
    monkeypatch.setenv("SAY_STDIN_LOG", str(stdin_log))
    answer = "private synthesis input"
    clip = CommandTts(timeout=5).synthesize(answer)
    args = json.loads(args_log.read_text(encoding="utf-8").splitlines()[-1])
    assert "-f" in args and args[args.index("-f") + 1] == "-"
    assert answer not in args
    assert stdin_log.read_text(encoding="utf-8") == answer
    assert clip.pcm == b"\x00\x00" * 16
