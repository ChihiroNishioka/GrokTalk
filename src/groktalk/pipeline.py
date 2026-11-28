import time

from groktalk.errors import GrokTalkError
from groktalk.types import (
    AudioChunk,
    Bot,
    Codec,
    LinkEvent,
    PttEvent,
    Stt,
    Transport,
    TurnResult,
    Tts,
)


def _elapsed(started: float) -> float:
    return time.monotonic() - started


def run_turn(link: Transport, codec: Codec, stt: Stt, bot: Bot, tts: Tts) -> TurnResult:
    timings: dict[str, float] = {}
    capture_start = time.monotonic()
    try:
        link.connect()
        chunks: list[AudioChunk] = []
        started = False
        ended = False
        for event in link.events(timeout=30.0):
            if isinstance(event, PttEvent):
                if event.kind == "start":
                    started = True
                elif event.kind == "end" and started:
                    ended = True
                    break
            elif started:
                chunks.append(event)
        timings["capture"] = _elapsed(capture_start)
        if not started or not ended:
            return TurnResult(ok=False, error="Audio capture ended before PTT release.", timings=timings)

        started_at = time.monotonic()
        clip = codec.decode(chunks)
        timings["decode"] = _elapsed(started_at)
        started_at = time.monotonic()
        transcript = stt.transcribe(clip)
        timings["stt"] = _elapsed(started_at)
        if not transcript.text.strip():
            return TurnResult(ok=False, transcript="", error="Speech recognition returned no text.", timings=timings)

        started_at = time.monotonic()
        reply = bot.ask(transcript.text)
        timings["bot"] = _elapsed(started_at)
        if not reply.text.strip():
            return TurnResult(ok=False, transcript=transcript.text, error="Bot returned no reply.", timings=timings)

        started_at = time.monotonic()
        response = tts.synthesize(reply.text)
        timings["tts"] = _elapsed(started_at)
        started_at = time.monotonic()
        encoded = codec.encode(response)
        link.send_audio(encoded)
        timings["send"] = _elapsed(started_at)
        return TurnResult(ok=True, transcript=transcript.text, reply=reply.text, timings=timings)
    except GrokTalkError as exc:
        timings.setdefault("capture", _elapsed(capture_start))
        return TurnResult(ok=False, error=str(exc), timings=timings)
    except Exception:
        timings.setdefault("capture", _elapsed(capture_start))
        return TurnResult(ok=False, error="Conversation pipeline failed.", timings=timings)
