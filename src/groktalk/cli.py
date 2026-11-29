import argparse
import json
import sys
import time
import wave
from pathlib import Path

from groktalk.analyze import analyze
from groktalk.audio import read_wav, write_wav
from groktalk.bot import CommandBot, MockBot
from groktalk.codec import RawPcmCodec
from groktalk.commands import run_command
from groktalk.config import load_config
from groktalk.errors import ConfigError, GrokTalkError
from groktalk.link.mock import MockTransport
from groktalk.logs import configure_logging, log_event, resolve_log_dir
from groktalk.pipeline import run_turn
from groktalk.stt import CommandStt, MockStt
from groktalk.tts import CommandTts, MockTts
from groktalk.types import AudioChunk, AudioClip, PttEvent


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(2, "引数を解釈できません。\n")


def _parser() -> SafeArgumentParser:
    parser = SafeArgumentParser(prog="groktalk")
    modes = parser.add_subparsers(dest="mode", required=True)
    packet = modes.add_parser("analyze")
    packet.add_argument("pcap", type=Path)
    conversation = modes.add_parser("conversation")
    conversation.add_argument("wav", type=Path)
    conversation.add_argument("--mock", action="store_true")
    conversation.add_argument("--output", type=Path)
    return parser


def _make_mock_link(clip: AudioClip) -> MockTransport:
    return MockTransport([
        PttEvent("start", 0.0),
        AudioChunk(0, clip.pcm, 0.1),
        PttEvent("end", 0.2),
    ])


def _pipeline_conversation(path: Path, mock: bool):
    clip = read_wav(path)
    if not clip.pcm:
        raise ConfigError("Input WAV contains no audio frames.")
    if mock:
        return run_turn(_make_mock_link(clip), RawPcmCodec(), MockStt("こんにちは。GrokTalkのテストです。"), MockBot(), MockTts())
    config = load_config()
    if config.stt_command is None or config.bot_command is None:
        raise ConfigError("STT and bot command settings are required.")
    link = _make_mock_link(clip)
    return run_turn(
        link,
        RawPcmCodec(),
        CommandStt(config.stt_command, config.stt_timeout),
        CommandBot(config.bot_command, config.bot_timeout),
        CommandTts(config.tts_timeout),
    )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    configure_logging(resolve_log_dir())
    started = time.monotonic()
    log_event("cli_start", mode=args.mode, mock=getattr(args, "mock", False))
    exit_code = 1
    try:
        exit_code = _run(args)
        return exit_code
    finally:
        log_event("cli_end", exit_code=exit_code, elapsed_ms=(time.monotonic() - started) * 1000)


def _run(args: argparse.Namespace) -> int:
    try:
        if args.mode == "analyze":
            print(json.dumps(analyze(args.pcap), ensure_ascii=False, indent=2))
            return 0
        if args.output is not None and not args.mock:
            answer = converse(args.wav)
            print(answer)
            CommandTts(load_config().tts_timeout).speak(answer, args.output)
            return 0
        result = _pipeline_conversation(args.wav, args.mock)
        if not result.ok or result.reply is None:
            print(result.error or "Conversation failed.", file=sys.stderr)
            return 1
        print(result.reply)
        if args.output is not None:
            write_wav(args.output, MockTts().synthesize(result.reply))
        return 0
    except (GrokTalkError, OSError, wave.Error):
        print("Conversation command failed.", file=sys.stderr)
        return 1


def converse(path: str | Path, mock: bool = False) -> str:
    clip = read_wav(path)
    if not clip.pcm:
        raise ValueError("Empty WAV")
    if mock:
        return "こんにちは。GrokTalkのテストです。"
    config = load_config()
    if config.stt_command is None or config.bot_command is None:
        raise ConfigError("STT and bot command settings are required.")
    try:
        output = run_command(config.stt_command, input=f"{path}\n", timeout=config.stt_timeout, kind="stt")
        transcription = output.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise ConfigError("STT command output must be UTF-8.") from exc
    if not transcription:
        raise ConfigError("Speech recognition returned no text.")
    bot = CommandBot(config.bot_command, config.bot_timeout)
    reply = bot.ask(transcription)
    if not reply.text:
        raise ConfigError("Bot returned no reply.")
    return reply.text


def speak(answer: str, output: str | Path) -> None:
    CommandTts().speak(answer, output)
