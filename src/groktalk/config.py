import json
import math
import os
from dataclasses import dataclass

from groktalk.errors import ConfigError


@dataclass(frozen=True)
class Config:
    stt_command: tuple[str, ...] | None
    bot_command: tuple[str, ...] | None
    stt_timeout: float = 120.0
    bot_timeout: float = 120.0
    tts_timeout: float = 120.0


def _command_from_env(name: str, environ: dict[str, str]) -> tuple[str, ...] | None:
    raw = environ.get(name)
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ConfigError("Command setting must be a JSON argv array.") from exc
    if not isinstance(value, list) or not value or any(not isinstance(item, str) or not item for item in value):
        raise ConfigError("Command setting must be a non-empty JSON argv array of strings.")
    return tuple(value)


def _timeout_from_env(name: str, environ: dict[str, str], default: float) -> float:
    raw = environ.get(name)
    if raw is None:
        return default
    try:
        timeout = float(raw)
    except ValueError as exc:
        raise ConfigError("Timeout setting must be a positive number.") from exc
    if not math.isfinite(timeout) or timeout <= 0:
        raise ConfigError("Timeout setting must be a positive number.")
    return timeout


def load_config(environ: dict[str, str] | None = None) -> Config:
    env = os.environ if environ is None else environ
    return Config(
        stt_command=_command_from_env("GROKTALK_STT_COMMAND", env),
        bot_command=_command_from_env("GROKTALK_BOT_COMMAND", env),
        stt_timeout=_timeout_from_env("GROKTALK_STT_TIMEOUT", env, 120.0),
        bot_timeout=_timeout_from_env("GROKTALK_BOT_TIMEOUT", env, 120.0),
        tts_timeout=_timeout_from_env("GROKTALK_TTS_TIMEOUT", env, 120.0),
    )
