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

## Bot アダプタ

### GrokTalk 内の Bot プロトコル

| メソッド | 契約 |
|---|---|
| `ask(text)` | 前後の空白を除いた空でない `BotReply` を返します。失敗時は固定文と `code` を持つ `BotError` を送出します。 |
| `health()` | `BotHealth(ok, reason)` を返します。理由は `ready`、`not_configured`、`not_executable`、`unhealthy` のいずれかです。外部コマンドの起動や例外の送出はありません。 |
| `cancel()` | 進行中の要求の取り消しを指示します。繰り返し呼べます。待機中の要求がなければ無操作です。 |

会話パイプラインは `ask()` を呼びます。`MockBot` は固定応答やエラーを再現でき、呼び出し回数を数えます。`CommandBot` は `GROKTALK_BOT_COMMAND` の JSON 配列を引数に使い、質問を UTF-8 と改行で標準入力に渡します。標準出力が 65536 バイトを超えた時点で受信を打ち切り、`too_long` とします。標準エラーは破棄します。`GROKTALK_BOT_TIMEOUT` の既定値は 120 秒です。コマンドはシェルを介さず監督プロセスと同じグループで起動します。タイムアウト、取り消し、出力上限による中断時に監督が自分のグループを止めます。別セッションへ移ったプロセスは残ります。GrokBot との互換性は未確認です。

### 将来の webhook

GrokTalk 側の契約案です。GrokBot 側の形式は未確認です。GrokWatch からは要求ごとに応答を照合する考え方を参考にします。

| 方向 | フィールド |
|---|---|
| 要求（GrokTalk → GrokBot） | `request_id: str`、`reply_token: str`、`text: str`、`timeout_s: number` |
| 応答（GrokBot → GrokTalk） | `reply_token: str`、`status`（`ok` または `error`）、`text: str` |

`reply_token` は要求ごとに `secrets.token_urlsafe(16)` 以上の強度で生成します。`hmac.compare_digest` で照合し、有効な応答を一度受理した時点か `timeout_s` の経過時点で無効にします。照合できない応答と期限切れの応答は破棄します。トークンはログ、エラー文、報告に出しません。

待ち受けは `127.0.0.1` に限定する案で、ポートは未定です。`8765`、`8767`、`8443`、P4-3 の予約ポート `18731`、ラベル `com.grokwatch.*` は使いません。接続先の表記には `<webhook-url>` を使います。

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

## 外部コマンドの境界

`run_command()` は、シェルを介さず外部コマンドを別のプロセスグループで実行します。失敗は固定文の `CommandError` に変換します。`CommandBot.ask()` は要求の開始から解除までの失敗を固定文の `BotError` に変換します。どちらも、内部例外を連鎖に含めず、argv や入出力をエラー文やログに記録しません。

文字列入力では出力を UTF-8 として読み、CRLF と単独の CR を LF に変換します。バイト列入力では受信したバイト列を返します。Bot はバイト列で受け取り、応答を UTF-8 として読み取ったあとに改行を変換します。`command_end` は処理結果とバイト数を記録します。中断時の出力サイズは受信済みの生バイト数です。

### 終了処理

GrokTalk は新しいセッションで監督プロセスを起動します。argv と締め切りは長さ付き JSON で制御パイプへ渡し、状態パイプには起動結果とコマンドの終了コードだけを流します。GrokTalk 自身はシグナルを送りません。

中断時は制御パイプを閉じます。監督は EOF、自身の締め切り、または内部例外を検出すると、`os.kill(0, SIGKILL)` で自分のプロセスグループを止めます。監督自身が生存しているグループが宛先になるため、個別 PID の使い回しによる誤送信を避けられます。保証する範囲は、監督と同じグループにいるプロセスです。親が先に終了して回収されたあとも、同じグループの孫を止めます。

既知の制限として、保証しない範囲には別グループや別セッションへ移ったコマンドとその子孫の停止が含まれます。子孫が標準出力を保持していても、呼び出しは timeout または cancel で戻ります。正常完了時に標準出力を閉じて残った背景プロセスはそのまま動き続けます。応答しない監督の回収は期限内に試みます。

コマンドの終了と標準出力の EOF がそろったら、パイプを閉じる前に標準入力の書き込みスレッドを `join()` で待ちます。全量を書けた場合と、子が入力を読まずパイプを閉じて `BrokenPipeError` または `EPIPE` が出た場合だけ完了を通知します。書き込み中の中断、その他の書き込み例外、期限までにスレッドが終わらない場合は `failed` です。中断が先に決まった場合は制御パイプ、入出力パイプの順に閉じ、元のエラーコードを返します。`join()` と監督の `wait()` は終了処理の1秒の締め切りを共有します。
