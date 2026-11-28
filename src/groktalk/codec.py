from groktalk.types import AudioChunk, AudioClip, Codec, PCM16_MONO_16K


class RawPcmCodec:
    def decode(self, chunks: list[AudioChunk]) -> AudioClip:
        return AudioClip(pcm=b"".join(chunk.payload for chunk in chunks), fmt=PCM16_MONO_16K)

    def encode(self, clip: AudioClip) -> bytes:
        return clip.pcm
