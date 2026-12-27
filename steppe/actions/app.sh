#!/bin/bash
# Your apps by what they're for, from [apps] in ~/.config/steppe/me/me.toml (Super+Z, Super+E, Super+M).
#   steppe app browser|files|music [ARGS]   open it; one that isn't set falls back to the system's default
#   steppe app show PATH…                   show files in the file manager, selected where it can do that
. "$(dirname "$(readlink -f "$0")")/../lib/steppelib.sh"   # me
kind=$1 missing=""; shift
case "$kind" in
browser|music) read -ra app <<<"$(me apps "$kind" "")" ;;
files|show) read -ra app <<<"$(me apps files "")" ;;
*) sed -n '2,4p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2 ;;
esac

[ ${#app[@]} -eq 0 ] || command -v "${app[0]}" >/dev/null || missing=${app[0]}
if [ "$kind" = show ] && [ -z "$missing" ]; then
    [ $# -gt 0 ] || exit 2
    case "${app[0]##*/}" in
        dolphin|nautilus) exec "${app[@]}" --select "$@" ;;
        "") exec xdg-open "$(dirname "$1")" ;;
        *) exec "${app[@]}" "$(dirname "$1")" ;;
    esac
fi
if [ -z "$missing" ] && [ ${#app[@]} -eq 0 ]; then
    case "$kind" in
        files) exec xdg-open "${1:-$HOME}" ;;
        browser) exec gtk-launch "$(xdg-settings get default-web-browser)" "$@" ;;
    esac
elif [ -z "$missing" ]; then exec "${app[@]}" "$@"; fi
notify-send -a Steppe -i dialog-warning "No app for $kind" "${missing:+$missing is not installed. }Set one in ~/.config/steppe/me/me.toml"
exit 1
