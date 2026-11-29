#!/bin/bash
set -eu
export LC_ALL=C
exec 3>&2 2>/dev/null

fail() {
    printf '%s\n' 'GrokTalk の削除に失敗しました。' >&3
    exit 1
}

invalid_input() {
    printf '%s\n' '引数または配置先が無効です。' >&3
    exit 2
}

apply=false
dry_run=false
use_launchctl=true
purge=false
for option in "$@"; do
    case "$option" in
        --dry-run) dry_run=true ;;
        --apply) apply=true ;;
        --no-launchctl) use_launchctl=false ;;
        --purge) purge=true ;;
        -h) printf '%s\n' '使い方: uninstall.sh [--dry-run | --apply] [--no-launchctl] [--purge]'; exit 0 ;;
        *) invalid_input ;;
    esac
done

valid_path='^/[A-Za-z0-9 ._/-]*$'
[[ ${HOME:-} =~ $valid_path && -d $HOME ]] || invalid_input

label=com.groktalk.agent
library=$HOME/Library
agents_dir=$library/LaunchAgents
logs_parent=$library/Logs
support_dir=$library/Application\ Support
log_dir=$logs_parent/GrokTalk
config_dir=$support_dir/GrokTalk
plist=$agents_dir/$label.plist

if "$dry_run" || ! "$apply"; then
    printf '削除予定: %s\n削除予定: %s\n' "$plist" "$log_dir"
    if "$purge"; then
        printf '削除予定: %s\n' "$config_dir"
    fi
    exit 0
fi

[[ -w $HOME && ! -L $library && ! -L $agents_dir && ! -L $logs_parent ]] || fail
if "$purge" && [[ -L $support_dir ]]; then
    fail
fi

system=$(uname -s) || fail
if [[ $system != Darwin ]]; then
    printf '%s\n' 'launchctl: skipped (not Darwin)'
elif "$use_launchctl"; then
    command -v launchctl >/dev/null || fail
    uid=$(id -u) || fail
    bootout=(launchctl bootout "gui/$uid/$label")
    if ! "${bootout[@]}" >/dev/null; then
        query=(launchctl print "gui/$uid/$label")
        if "${query[@]}" >/dev/null; then
            fail
        fi
    fi
fi

if [[ ! -e $plist && ! -L $plist && ! -e $log_dir && ! -L $log_dir ]] &&
    { ! "$purge" || [[ ! -e $config_dir && ! -L $config_dir ]]; }; then
    printf '%s\n' 'nothing to remove'
    exit 0
fi

remove_logs_parent=false
if [[ ! -L $log_dir && -f $log_dir/.created-logs-parent ]]; then
    remove_logs_parent=true
fi
rm -f -- "$plist" || fail
rm -rf -- "$log_dir" || fail
if "$remove_logs_parent"; then
    rmdir -- "$logs_parent" || :
fi
if "$purge"; then
    rm -rf -- "$config_dir" || fail
fi
