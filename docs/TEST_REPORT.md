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

実行日: 2026-11-29（JST）。main（#16・#17）をこのブランチへマージし、レビュー指摘を直した。 `uv run --python 3.10 pytest -q` と 3.13 は各 130 passed、skip 0。EOF 後の wait を直したあと、各 132 passed、skip 0。終了処理と受信の追加修正のあと、各 133 passed、skip 0。

標準出力の上限 65536 バイトは、受信中に超えた時点で打ち切る。`command_end` ログの `kind` 引数は維持する。

GrokBot 側は変更していない。実 GrokBot 接続と Mac mini での実機検証は未。EOF 修正後の手元確認: `bash scripts/check_pii.sh` は exit 0。ステージ済み gitleaks は no leaks found。

stdout を閉じて動き続けるコマンドでも timeout と cancel が効く。中断時に `run_command()` が保証する範囲は、直接の子が未回収であると確認できた場合に、自分が作ったプロセスグループへの `killpg(SIGKILL)` を試みること。送信に失敗したときは、子がまだ未回収であることを再確認して `os.kill(SIGKILL)` を試みる。シグナルの送信後に `wait()` で直接の子を回収する。個別 PID の追跡を廃止したため、追跡した番号の使い回しによる誤送信は対象外。

保証しない範囲は、別グループや別セッションへ移った孫の停止。親が先に終了した場合も、元のグループ外にいる孫は残り得る。これは既知の制限で、その孫が stdout を保持していても呼び出しは timeout で戻る。直接の子が回収されたあとも、バックグラウンドプロセスは残り得る。

標準入力を閉じてから、書き込みスレッドの終了を `join()` で待つ。`join()` の直前に設定した1秒の締め切りを `wait()` と共有する。子が stdin を読まずに閉じた場合の `BrokenPipeError` と `EPIPE` は許容する。`EBADF` や `ECONNRESET` が発生した場合や、`join()` 後も書き込みスレッドが生きている場合は `failed` になる。中断時は元のエラーコードを返す。

再設計後、`uv run --python 3.10 pytest -q` と `uv run --python 3.13 pytest -q` は各182件成功、skip 0。レビュー指摘の修正後は各184件成功、skip 0。例外連鎖とログ、終了処理の障害、UTF-8 と改行、親の終了後に標準出力を保持する孫を確認した。実機検証は未。

再設計後の手元確認: `bash scripts/check_pii.sh` は exit 0。ステージ済み gitleaks は no leaks found。実装コミット `4407b7d` の GitHub Actions は、[テスト](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46222930873) と [秘密と個人情報の検査](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46222930861) が成功した。

終了処理の対象をプロセスグループに絞ったあと、`uv run --python 3.10 pytest -q` と `uv run --python 3.13 pytest -q` は各185件成功、skip 0。同じグループの孫の停止と別セッションの孫の生存、直接の子へのフォールバック、回収待ちに渡す残時間、標準入力の書き込み結果を確認した。実機検証は未。

未回収の確認を入れてから合図を送る形にしたあと、`uv run --python 3.10 pytest -q` と `uv run --python 3.13 pytest -q` は各199件成功、skip 0。回収済みの子には合図を送らないこと、join と wait が1秒の締め切りを共有すること、EPIPE 以外の書き込み失敗と join 後のスレッド生存が failed になることを確認した。実機検証は未。

実装コミット `d18cce4` の GitHub Actions は、[テスト](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46226474451) と [秘密と個人情報の検査](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46226474426) が成功した。同じコミットの pull_request も [テスト](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46226478443) と [秘密と個人情報の検査](https://github.com/ChihiroNishioka/GrokTalk/actions/runs/46226478431) が成功した。
