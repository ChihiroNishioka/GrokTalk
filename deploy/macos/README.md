# macOS の launchd 雛形

実機未検証です。スクリプトはリポジトリのルートから実行します。

```sh
deploy/macos/install.sh --dry-run
deploy/macos/status.sh
deploy/macos/uninstall.sh --dry-run
```

Mac mini で `--apply` を実行するには持ち主の承認が必要です。承認後は `install.sh --apply` でユーザーの LaunchAgents に配置し、`uninstall.sh --apply` で登録、plist、ログを削除します。登録と解除を省いてファイルだけを更新するには `--no-launchctl` を付けます。macOS で登録状態を問い合わせるには `status.sh --apply` を使います。問い合わせていないときの `launchd` は `unknown` です。`not loaded` は `launchctl print` を実行して登録が無かったときだけ出します。

設定が必要になったら、持ち主が `$HOME/Library/Application Support/GrokTalk/agent.env` に `KEY=VALUE` 形式で置きます。所有者を実行ユーザー、モードを `0600` にします。起動スクリプトは権限を確認し、固定メッセージを1行出して終了します。設定ディレクトリも削除するには、承認後に `uninstall.sh --apply --purge` を使います。

将来のローカル管理用に TCP `18731` を予約します。bind 先は `127.0.0.1` のみです。この雛形の範囲は plist の配置、削除、状態表示です。待ち受け、外部公開、親機通信、デーモン起動は別 Issue で扱います。

`uninstall.sh --apply` のあと、install が作った空の `Library/LaunchAgents/` とその親の空の `Library/` は残ることがあります。ログディレクトリの親（`$HOME/Library/Logs`）は、install が作ったときだけ空なら削除します。macOS 実機の bash 3.2 での動作は未確認です。
