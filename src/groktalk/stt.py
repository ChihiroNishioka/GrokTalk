import tempfile
from pathlib import Path

from groktalk.audio import write_wav
from groktalk.commands import run_command
from groktalk.errors import ConfigError
from groktalk.types import AudioClip, Transcript


class MockStt:
    def __init__(self, text: str = "こんにちは") -> None:
        self.text = text

    def transcribe(self, clip: AudioClip) -> Transcript:
        return Transcript(text=self.text)


class CommandStt:
    def __init__(self, argv: tuple[str, ...], timeout: float = 120.0) -> None:
        self.argv = argv
        self.timeout = timeout

    def transcribe(self, clip: AudioClip) -> Transcript:
        with tempfile.TemporaryDirectory() as directory:
            wav_path = Path(directory) / "input.wav"
            write_wav(wav_path, clip)
            output = run_command(self.argv, input=f"{wav_path}\n", timeout=self.timeout, kind="stt")
        try:
            text = output.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise ConfigError("STT command output must be UTF-8.") from exc
        return Transcript(text=text)
