import time

from groktalk.errors import BotError, CommandError, ConfigError, GrokTalkError, LinkError
from groktalk.logs import log_event
from groktalk.types import (
    AudioChunk,
    Bot,
    Codec,
    PttEvent,
    Stt,
    Transport,
    TurnResult,
    Tts,
)


def _elapsed(started: float) -> float:
    return time.monotonic() - started


def run_turn(link: Transport, codec: Codec, stt: Stt, bot: Bot, tts: Tts) -> TurnResult:
    log_event("turn_start")
    timings: dict[str, float] = {}
    chunks: list[AudioChunk] = []
    transcript_chars = reply_chars = 0

    def finish(result: TurnResult, error_kind: str = "none") -> TurnResult:
        milliseconds = {
            f"{phase}_ms": timings[phase] * 1000 if phase in timings else None
            for phase in ("capture", "decode", "stt", "bot", "tts", "send")
        }
        log_event(
            "turn_end", ok=result.ok, error_kind=error_kind,
            chunks=len(chunks), audio_bytes=sum(len(chunk.payload) for chunk in chunks),
            transcript_chars=transcript_chars, reply_chars=reply_chars, **milliseconds,
        )
        return result

    capture_start = time.monotonic()
    try:
        link.connect()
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
            return finish(
                TurnResult(ok=False, error="Audio capture ended before PTT release.", timings=timings),
                "capture_incomplete",
            )

        started_at = time.monotonic()
        clip = codec.decode(chunks)
        timings["decode"] = _elapsed(started_at)
        started_at = time.monotonic()
        transcript = stt.transcribe(clip)
        timings["stt"] = _elapsed(started_at)
        transcript_chars = len(transcript.text)
        if not transcript.text.strip():
            return finish(
                TurnResult(ok=False, transcript="", error="Speech recognition returned no text.", timings=timings),
                "empty_transcript",
            )

        started_at = time.monotonic()
        reply = bot.ask(transcript.text)
        timings["bot"] = _elapsed(started_at)
        reply_chars = len(reply.text)
        if not reply.text.strip():
            return finish(
                TurnResult(ok=False, transcript=transcript.text, error="Bot returned no reply.", timings=timings),
                "empty_reply",
            )

        started_at = time.monotonic()
        response = tts.synthesize(reply.text)
        timings["tts"] = _elapsed(started_at)
        started_at = time.monotonic()
        encoded = codec.encode(response)
        link.send_audio(encoded)
        timings["send"] = _elapsed(started_at)
        return finish(TurnResult(ok=True, transcript=transcript.text, reply=reply.text, timings=timings))
    except GrokTalkError as exc:
        timings.setdefault("capture", _elapsed(capture_start))
        error_kinds = ((ConfigError, "config_error"), (CommandError, "command_error"), (BotError, "command_error"), (LinkError, "link_error"))
        kind = next((kind for error_type, kind in error_kinds if isinstance(exc, error_type)), "unexpected")
        return finish(TurnResult(ok=False, error=str(exc), timings=timings), kind)
    except Exception:
        timings.setdefault("capture", _elapsed(capture_start))
        return finish(TurnResult(ok=False, error="Conversation pipeline failed.", timings=timings), "unexpected")
