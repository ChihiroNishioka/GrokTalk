# テスト報告

## 実行記録

実行日: 2026-11-29（JST）。

| コマンド | 結果 |
|---|---|
| `uv sync --locked --python 3.10`、`uv run --python 3.10 python --version` | exit 0、Python 3.10.22 |
| `uv run --python 3.10 pytest -q` | exit 0、76 passed、skip 0（P4-2） |
| `uv sync --locked --python 3.13`、`uv run --python 3.13 python --version` | exit 0、Python 3.13.5 |
| `uv run --python 3.13 pytest -q` | exit 0、76 passed、skip 0（P4-2） |
| `bash scripts/check_pii.sh` | exit 0。検査用Git indexの追跡blobとパスを検査しました。 |
| `gitleaks dir . --config .gitleaks.toml --redact` | exit 0、`git ls-files` のindex内容だけを一時ディレクトリに置いて実行、no leaks found。 |
| `gitleaks git --config .gitleaks.toml --pre-commit --staged --redact` | exit 0、0 commits scanned、no leaks found。 |
| `python3 groktalk.py conversation "$tmp/input.wav" --mock` | exit 0。一時WAVを入力し、固定応答を出力。 |
| `uv run groktalk conversation "$tmp/input.wav" --mock --output "$tmp/reply.wav"` | exit 0。有効な16kHz・モノラル・16bitの無音WAVを生成。 |
| `grep -rn GrokWatch src/ scripts/` | exit 1、一致なし。 |
| `git ls-files` の `*.pcap*`・音声・`.env`確認 | 0件。 |
| PyYAML構文解析、`actionlint` 1.7.12 | 両workflowとも成功。 |

G15の前後比較: GrokWatchのHEADは両方 `4c9ae60d21d8b578e34812260982f3c7c3f85655`。前後の `git status --porcelain` のSHA-256は両方 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`。

CI: 未実行（repo 未作成）。`.git` が読み取り専用のため、元のステージ済みindexは変更していません。検査用indexとobject storeを `/tmp` に作り、そこへ `git add -A` してステージ検査しました。

再確認（同じ日、最初のコミット前）: `uv run --python 3.10 pytest -q` と `uv run --python 3.13 pytest -q` は各48 passed、skip 0。`bash scripts/check_pii.sh` は exit 0。`gitleaks git --pre-commit --staged` と、追跡ファイルだけを展開した一時ディレクトリでの `gitleaks dir` は no leaks found。作業ツリー直下の `gitleaks dir .` は `.venv` を走査して検出するため使わない。`.gitignore` に `.venv/`、`__pycache__/`、`.pytest_cache/`、`*.pyc` を入れた。

### P4-3 の実行記録

2026-11-29 に Linux で実行しました。Mac mini での実行は未です。

| コマンド | 結果 |
|---|---|
| `uv run --python 3.10 pytest -q` | exit 0、66 passed、skip 0 |
| `uv run --python 3.13 pytest -q` | exit 0、66 passed、skip 0 |

## 完成条件

| 完成条件 | 実装済み | テスト済み | 実機検証済み |
|---|---|---|---|
| リポジトリ | 済 | 済 | 未 |
| モック会話 | 済 | 済 | 未 |
| 外部コマンド | 済 | 済 | 未 |
| 実機接続 | 一部 | 一部 | 未 |
| 音声受信 | 未 | 未 | 未 |
| 音声返送 | 一部 | 一部 | 未 |
| 一往復 | 未 | 未 | 未 |

実機検証はすべて未です。

## P4-2 ログ

| 項目 | 実装済み | テスト済み | 実機検証済み |
|---|---|---|---|
| 本文を出さないログ | 済 | 済 | 未 |
| ローテーション | 済 | 済 | 未 |
| ログ先（macOS） | 済 | 済 | 未 |
| CLI・パイプライン接続 | 済 | 済 | 未 |

macOS では既定で `~/Library/Logs/GrokTalk/groktalk.log` に書きます。
`GROKTALK_LOG_DIR` に絶対パスを指定すると保存先が変わります。空文字で無効にできます。
相対パスや書き込み失敗では、stderr に固定文を一度出して会話を続けます。macOS 以外では未設定時のファイルログは無効です。

ログには処理結果、文字数、バイト数、処理時間を記録します。会話本文、引数、外部コマンドの出力、例外メッセージは記録しません。
ファイルは約 1 MiB でローテーションし、直近の 5 世代を保存します。
macOS の保存先は `platform="darwin"` を渡す自動テストで確認します。実機の `~/Library/Logs` への書き込みは未検証です。

## P4-3 launchd 雛形

| 項目 | 実装済み | テスト済み | 実機検証済み |
|---|---|---|---|
| plist テンプレート | 済 | 済 | 未 |
| install/uninstall/status | 済 | 済 | 未 |
| launchctl 呼び出し | 済 | 済（代替コマンド） | 未 |
| ポート予約 | 済 | 済 | 未 |

Mac mini での実行は未です。

レビュー指摘への対応: 未照会の launchd 状態は `unknown` と表示する。uninstall 後に空の `Library/LaunchAgents/` とその親が残ることがある。bash 3.2 の実機動作は未確認。check_pii と gitleaks のステージ検査は検出なし（手元）。

#16 を main へ入れたあと、このブランチへ main をマージした（2026-11-29 JST）。衝突は TEST_REPORT と test_docs.py。両方の節と検査を残した。`uv run --python 3.10 pytest -q` と 3.13 は各 94 passed、skip 0。

## P3-2 Bot アダプタ

| 対象 | 実装済み | テスト済み | 実機検証済み |
|---|---|---|---|
| モックとコマンドアダプタ | 済 | 済 | 未 |
| 実 GrokBot 接続 | 未 | 未 | 未 |

標準出力は 65536 バイトを超えた時点で受信を打ち切る。コマンドの argv は、監督の起動引数や状態パイプに含めず、制御パイプで渡す。公開例外の固定文と連鎖、ログの目印検査は従来どおり実行する。

中断時に保証する範囲は監督と同じプロセスグループ。監督は自分のグループにシグナルを送り、親が先に終了して回収されたあとも孫を止める。GrokTalk 自身はシグナルを送らないため、個別 PID の使い回しで誤送信する経路がない。テストでは timeout、cancel、too_long、無関係な別セッションの生存、監督の回収を確認する。

既知の制限として、保証しない範囲には別グループや別セッションへ移ったコマンドとその子孫の停止が含まれる。標準出力を握った子孫が残っても呼び出しは timeout または cancel で戻る。正常完了後の背景プロセスは残る。応答しない監督の回収は期限内に試みる。

コマンドの終了と stdout の EOF のあと、stdin を閉じる前に書き込みスレッドを待つ。全量送信と `EPIPE` は許容する。送信未完了やその他の書き込み失敗は `failed` となる。中断時は元のエラーコードを返す。書き込みスレッドの `join()` と監督の `wait()` は1秒の締め切りを共有する。

案 (f) と W の自動検証では `uv run --python 3.10 pytest -q` と `uv run --python 3.13 pytest -q` が各191件成功し、skip は0件。検証環境は Linux。

実装コミット `61d1849` の GitHub Actions は、[テスト](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46243104960) と [秘密と個人情報の検査](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46243104900) が成功した。同じコミットの pull_request も [テスト](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46243109489) と [秘密と個人情報の検査](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46243109501) が成功した。実 GrokBot 接続と Mac mini の実機検証は未。
