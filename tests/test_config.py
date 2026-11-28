import pytest

from groktalk.config import load_config
from groktalk.errors import ConfigError


def test_loads_json_argv_and_default_timeouts():
    config = load_config({"GROKTALK_STT_COMMAND": '["whisper-cli", "-l", "ja"]'})
    assert config.stt_command == ("whisper-cli", "-l", "ja")
    assert config.bot_command is None
    assert config.stt_timeout == 120.0


@pytest.mark.parametrize(
    "raw",
    [
        'not-json-value',
        '"not-a-list"',
        "[]",
        '["program", 3]',
        '["program", ""]',
    ],
)
def test_rejects_invalid_command_values_without_echoing_input(raw):
    with pytest.raises(ConfigError) as raised:
        load_config({"GROKTALK_STT_COMMAND": raw})
    assert raw not in str(raised.value)


def test_timeout_must_be_positive_number():
    for value in ("0", "nan", "inf", "-inf"):
        with pytest.raises(ConfigError):
            load_config({"GROKTALK_BOT_TIMEOUT": value})
