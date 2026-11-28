import wave
from pathlib import Path

from groktalk.types import AudioClip, AudioFormat


def read_wav(path: str | Path) -> AudioClip:
    with wave.open(str(path), "rb") as source:
        fmt = AudioFormat(
            sample_rate=source.getframerate(),
            channels=source.getnchannels(),
            sample_width=source.getsampwidth(),
        )
        return AudioClip(pcm=source.readframes(source.getnframes()), fmt=fmt)


def write_wav(path: str | Path, clip: AudioClip) -> None:
    with wave.open(str(path), "wb") as target:
        target.setnchannels(clip.fmt.channels)
        target.setsampwidth(clip.fmt.sample_width)
        target.setframerate(clip.fmt.sample_rate)
        target.writeframes(clip.pcm)
