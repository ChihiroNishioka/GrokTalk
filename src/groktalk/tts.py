import wave
from pathlib import Path

from groktalk.audio import read_wav
from groktalk.commands import run_command
from groktalk.errors import CommandError
from groktalk.types import AudioClip


class MockTts:
    def synthesize(self, text: str) -> AudioClip:
        return AudioClip(pcm=b"\x00\x00" * 1600)


class CommandTts:
    def __init__(self, timeout: float = 120.0) -> None:
        self.timeout = timeout

    def synthesize(self, text: str) -> AudioClip:
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            output_path = Path(directory) / "reply.wav"
            run_command(
                ("say", "-v", "Kyoko", "--data-format=LEI16@16000", "-o", str(output_path), "-f", "-"),
                input=text,
                timeout=self.timeout,
                kind="tts",
            )
            try:
                return read_wav(output_path)
            except (OSError, EOFError, wave.Error) as exc:
                raise CommandError("TTS command did not produce a readable WAV file.") from exc

    def speak(self, text: str, output: str | Path) -> None:
        run_command(
            ("say", "-v", "Kyoko", "-o", str(output), "-f", "-"),
            input=text,
            timeout=self.timeout,
            kind="tts",
        )
