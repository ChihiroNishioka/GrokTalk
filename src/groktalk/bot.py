from groktalk.commands import run_command
from groktalk.errors import ConfigError
from groktalk.types import BotReply


class MockBot:
    def ask(self, text: str) -> BotReply:
        return BotReply(text=f"答え:{text}")


class CommandBot:
    def __init__(self, argv: tuple[str, ...], timeout: float = 120.0) -> None:
        self.argv = argv
        self.timeout = timeout

    def ask(self, text: str) -> BotReply:
        output = run_command(self.argv, input=f"{text}\n", timeout=self.timeout, kind="bot")
        try:
            answer = output.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise ConfigError("Bot command output must be UTF-8.") from exc
        return BotReply(text=answer)
