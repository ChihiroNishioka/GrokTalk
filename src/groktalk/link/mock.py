from collections.abc import Iterable, Iterator

from groktalk.errors import LinkError
from groktalk.types import AudioChunk, LinkEvent, LinkState, PttEvent


class MockTransport:
    def __init__(
        self,
        events: Iterable[LinkEvent] | None = None,
        *,
        lose_after_s: float | None = None,
    ) -> None:
        self._events = list(events if events is not None else [
            PttEvent("start", 0.0),
            AudioChunk(0, b"\x00\x00" * 160, 0.1),
            AudioChunk(1, b"\x00\x00" * 160, 0.2),
            AudioChunk(2, b"\x00\x00" * 160, 0.3),
            PttEvent("end", 0.4),
        ])
        self._state = LinkState.DISCONNECTED
        self._lose_after_s = lose_after_s
        self._last_keepalive = 0.0
        self.sent_audio: list[bytes] = []

    @property
    def state(self) -> LinkState:
        return self._state

    def connect(self) -> None:
        self._state = LinkState.CONNECTING
        self._state = LinkState.CONNECTED

    def close(self) -> None:
        self._state = LinkState.DISCONNECTED

    def observe_keepalive(self, at: float) -> None:
        self._last_keepalive = at
        if self._state is LinkState.LOST:
            self._state = LinkState.CONNECTED

    def tick(self, at: float) -> LinkState:
        if self._lose_after_s is not None and at - self._last_keepalive > self._lose_after_s:
            self._state = LinkState.LOST
        return self._state

    def events(self, timeout: float) -> Iterator[LinkEvent]:
        if self._state is not LinkState.CONNECTED:
            raise LinkError("Transport is not connected.")
        saw_end = False
        for event in self._events:
            if isinstance(event, PttEvent) and event.kind == "end":
                saw_end = True
            yield event
        if not saw_end:
            self._state = LinkState.LOST

    def send_audio(self, data: bytes) -> None:
        if self._state is not LinkState.CONNECTED:
            raise LinkError("Transport is not connected.")
        self.sent_audio.append(data)
