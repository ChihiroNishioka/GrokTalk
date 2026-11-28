from groktalk.bot import MockBot
from groktalk.codec import RawPcmCodec
from groktalk.errors import CommandError
from groktalk.link.mock import MockTransport
from groktalk.pipeline import run_turn
from groktalk.stt import MockStt
from groktalk.tts import MockTts
from groktalk.types import AudioChunk, LinkState, PttEvent


def test_empty_transcription_skips_bot_and_audio_send():
    link = MockTransport()
    result = run_turn(link, RawPcmCodec(), MockStt(""), MockBot(), MockTts())
    assert not result.ok
    assert result.transcript == ""
    assert result.error == "Speech recognition returned no text."
    assert link.sent_audio == []


def test_bot_timeout_returns_failure_without_sending_audio():
    class TimedOutBot:
        def ask(self, text):
            raise CommandError("External command timed out.")

    link = MockTransport()
    result = run_turn(link, RawPcmCodec(), MockStt(), TimedOutBot(), MockTts())
    assert not result.ok
    assert result.error == "External command timed out."
    assert link.sent_audio == []


def test_missing_ptt_end_marks_capture_failed():
    events = [PttEvent("start", 0.0), AudioChunk(0, b"\x00\x00", 0.1)]
    link = MockTransport(events)
    result = run_turn(link, RawPcmCodec(), MockStt(), MockBot(), MockTts())
    assert not result.ok
    assert result.error == "Audio capture ended before PTT release."
    assert link.sent_audio == []
    assert link.state is LinkState.LOST
