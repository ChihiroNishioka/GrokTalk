from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
from threading import Event, Lock

from groktalk.commands import normalize_newlines, run_command
from groktalk.errors import BotError, CommandError
from groktalk.types import BotHealth, BotReply


def _reply(text: str) -> BotReply:
    answer = text.strip()
    if not answer:
        raise BotError("empty")
    return BotReply(text=answer)


class _CancellableBot:
    def __init__(self) -> None:
        self._lock = Lock()
        self._active: set[Event] = set()

    @contextmanager
    def _request(self) -> Iterator[Event]:
        event = Event()
        with self._lock:
            self._active.add(event)
        try:
            yield event
        finally:
            with self._lock:
                self._active.remove(event)

    def cancel(self) -> None:
        with self._lock:
            for event in self._active:
                event.set()


class MockBot(_CancellableBot):
    def __init__(
        self,
        reply: str | None = None,
        *,
        delay: float = 0.0,
        error: str | None = None,
        healthy: bool = True,
        timeout: float = 120.0,
    ) -> None:
        super().__init__()
        self.calls = 0
        self._reply = reply
        self._delay = delay
        self._error = error
        self._healthy = healthy
        self._timeout = timeout

    def ask(self, text: str) -> BotReply:
        with self._request() as event:
            with self._lock:
                self.calls += 1
            if event.wait(min(self._delay, self._timeout)):
                raise BotError("cancelled")
            if self._delay > self._timeout:
                raise BotError("timeout")
            if self._error is not None:
                raise BotError(self._error)
            return _reply(f"答え:{text}" if self._reply is None else self._reply)

    def health(self) -> BotHealth:
        return BotHealth(self._healthy, "ready" if self._healthy else "unhealthy")


class CommandBot(_CancellableBot):
    def __init__(self, argv: tuple[str, ...], timeout: float = 120.0) -> None:
        super().__init__()
        self.argv = argv
        self.timeout = timeout

    def ask(self, text: str) -> BotReply:
        try:
            with self._request() as event:
                code, answer = self._ask_once(text, event)
            if code == "ok":
                return BotReply(text=answer)
        except Exception:
            code = "failed"
        raise BotError(code) from None

    def _ask_once(self, text: str, event: Event) -> tuple[str, str]:
        if not self.argv:
            return "failed", ""
        try:
            question = (text.rstrip("\n") + "\n").encode("utf-8")
            output = run_command(
                self.argv,
                input=question,
                timeout=self.timeout,
                kind="bot",
                cancel_event=event,
                max_bytes=65536,
            )
            answer = normalize_newlines(output.decode("utf-8")).strip()
        except CommandError as exc:
            return exc.code, ""
        except UnicodeDecodeError:
            return "encoding", ""
        except Exception:
            return "failed", ""
        return ("ok", answer) if answer else ("empty", "")

    def health(self) -> BotHealth:
        if not self.argv:
            return BotHealth(False, "not_configured")
        executable = self.argv[0]
        try:
            if os.path.isabs(executable):
                ready = Path(executable).is_file() and os.access(executable, os.X_OK)
            else:
                ready = shutil.which(executable) is not None
        except (OSError, ValueError):
            ready = False
        return BotHealth(ready, "ready" if ready else "not_executable")
