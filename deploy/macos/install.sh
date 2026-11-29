#!/bin/bash
set -eu
export LC_ALL=C
exec 3>&2 2>/dev/null

fail() {
    printf '%s\n' 'GrokTalk の配置に失敗しました。' >&3
    exit 1
}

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
        -h) printf '%s\n' '使い方: install.sh [--dry-run | --apply] [--no-launchctl]'; exit 0 ;;
        *) invalid_input ;;
    esac
done

valid_path='^/[A-Za-z0-9 ._/-]*$'
[[ ${HOME:-} =~ $valid_path && -d $HOME ]] || invalid_input
script_dir=${BASH_SOURCE[0]%/*}
[[ $script_dir != "${BASH_SOURCE[0]}" ]] || script_dir=.
repo_dir=$(CDPATH= cd -P -- "$script_dir/../.." && pwd -P) || fail
[[ $repo_dir =~ $valid_path ]] || invalid_input

label=com.groktalk.agent
library=$HOME/Library
agents_dir=$library/LaunchAgents
logs_parent=$library/Logs
log_dir=$logs_parent/GrokTalk
plist=$agents_dir/$label.plist

if "$dry_run" || ! "$apply"; then
    printf '配置予定: %s\nログディレクトリ: %s\nlaunchctl: 実行しません\n' "$plist" "$log_dir"
    exit 0
fi

[[ -w $HOME && ! -L $library && ! -L $agents_dir && ! -L $logs_parent && ! -L $log_dir && ! -d $plist ]] || fail
system=$(uname -s) || fail
template=$(< "$repo_dir/deploy/macos/$label.plist.in") || fail
[[ -n $template ]] || fail

xml=
while [[ $template == *__* ]]; do
    xml+=${template%%__*}
    template=${template#*__}
    [[ $template == *__* ]] || fail
    case ${template%%__*} in
        LABEL) xml+=$label ;;
        REPO_DIR) xml+=$repo_dir ;;
        LOG_DIR) xml+=$log_dir ;;
        LOCAL_PORT) xml+=18731 ;;
        BIND_HOST) xml+=127.0.0.1 ;;
        *) fail ;;
    esac
    template=${template#*__}
done
xml+=$template

temp_plist=
cleanup() {
    if [[ -n $temp_plist ]]; then
        rm -f -- "$temp_plist"
    fi
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

mkdir -p -- "$agents_dir" || fail
created_logs_parent=false
if [[ ! -d $logs_parent ]]; then
    if mkdir -- "$logs_parent"; then
        created_logs_parent=true
    else
        [[ -d $logs_parent ]] || fail
    fi
fi
mkdir -p -- "$log_dir" || fail
chmod 0700 "$log_dir" || fail
# この配置で作った親ディレクトリだけを、削除時に空なら取り除く。
if "$created_logs_parent"; then
    : > "$log_dir/.created-logs-parent" || fail
fi

temp_plist=$(mktemp "$agents_dir/.$label.XXXXXXXX") || fail
printf '%s\n' "$xml" > "$temp_plist" || fail
chmod 0644 "$temp_plist" || fail
mv -f -- "$temp_plist" "$plist" || fail
temp_plist=

if [[ $system != Darwin ]]; then
    printf '%s\n' 'launchctl: skipped (not Darwin)'
elif "$use_launchctl"; then
    command -v launchctl >/dev/null || fail
    uid=$(id -u) || fail
    bootout=(launchctl bootout "gui/$uid/$label")
    bootstrap=(launchctl bootstrap "gui/$uid" "$plist")
    "${bootout[@]}" >/dev/null || :
    "${bootstrap[@]}" >/dev/null || fail
fi
