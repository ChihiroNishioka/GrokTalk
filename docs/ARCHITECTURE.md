# アーキテクチャ

## 音声の流れ

```mermaid
flowchart LR
    A[ParentLink / Transport] --> B[Capture]
    B --> C[Codec.decode]
    C --> D[Stt]
    D --> E[Bot]
    E --> F[Tts]
    F --> G[Codec.encode]
    G --> H[ParentLink.send_audio]
    F --> I[WAV出力]
```

Phase 0では `MockTransport`、`RawPcmCodec`、`MockStt`、`MockBot`、`MockTts` を使います。CLIの互換経路は初期コードのWAV入力、STTコマンド、BOTコマンドの受け渡しを保ちます。

`say` の回答入力には `-f -` を使います。初期CLIの `-- <回答>` 形式と異なり、回答本文をプロセス引数へ載せず、標準入力から渡します。非mockの `--output` はSTTとBOTで回答を得てから `say -v Kyoko -o <出力> -f -` を1回呼びます。mock出力は `say` を使わず、無音WAVを直接書きます。

## 型と境界

`types.py` は凍結dataclassとProtocolを定義します。`AudioClip` はPCMバイト列と `AudioFormat` を持ちます。`AudioChunk` は形式未確認のpayloadをバイト列で保持します。PTTイベントは開始と終了だけを表します。

`Transport` は接続、切断、イベント取得、音声送信を定義します。Phase 0の実装はモックのみです。`Codec` はチャンクを内部音声形式へ変換します。`Stt`、`Bot`、`Tts` はモックまたは外部コマンドで実装します。

## 依存の向き

```mermaid
flowchart TD
    CLI --> Pipeline
    Pipeline --> Types
    Pipeline --> Transport
    Pipeline --> Codec
    Pipeline --> Stt
    Pipeline --> Bot
    Pipeline --> Tts
    Adapters --> Commands
    Commands --> OS
```

GrokTalkはGrokWatchをimportしません。GrokWatchにある考え方はGrokTalk側で小さく再定義します。
