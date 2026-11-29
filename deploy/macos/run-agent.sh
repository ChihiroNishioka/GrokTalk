#!/bin/bash
set -eu
export LC_ALL=C
exec 3>&2 2>/dev/null

invalid_config() {
    printf '%s\n' 'agent.env の所有者または権限が無効です。' >&3
    exit 78
}

valid_path='^/[A-Za-z0-9 ._/-]*$'
if [[ ! ${HOME:-} =~ $valid_path || ! -d $HOME ]]; then
    printf '%s\n' '配置先が無効です。' >&3
    exit 2
fi

config=$HOME/Library/Application\ Support/GrokTalk/agent.env
if [[ -e $config || -L $config ]]; then
    [[ -f $config && ! -L $config && -O $config ]] || invalid_config
    mode=$(stat -c '%a' "$config" || stat -f '%Lp' "$config") || invalid_config
    [[ $mode == 600 ]] || invalid_config
fi

printf '%s\n' 'groktalk agent: not implemented (P4-3 scaffold)' >&3
