# テスト報告

## 実行記録

実行日: 2026-11-29（JST）。

| コマンド | 結果 |
|---|---|
| `uv sync --locked --python 3.10`、`uv run --python 3.10 python --version` | exit 0、Python 3.10.22 |
| `uv run --python 3.10 pytest -q` | exit 0、48 passed、skip 0 |
| `uv sync --locked --python 3.13`、`uv run --python 3.13 python --version` | exit 0、Python 3.13.5 |
| `uv run --python 3.13 pytest -q` | exit 0、48 passed、skip 0 |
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

## P4-3 launchd 雛形

| 項目 | 実装済み | テスト済み | 実機検証済み |
|---|---|---|---|
| plist テンプレート | 済 | 済 | 未 |
| install/uninstall/status | 済 | 済 | 未 |
| launchctl 呼び出し | 済 | 済（代替コマンド） | 未 |
| ポート予約 | 済 | 済 | 未 |

Mac mini での実行は未です。

レビュー指摘への対応: 未照会の launchd 状態は `unknown` と表示する。uninstall 後に空の `Library/LaunchAgents/` とその親が残ることがある。bash 3.2 の実機動作は未確認。check_pii と gitleaks のステージ検査は検出なし（手元）。
