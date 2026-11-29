from typing import Literal


class GrokTalkError(Exception):
    """Base class for errors safe to show without command or conversation data."""


class ConfigError(GrokTalkError):
    pass


class CommandError(GrokTalkError):
    def __init__(
        self, message: str, *, code: Literal["timeout", "failed", "cancelled", "too_long"] = "failed"
    ) -> None:
        super().__init__(message)
        self.code = code


class BotError(GrokTalkError):
    _messages = {
        "timeout": "Bot timed out.",
        "failed": "Bot command failed.",
        "empty": "Bot returned no reply.",
        "encoding": "Bot output must be UTF-8.",
        "too_long": "Bot reply is too long.",
        "cancelled": "Bot request was cancelled.",
    }

    def __init__(self, code: str) -> None:
        super().__init__(self._messages.get(code, self._messages["failed"]))
        self.code = code if code in self._messages else "failed"


class LinkError(GrokTalkError):
    pass
