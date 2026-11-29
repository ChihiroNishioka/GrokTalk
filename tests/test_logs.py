import ast
import json
import logging
import re
import stat
import sys
from pathlib import Path

import pytest

from groktalk.audio import write_wav
from groktalk.bot import MockBot
from groktalk.cli import main
from groktalk.codec import RawPcmCodec
from groktalk.commands import run_command
from groktalk.errors import CommandError, ConfigError, GrokTalkError, LinkError
from groktalk.link.mock import MockTransport
from groktalk.logs import configure_logging, log_event, resolve_log_dir
from groktalk.pipeline import run_turn
from groktalk.stt import MockStt
from groktalk.tts import MockTts
from groktalk.types import AudioClip, BotReply, PttEvent

BODY = "カナリア本文-7f3a"
ARGV = "argv-canary-9b1c"
ENV = "env-canary-2d4e"
STDERR = "stderr-canary-5a6b"
EXCEPTION = "exception-canary-0e8f"
WARNING = "ログ設定を使えません。\n"


@pytest.fixture
def wav_path(tmp_path):
    path = tmp_path / "wav-canary-1c6a.wav"
    write_wav(path, AudioClip(b"\x00\x00" * 16))
    return path


def records(directory):
    return [
        json.loads(line)
        for line in (directory / "groktalk.log").read_text(encoding="utf-8").splitlines()
    ]


def assert_no_canaries(directory, *extra):
    data = b"".join(path.read_bytes() for path in directory.iterdir())
    for value in (BODY, ARGV, ENV, STDERR, EXCEPTION, *extra):
        assert value.encode() not in data
        assert json.dumps(value, ensure_ascii=True)[1:-1].encode() not in data


def test_cli_mock_logs_json_without_mixing_with_output(log_dir, wav_path, capsys):
    assert main(["conversation", str(wav_path), "--mock"]) == 0
    rows = records(log_dir)
    assert [row["event"] for row in rows] == ["cli_start", "turn_start", "turn_end", "cli_end"]
    assert rows[0]["mode"] == "conversation"
    assert rows[0]["mock"] is True
    assert rows[-1]["exit_code"] == 0
    assert rows[-1]["elapsed_ms"] >= 0
    for row in rows:
        assert list(row) == ["ts", "level", "event", *sorted(set(row) - {"ts", "level", "event"})]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", row["ts"])
        assert row["level"] == "INFO"
    out, err = capsys.readouterr()
    assert '"event":' not in out
    assert err == ""


@pytest.mark.parametrize(("args", "exit_code"), [(["--help"], 0), (["--mock"], 2)])
def test_cli_exits_during_argument_parsing_without_logging(log_dir, capsys, args, exit_code):
    with pytest.raises(SystemExit) as raised:
        main(args)
    assert raised.value.code == exit_code
    assert not log_dir.exists()
    assert '"event":' not in "".join(capsys.readouterr())


def test_cli_real_commands_log_metadata_without_canaries(log_dir, wav_path, monkeypatch, capsys):
    monkeypatch.setenv("GROKTALK_SECRET_DUMMY", ENV)
    stt_code = (
        "import os, sys; "
        "assert sys.stdin.read().strip().endswith('.wav'); "
        f"print({BODY!r}); print(os.environ['GROKTALK_SECRET_DUMMY'], file=sys.stderr); "
        f"print({STDERR!r}, file=sys.stderr)"
    )
    bot_code = "import sys; print(sys.stdin.read().strip() + '!')"
    for name, code in (("STT", stt_code), ("BOT", bot_code)):
        monkeypatch.setenv(f"GROKTALK_{name}_COMMAND", json.dumps([sys.executable, "-c", code, ARGV]))

    def fake_say(argv, *, input, timeout, kind):
        assert argv[0] == "say"
        assert kind == "tts"
        assert input == BODY + "!"
        write_wav(argv[argv.index("-o") + 1], AudioClip(b"\x00\x00" * 16))

    monkeypatch.setattr("groktalk.tts.run_command", fake_say)
    assert main(["conversation", str(wav_path)]) == 0
    rows = records(log_dir)
    assert [row["event"] for row in rows] == [
        "cli_start", "turn_start", "command_end", "command_end", "turn_end", "cli_end",
    ]
    assert [row["kind"] for row in rows if row["event"] == "command_end"] == ["stt", "bot"]
    turn = rows[-2]
    assert turn["transcript_chars"] == len(BODY)
    assert turn["reply_chars"] == len(BODY + "!")
    assert turn["audio_bytes"] == 32
    assert turn["chunks"] == 1
    assert all(turn[f"{phase}_ms"] >= 0 for phase in ("capture", "decode", "stt", "bot", "tts", "send"))
    assert_no_canaries(log_dir, str(wav_path), sys.executable)
    assert capsys.readouterr() == (BODY + "!\n", "")


