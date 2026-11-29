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

会話パイプラインは `ask()` を呼びます。`MockBot` は固定応答やエラーを再現でき、呼び出し回数を数えます。`CommandBot` は `GROKTALK_BOT_COMMAND` の JSON 配列を引数に使い、質問を UTF-8 と改行で標準入力に渡します。標準出力が 65536 バイトを超えた時点で受信を打ち切り、`too_long` とします。標準エラーは破棄します。`GROKTALK_BOT_TIMEOUT` の既定値は 120 秒です。コマンドはシェルを介さず新しいセッションで起動し、タイムアウトと取り消しではプロセスグループを終了します。GrokBot との互換性は未確認です。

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

中断時に `run_command()` が保証する範囲は、直接の子が未回収であると確認できた場合に、自分が作ったプロセスグループへの `killpg(SIGKILL)` を試みることです。`waitid(WEXITED | WNOHANG | WNOWAIT)` で確認し、シグナルの送信後に直接の子を `wait()` で回収します。グループへの送信に失敗した場合は、子がまだ未回収であることを再確認して `os.kill(SIGKILL)` を試みます。`waitid()` が利用できない環境では `poll()` を使います。個別 PID の追跡を廃止したため、追跡した番号の使い回しによる誤送信は対象外です。

保証しない範囲には、別グループや別セッションへ移った孫の停止が含まれます。親の生存中でも、親が先に終了した場合でも、元のグループ外にいる孫は残ることが既知の制限です。孫が標準出力を保持していても、呼び出しは timeout で戻ります。子が終了コードを返して回収された場合にも、バックグラウンドプロセスは残り得ます。

結果を決める前に標準入力を閉じ、書き込みスレッドの終了を `join()` で待ちます。`join()` の直前に設定した1秒の締め切りを `wait()` と共有します。子が入力を読まずにパイプを閉じた場合の `BrokenPipeError` と `EPIPE` は許容し、子の終了コードと出力を使います。他の書き込み例外が発生した場合や、`join()` 後も書き込みスレッドが生きている場合は `failed` とします。中断時は元のエラーコードを返します。
