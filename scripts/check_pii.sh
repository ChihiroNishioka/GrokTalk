#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C

if (( $# > 1 )); then
    exit 2
fi

if (( $# == 1 )); then
    root=$(cd "$1" 2>/dev/null && pwd) || exit 2
else
    root=$(git rev-parse --show-toplevel 2>/dev/null) || exit 2
fi

file_list=$(mktemp) || exit 2
content=$(mktemp) || { rm -f "$file_list"; exit 2; }
matches=$(mktemp) || { rm -f "$file_list" "$content"; exit 2; }
boundaries=$(mktemp) || { rm -f "$file_list" "$content" "$matches"; exit 2; }
path_content=$(mktemp) || { rm -f "$file_list" "$content" "$matches" "$boundaries"; exit 2; }
denylist_copy=$(mktemp) || { rm -f "$file_list" "$content" "$matches" "$boundaries" "$path_content"; exit 2; }
trap 'rm -f "$file_list" "$content" "$matches" "$boundaries" "$path_content" "$denylist_copy"' EXIT

git -C "$root" ls-files -z > "$file_list" 2>/dev/null || exit 2
denylist="$root/.pii-denylist"
if [[ -e $denylist ]]; then
    [[ -r $denylist ]] || exit 2
    cat -- "$denylist" > "$denylist_copy" || exit 2
fi

found=0
ipv4_octet='(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[0-9]{1,2})'
ipv4="${ipv4_octet}(\.${ipv4_octet}){3}"
mac_address='([a-f0-9]{2}[:-]){5}[a-f0-9]{2}'
hostname='[[:alnum:]-]+\.local|[[:alnum:]-]+\.ts\.net'
webhook='hooks\.slack\.com|discord(app)?\.com/api/webhooks|https?://[^/[:space:]]+/[^[:space:]]*(webhook|hook)'
email='[[:alnum:].!#$%&*+/=?^_`{|}~-]+@[[:alnum:]-]+(\.[[:alnum:]-]+)*\.[a-z]{2,}'
phone='0[0-9]{1,4}-[0-9]{1,4}-[0-9]{4}|0[789]0[0-9]{8}|\+81([ -]?[0-9]){9,10}'
private_key_start='-----BEGIN '
private_key_end='PRIVATE KEY-----'
key_pattern="xai-[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|${private_key_start}.*${private_key_end}"

is_allowed() {
    local rule=$1 value first second third fourth
    value=$(printf '%s' "$2" | tr '[:upper:]' '[:lower:]') || exit 2
    case "$rule" in
        C1)
            [[ $value =~ ^00:00:5e:00:53:[0-9a-f]{2}$ || $value == 00:00:00:00:00:00 || $value == ff:ff:ff:ff:ff:ff ]]
            ;;
        C2)
            [[ $value == 127.0.0.1 || $value == 0.0.0.0 ]] && return 0
            IFS=. read -r first second third fourth <<< "$value"
            if [[ $first == 192 && $second == 0 && $third == 2 ]] ||
                [[ $first == 198 && $second == 51 && $third == 100 ]] ||
                [[ $first == 203 && $second == 0 && $third == 113 ]]; then
                return 0
            fi
            return 1
            ;;
        C3)
            [[ $value == example.local ]]
            ;;
        C4)
            [[ $value =~ ^https?://(localhost|[^/]+\.example\.(com|org|net)|[^/]+\.(test|invalid))([/:]|$) ]]
            ;;
        C5)
            [[ $value =~ @example\.(com|org|net)$ || $value =~ ^[^@]+@users\.noreply\.github\.com$ || $value == noreply@anthropic.com ]]
            ;;
        C6)
            [[ $value == 090-0000-0000 || $value == 080-0000-0000 || $value == 070-0000-0000 ]]
            ;;
        *) return 1 ;;
    esac
}

scan_rule() {
    local source_file=$1 display_path=$2 rule=$3 expression=$4
    local result line value key status boundary_result boundary_line boundary_found escaped_value last_key=
    if grep -aEino -e "$expression" -- "$source_file" > "$matches" 2>/dev/null; then
        while IFS= read -r result; do
            line=${result%%:*}
            value=${result#*:}
            is_allowed "$rule" "$value" && continue
            if [[ $rule == C2 ]]; then
                escaped_value=${value//./\\.}
                if grep -aEn -e "(^|[^[:alnum:]_.])${escaped_value}($|[^[:alnum:]_.])" -- "$source_file" > "$boundaries" 2>/dev/null; then
                    boundary_found=0
                    while IFS=: read -r boundary_line _; do
                        [[ $boundary_line == "$line" ]] && boundary_found=1
                    done < "$boundaries"
                    [[ $boundary_found == 1 ]] || continue
                else
                    status=$?
                    (( status == 1 )) && continue
                    exit 2
                fi
            fi
            key="$line:$rule"
            [[ $key == "$last_key" ]] && continue
            last_key=$key
            printf '%s:%s:%s\n' "$display_path" "$line" "$rule"
            found=1
        done < "$matches"
    else
        status=$?
        (( status == 1 )) || exit 2
    fi
}

while IFS= read -r -d '' path; do
    display_path=$path
    lower_path=$(printf '%s' "$path" | tr '[:upper:]' '[:lower:]') || exit 2
    case "$lower_path" in
        .env|.env.*|*.pcap|*.pcapng|*.cap|*.wav|*.aiff|*.m4a|*.mp3|captures/*|recordings/*)
            [[ $lower_path == .env.example ]] || { printf '%s:0:F1\n' "$display_path"; found=1; }
            ;;
    esac

    printf '%s\n' "$path" > "$path_content" || exit 2
    scan_rule "$path_content" "$display_path" C1 "$mac_address"
    scan_rule "$path_content" "$display_path" C2 "$ipv4"
    scan_rule "$path_content" "$display_path" C3 "$hostname"
    scan_rule "$path_content" "$display_path" C4 "$webhook"
    scan_rule "$path_content" "$display_path" C5 "$email"
    scan_rule "$path_content" "$display_path" C6 "$phone"
    scan_rule "$path_content" "$display_path" C7 "$key_pattern"

    git -C "$root" show ":0:$path" > "$content" 2>/dev/null || exit 2
    scan_rule "$content" "$display_path" C1 "$mac_address"
    scan_rule "$content" "$display_path" C2 "$ipv4"
    scan_rule "$content" "$display_path" C3 "$hostname"
    scan_rule "$content" "$display_path" C4 "$webhook"
    scan_rule "$content" "$display_path" C5 "$email"
    scan_rule "$content" "$display_path" C6 "$phone"
    scan_rule "$content" "$display_path" C7 "$key_pattern"

    if [[ -s $denylist_copy && $path != .pii-denylist ]]; then
        while IFS= read -r term || [[ -n $term ]]; do
            [[ -n $term ]] || continue
            if grep -aFn -e "$term" -- "$content" > "$matches" 2>/dev/null; then
                while IFS=: read -r line _; do
                    printf '%s:%s:D\n' "$display_path" "$line"
                    found=1
                done < "$matches"
            else
                status=$?
                (( status == 1 )) || exit 2
            fi
        done < "$denylist_copy"
    fi
done < "$file_list"

exit "$found"