@pytest.mark.parametrize("kind", [
    "none", "capture_incomplete", "empty_transcript", "empty_reply",
    "config_error", "command_error", "link_error", "unexpected",
])
def test_turn_end_reports_outcome(log_dir, kind):
    configure_logging(log_dir)
    link = MockTransport([PttEvent("start", 0.0)]) if kind == "capture_incomplete" else MockTransport()
    stt = MockStt("" if kind == "empty_transcript" else BODY)

    class TestBot:
        def ask(self, text):
            errors = {
                "config_error": ConfigError, "command_error": CommandError,
                "link_error": LinkError, "unexpected": RuntimeError,
            }
            if kind in errors:
                raise errors[kind](EXCEPTION)
            return BotReply("" if kind == "empty_reply" else text)

    result = run_turn(link, RawPcmCodec(), stt, TestBot(), MockTts())
    start, end = records(log_dir)
    assert start["event"] == "turn_start"
    assert end["event"] == "turn_end"
    assert end["error_kind"] == kind
    assert end["ok"] is result.ok is (kind == "none")
    expected_transcript_chars = 0 if kind in {"capture_incomplete", "empty_transcript"} else len(BODY)
    assert end["transcript_chars"] == expected_transcript_chars
    assert end["reply_chars"] == (len(BODY) if result.ok else 0)
    assert_no_canaries(log_dir)



def test_turn_maps_bot_error_as_command_error(log_dir):
    configure_logging(log_dir)
    from groktalk.bot import MockBot
    result = run_turn(MockTransport(), RawPcmCodec(), MockStt(), MockBot(error="timeout"), MockTts())
    assert not result.ok
    assert result.error == "Bot timed out."
    assert records(log_dir)[-1]["error_kind"] == "command_error"
    assert_no_canaries(log_dir)


def test_turn_maps_other_groktalk_errors(log_dir):
    configure_logging(log_dir)

    class FailingStt:
        def transcribe(self, clip):
            raise GrokTalkError(EXCEPTION)

    assert not run_turn(MockTransport(), RawPcmCodec(), FailingStt(), MockBot(), MockTts()).ok
    assert records(log_dir)[-1]["error_kind"] == "unexpected"
    assert_no_canaries(log_dir)


@pytest.mark.parametrize(("status", "returncode", "code"), [
    ("ok", 0, "import sys; print(sys.stdin.read(), end='')"),
    ("timeout", None, "import time; time.sleep(5)"),
    ("start_failed", None, None),
    ("failed", 7, "import sys; print(sys.stdin.read(), end=''); sys.exit(7)"),
])
def test_command_end_reports_status(log_dir, tmp_path, status, returncode, code):
    configure_logging(log_dir)
    argv = (str(tmp_path / ARGV),) if code is None else (sys.executable, "-c", code, ARGV)
    if status == "ok":
        assert run_command(argv, input=BODY, timeout=5) == BODY.encode()
    else:
        with pytest.raises(CommandError) as raised:
            run_command(argv, input=BODY, timeout=0.2 if status == "timeout" else 5)
        assert ARGV not in str(raised.value)
        assert BODY not in str(raised.value)
    [row] = records(log_dir)
    assert row["event"] == "command_end"
    assert row["kind"] == "command"
    assert row["status"] == status
    assert row["returncode"] == returncode
    assert row["stdin_bytes"] == len(BODY.encode())
    assert row["stdout_bytes"] == (len(BODY.encode()) if code and status != "timeout" else 0)
    assert row["elapsed_ms"] >= 0
    assert_no_canaries(log_dir, sys.executable)


def test_formatter_does_not_render_message_arguments_or_traceback(log_dir):
    configure_logging(log_dir)
    logger = logging.getLogger("groktalk")
    logger.error("CANARY %s", "CANARY2", stack_info=True)
    logger.error({"message": BODY})
    try:
        raise ValueError(EXCEPTION)
    except ValueError:
        logger.exception(EXCEPTION)
    *ordinary, exception = records(log_dir)
    for row in ordinary:
        assert row["event"] == "unknown_event"
        assert set(row) == {"ts", "level", "event"}
    assert exception["event"] == "unknown_event"
    assert exception["exc_type"] == "ValueError"
    assert set(exception) == {"ts", "level", "event", "exc_type"}
    assert_no_canaries(log_dir, "CANARY", "CANARY2")


