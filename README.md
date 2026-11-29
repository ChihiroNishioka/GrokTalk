Turn a 3COINS video transceiver into a voice interface for GrokBot on Mac mini.

# GrokTalk

状態: MVP 未完成・実機未検証。

紫色の3COINS親機をGrokBotの音声窓口にするための実験用ソフトウェアです。Phase 0 はモック会話、外部コマンド境界、キャプチャのUDP集計を用意します。無線通信、音声コーデック、実STT、実TTSは実機で検証していません。

## 必要環境

- macOS
- `uv`
- Python 3.10以降
- `tshark`。`analyze` を使う場合のみ必要です。

## クイックスタート

```sh
uv sync --locked
python3 - <<'PY'
import wave

with wave.open("sample.wav", "wb") as output:
    output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
    output.writeframes(b"\x00\x00" * 160)
PY
uv run groktalk conversation sample.wav --mock
uv run groktalk conversation sample.wav --mock --output reply.wav
```

`--mock` requires a non-empty WAV file and prints a fixed reply. Mock `--output` writes a valid silent WAV and does not call `say`. Use a `.wav` extension for mock output.

For non-mock `--output`, `say` writes the response directly to the requested path. The extension is passed through unchanged. macOS `say` receives the response on standard input, so the response does not appear in its arguments.

## 外部コマンド

`GROKTALK_STT_COMMAND` と `GROKTALK_BOT_COMMAND` にJSON配列形式のコマンドを設定します。STTコマンドは標準入力からWAVファイルのパスを受け取り、文字起こしを標準出力へ返します。BOTコマンドは質問文を標準入力から受け取り、回答だけを標準出力へ返します。

例は次のとおりです。

```sh
export GROKTALK_STT_COMMAND='["whisper-cli", "-l", "ja"]'
export GROKTALK_BOT_COMMAND='["my-grokbot-adapter"]'
```

コマンドのタイムアウトは `GROKTALK_STT_TIMEOUT`、`GROKTALK_BOT_TIMEOUT`、`GROKTALK_TTS_TIMEOUT` で秒単位に指定できます。値は有限の正数にしてください。トークンやキーをコマンド引数、シェル履歴、リポジトリへ書かないでください。

## テストと秘密検査

```sh
uv run --python 3.10 pytest -q
bash scripts/check_pii.sh
```

コミット前に gitleaks のステージ済み検査も実行します。個人語は `.pii-denylist` に1行ずつ書きます。このファイルは gitignore 対象です。

## macOS の launchd

配置と削除の手順は [launchd 雛形の使い方](deploy/macos/README.md) を参照してください。

## 実機検証

実機試験の手順は [ROADMAPの実機検証手順](docs/ROADMAP.md#実機検証の手順) を参照してください。キャプチャや録音には会話や映像が含まれる場合があります。短いテスト音声を使い、キャプチャと録音をリポジトリへ追加しないでください。無線機の法令適合性と第三者ライセンスを確認してください。

## ライセンス

自作部分はMIT Licenseです。外部ツールと設計参照の条件は [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) を確認してください。
