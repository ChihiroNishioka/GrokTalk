from dataclasses import dataclass, field
from enum import Enum
from typing import Iterator, Literal, Protocol, Union


@dataclass(frozen=True)
class AudioFormat:
    sample_rate: int
    channels: int
    sample_width: int


PCM16_MONO_16K = AudioFormat(sample_rate=16000, channels=1, sample_width=2)


@dataclass(frozen=True)
class AudioClip:
    pcm: bytes
    fmt: AudioFormat = PCM16_MONO_16K

    @property
    def duration_s(self) -> float:
        bytes_per_second = self.fmt.sample_rate * self.fmt.channels * self.fmt.sample_width
        return len(self.pcm) / bytes_per_second


@dataclass(frozen=True)
class AudioChunk:
    seq: int
    payload: bytes
    received_at: float


@dataclass(frozen=True)
class PttEvent:
    kind: Literal["start", "end"]
    at: float


class LinkState(Enum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    LOST = "lost"


@dataclass(frozen=True)
class Transcript:
    text: str
    lang: str = "ja"


@dataclass(frozen=True)
class BotReply:
    text: str


@dataclass(frozen=True)
class BotHealth:
    ok: bool
    reason: Literal["ready", "not_configured", "not_executable", "unhealthy"]


@dataclass(frozen=True)
class TurnResult:
    ok: bool
    transcript: str | None = None
    reply: str | None = None
    error: str | None = None
    timings: dict[str, float] = field(default_factory=dict)


LinkEvent = Union[PttEvent, AudioChunk]


class Transport(Protocol):
    @property
    def state(self) -> LinkState: ...

    def connect(self) -> None: ...

    def close(self) -> None: ...

    def events(self, timeout: float) -> Iterator[LinkEvent]: ...

    def send_audio(self, data: bytes) -> None: ...


class Codec(Protocol):
    def decode(self, chunks: list[AudioChunk]) -> AudioClip: ...

    def encode(self, clip: AudioClip) -> bytes: ...


class Stt(Protocol):
    def transcribe(self, clip: AudioClip) -> Transcript: ...


class Bot(Protocol):
    def ask(self, text: str) -> BotReply:
        """前後の空白を除いた空でない応答を返す。失敗時は BotError を送出する。"""

    def health(self) -> BotHealth:
        """コマンドを起動せず、例外を送出せずに状態を返す。"""

    def cancel(self) -> None:
        """進行中の要求を止める。繰り返し呼べる。"""


class Tts(Protocol):
    def synthesize(self, text: str) -> AudioClip: ...
