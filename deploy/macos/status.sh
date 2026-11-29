#!/bin/bash
set -eu
export LC_ALL=C
exec 3>&2 2>/dev/null

invalid_input() {
    printf '%s\n' '引数または配置先が無効です。' >&3
    exit 2
}

apply=false
dry_run=false
use_launchctl=true
for option in "$@"; do
    case "$option" in
        --dry-run) dry_run=true ;;
        --apply) apply=true ;;
        --no-launchctl) use_launchctl=false ;;
        -h) printf '%s\n' '使い方: status.sh [--dry-run | --apply] [--no-launchctl]'; exit 0 ;;
        *) invalid_input ;;
    esac
done

valid_path='^/[A-Za-z0-9 ._/-]*$'
[[ ${HOME:-} =~ $valid_path && -d $HOME ]] || invalid_input

label=com.groktalk.agent
library=$HOME/Library
plist=absent
logs=absent
config=absent
[[ ! -f $library/LaunchAgents/$label.plist ]] || plist=present
[[ ! -d $library/Logs/GrokTalk ]] || logs=present
[[ ! -f $library/Application\ Support/GrokTalk/agent.env ]] || config=present

launchd='unknown'
if ! system=$(uname -s); then
    printf '%s\n' 'OS の確認に失敗しました。' >&3
    exit 1
fi
if [[ $system != Darwin ]]; then
    launchd='unknown (not Darwin)'
elif "$apply" && ! "$dry_run" && "$use_launchctl"; then
    if ! uid=$(id -u); then
        printf '%s\n' 'ユーザー ID の確認に失敗しました。' >&3
        exit 1
    fi
    query=(launchctl print "gui/$uid/$label")
    if "${query[@]}" >/dev/null; then
        launchd=loaded
    else
        launchd='not loaded'
    fi
fi

printf 'plist: %s\nlogs: %s\nconfig: %s\nlaunchd: %s\n' "$plist" "$logs" "$config" "$launchd"
[[ $plist == present ]]
