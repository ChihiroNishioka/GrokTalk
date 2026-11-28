from groktalk.bot import MockBot
from groktalk.codec import RawPcmCodec
from groktalk.link.mock import MockTransport
from groktalk.pipeline import run_turn
from groktalk.stt import MockStt
from groktalk.tts import MockTts


def test_pipeline_success_sends_one_audio_reply_and_returns_transcript():
    link = MockTransport()
    result = run_turn(link, RawPcmCodec(), MockStt("こんにちは"), MockBot(), MockTts())
    assert result.ok
    assert result.transcript == "こんにちは"
    assert result.reply == "答え:こんにちは"
    assert len(link.sent_audio) == 1
    assert link.sent_audio[0] == b"\x00\x00" * 1600


def test_pipeline_records_each_stage_duration():
    result = run_turn(MockTransport(), RawPcmCodec(), MockStt(), MockBot(), MockTts())
    assert set(result.timings) == {"capture", "decode", "stt", "bot", "tts", "send"}
    assert all(value >= 0 for value in result.timings.values())


def test_pipeline_calls_stt_bot_and_tts_in_order():
    calls = []

    class OrderedStt:
        def transcribe(self, audio):
            calls.append("stt")
            return MockStt("質問").transcribe(audio)

    class OrderedBot:
        def ask(self, text):
            calls.append("bot")
            return MockBot().ask(text)

    class OrderedTts:
        def synthesize(self, text):
            calls.append("tts")
            return MockTts().synthesize(text)

    result = run_turn(MockTransport(), RawPcmCodec(), OrderedStt(), OrderedBot(), OrderedTts())
    assert result.ok
    assert calls == ["stt", "bot", "tts"]