def test_event_fields_are_filtered(log_dir):
    configure_logging(log_dir)
    log_event("turn_end", transcript=BODY, kind=ARGV, stt_ms=float("nan"),
              bot_ms=float("inf"), capture_ms=1.24, chunks=1, audio_bytes=b"unused",
              ok=False, returncode=None, error_kind="none")
    [row] = records(log_dir)
    assert {key: value for key, value in row.items() if key not in {"ts", "level", "event"}} == {
        "kind": "[redacted]", "capture_ms": 1.2, "chunks": 1,
        "ok": False, "returncode": None, "error_kind": "none",
    }
    assert_no_canaries(log_dir)


def test_rotation_limits_generations_and_keeps_file_modes(log_dir):
    configure_logging(log_dir, max_bytes=200, backups=2)
    for _ in range(50):
        log_event("turn_end", kind=ARGV, ok=True, reply_chars=len(BODY))
    files = list(log_dir.iterdir())
    assert {path.name for path in files} == {"groktalk.log", "groktalk.log.1", "groktalk.log.2"}
    for path in files:
        lines = path.read_bytes().splitlines(keepends=True)
        assert sum(map(len, lines)) <= 200 + max(map(len, lines))
        assert all(json.loads(line)["event"] == "turn_end" for line in lines)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700
    assert_no_canaries(log_dir)


def test_reconfigure_secures_existing_file_without_duplicate_records(log_dir):
    log_dir.mkdir()
    path = log_dir / "groktalk.log"
    path.touch()
    path.chmod(0o644)
    configure_logging(log_dir)
    configure_logging(log_dir)
    log_event("turn_start")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [row["event"] for row in records(log_dir)] == ["turn_start"]


@pytest.mark.parametrize("obstruction", ["symlink", "parent_file", "relative"])
def test_log_setup_failure_keeps_cli_result(log_dir, tmp_path, wav_path, capsys, monkeypatch, obstruction):
    args = ["conversation", str(wav_path), "--mock"]
    monkeypatch.setenv("GROKTALK_LOG_DIR", "")
    expected_exit = main(args)
    expected_out, _ = capsys.readouterr()
    target = tmp_path / "symlink-target"
    target.write_bytes(b"")
    if obstruction == "symlink":
        log_dir.mkdir()
        (log_dir / "groktalk.log").symlink_to(target)
    elif obstruction == "parent_file":
        log_dir.touch(mode=0o400)
        log_dir = log_dir / "unwritable"
    else:
        log_dir = Path("relative-canary/logs")
    monkeypatch.setenv("GROKTALK_LOG_DIR", str(log_dir))
    assert main(args) == expected_exit == 0
    assert capsys.readouterr() == (expected_out, WARNING)
    assert target.read_bytes() == b""


def test_rotation_io_failure_disables_logging(log_dir, capsys):
    configure_logging(log_dir, max_bytes=100, backups=1)
    log_event("turn_start")
    (log_dir / "groktalk.log.1").mkdir()
    log_event("turn_end", kind=ARGV, ok=True)
    log_event("cli_end")
    assert capsys.readouterr() == ("", WARNING)
    assert [row["event"] for row in records(log_dir)] == ["turn_start"]


def test_log_dir_resolution(log_dir, tmp_path, capsys):
    home = {"HOME": str(tmp_path)}
    assert resolve_log_dir(home, "darwin") == tmp_path / "Library/Logs/GrokTalk"
    assert resolve_log_dir(home, "linux") is None
    assert resolve_log_dir({**home, "GROKTALK_LOG_DIR": ""}, "darwin") is None
    assert resolve_log_dir({**home, "GROKTALK_LOG_DIR": ARGV}, "darwin") is None
    assert capsys.readouterr() == ("", WARNING)
    assert resolve_log_dir(platform="linux") == log_dir


def test_logs_imports_are_from_standard_library():
    from groktalk import logs

    tree = ast.parse(Path(logs.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [name.name for name in node.names]
        elif isinstance(node, ast.ImportFrom):
            modules = [node.module or ""]
        else:
            continue
        assert all(module.split(".")[0] in sys.stdlib_module_names | {"groktalk"} for module in modules)
