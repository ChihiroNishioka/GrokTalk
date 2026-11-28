# 第三者ソフトウェアと設計参照

## yama4936/video-transceiver

ライセンスなし。コードの取り込みなし。通信に関する観測事実の参照のみです。作者自身が推定プロトコルと記しており、内容はすべて未検証です。

- URL: https://github.com/yama4936/video-transceiver
- 参照日: 2026-11-29

## GrokWatch

同一オーナーのMITライセンスプロジェクトです。契約と構成を設計参照にしました。コードはコピーせず、GrokTalk向けに書き直しています。GrokTalkからGrokWatchへの依存はありません。

## whisper.cpp

MIT License。外部コマンドとして利用できます。バイナリとモデルは同梱しません。

## macOS `say`

macOSのOS機能です。GrokTalkには同梱しません。

## tshark / Wireshark

GPL-2.0-or-later。外部コマンドとして利用できます。同梱しません。

## pytest

MIT License。開発用依存です。

## 開発・CI用ツール

`uv` 0.13.9 はApache-2.0またはMITです。`hatchling` はMITです。どちらも開発環境とパッケージ作成に使います。

`gitleaks` 8.30.1 はMITです。秘密検査に使います。GitHub Actionsの `checkout` はMITです。GitHub ActionsはCIを実行するサービスです。これらを実行バイナリとして同梱しません。

CIはGitHub ActionsをコミットSHAで固定し、gitleaksのリリースアーカイブをSHA-256で確認します。設定方法はGrokWatchのCI設定を参考にしました。GrokTalkは独自のSHAとチェックサムを指定します。
