import json
import logging
import math
import os
import stat
import sys
from collections.abc import Mapping
from contextlib import suppress
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TextIO

LOGGER_NAME = "groktalk"
DEFAULT_MAX_BYTES = 1_048_576
DEFAULT_BACKUPS = 5

EVENTS = frozenset({
    "cli_start", "cli_end", "turn_start", "turn_end", "command_end", "log_error",
})
FIELDS = frozenset({
    "mode", "mock", "exit_code", "elapsed_ms", "ok", "error_kind", "chunks",
    "audio_bytes", "transcript_chars", "reply_chars", "capture_ms", "decode_ms",
    "stt_ms", "bot_ms", "tts_ms", "send_ms", "kind", "status", "returncode",
    "stdin_bytes", "stdout_bytes", "exc_type",
})
TOKENS = frozenset({
    "analyze", "conversation", "stt", "bot", "tts", "command", "ok", "timeout",
    "start_failed", "failed", "cancelled", "too_long", "encoding", "none", "capture_incomplete", "empty_transcript",
    "empty_reply", "config_error", "command_error", "link_error", "unexpected",
})

_logger = logging.getLogger(LOGGER_NAME)
_logger.propagate = False
_logger.addHandler(logging.NullHandler())


def _warn() -> None:
    with suppress(Exception):
        print("ログ設定を使えません。", file=sys.stderr)


def resolve_log_dir(
    environ: Mapping[str, str] | None = None, platform: str | None = None,
) -> Path | None:
    env = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    value = env.get("GROKTALK_LOG_DIR")
    if value is not None:
        if value:
            path = Path(value)
            if path.is_absolute():
                return path
            _warn()
        return None
    if platform == "darwin":
        try:
            home = Path(env["HOME"]) if env.get("HOME") else Path.home()
            return home / "Library" / "Logs" / "GrokTalk"
        except (OSError, RuntimeError):
            _warn()
    return None


class SafeJsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        message = record.msg
        event = message if type(message) is str and message in EVENTS else "unknown_event"
        fields = {}
        supplied = getattr(record, "fields", None)
        if isinstance(supplied, dict):
            for key in FIELDS.intersection(supplied):
                value = supplied[key]
                if value is None or type(value) in (bool, int):
                    fields[key] = value
                elif type(value) is float and math.isfinite(value):
                    fields[key] = round(value, 1) if key.endswith("_ms") else value
                elif type(value) is str:
                    fields[key] = value if value in TOKENS else "[redacted]"
        if record.exc_info and record.exc_info[1] is not None:
            fields["exc_type"] = type(record.exc_info[1]).__name__

        timestamp = datetime.fromtimestamp(record.created, timezone.utc)
        payload = {
            "ts": timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "event": event,
            **dict(sorted(fields.items())),
        }
        return json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


class PrivateRotatingFileHandler(RotatingFileHandler):
    def __init__(
        self, filename: Path, max_bytes: int = DEFAULT_MAX_BYTES, backups: int = DEFAULT_BACKUPS,
    ) -> None:
        self._failed = False
        super().__init__(filename, maxBytes=max_bytes, backupCount=backups, encoding="utf-8")

    def _open(self) -> TextIO:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(self.baseFilename, flags, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError
            os.fchmod(fd, 0o600)
            return os.fdopen(fd, "a", encoding="utf-8")
        except BaseException:
            os.close(fd)
            raise

    def emit(self, record: logging.LogRecord) -> None:
        if not self._failed:
            super().emit(record)

    def handleError(self, record: logging.LogRecord) -> None:
        self._failed = True
        with suppress(Exception):
            self.close()
        _warn()


def configure_logging(
    log_dir: Path | None, *, max_bytes: int = DEFAULT_MAX_BYTES,
    backups: int = DEFAULT_BACKUPS, level: int = logging.INFO,
) -> logging.Logger:
    reset_logging()
    _logger.setLevel(level)
    _logger.propagate = False
    if log_dir is not None:
        try:
            log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            handler = PrivateRotatingFileHandler(log_dir / "groktalk.log", max_bytes, backups)
        except (OSError, ValueError):
            _warn()
        else:
            handler.setFormatter(SafeJsonFormatter())
            _logger.addHandler(handler)
            return _logger
    _logger.addHandler(logging.NullHandler())
    return _logger


def log_event(event: str, level: int = logging.INFO, **fields: object) -> None:
    with suppress(Exception):
        _logger.log(level, event, extra={"fields": fields})


def reset_logging() -> None:
    for handler in _logger.handlers[:]:
        _logger.removeHandler(handler)
        with suppress(Exception):
            handler.close()
