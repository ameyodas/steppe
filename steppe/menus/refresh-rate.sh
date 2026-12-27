#!/bin/bash
# Refresh rate of the built-in screen: Auto, Variable, or one of its fixed rates.
#   Auto       follows the charger: the highest rate, 60 Hz on low battery. With auto_variable = true in
#              ~/.config/steppe/config.toml [power_plan]: Variable on battery
#   Variable   the screen slows down when little moves and speeds up when it does (some panels flicker)
#   120 Hz …   stays there; going to or from another fixed rate blanks the screen for a moment
# The choice doesn't depend on the power mode, and survives restarts. The power plan (steppe power-plan)
# sets it, at login, when the charger changes and after a Hyprland reload.
#   steppe refresh-rate                     the menu (command palette; right-click on the power mode pill)
#   steppe refresh-rate auto|variable|HZ    pick one
#   steppe refresh-rate status              the choice, and what Auto picked: "Auto · Variable"
. "$(dirname "$(readlink -f "$0")")/../lib/steppelib.sh"   # rate_choice, plan_poke
source "$(dirname "$(readlink -f "$0")")/../lib/menu-lib.sh"

# the built-in screen: "now" (variable or a number), "can it vary" (true/false), then its rates at this size
screen() {
    hyprctl monitors -j | jq -r '[.[] | select(.name | startswith("eDP"))][0] // empty |
        "\(.width)x\(.height)@" as $size |
        (if .vrr then "variable" else (.refreshRate | round) end), (.hardwareDetails.vrrCapable // false),
        ([.availableModes[] | select(startswith($size)) | ltrimstr($size) | rtrimstr("Hz") | tonumber | round] | unique | reverse | .[])'
}
name() { case $1 in auto) echo Auto ;; variable) echo Variable ;; *) echo "$1 Hz" ;; esac; }

mapfile -t s < <(screen)
now=${s[0]} varies=${s[1]} rates=("${s[@]:2}")
[ -n "$now" ] || { [ "$1" = status ] || steppe osd message "No built-in screen" dialog-information-symbolic; exit 0; }
choice=$(rate_choice)

pick_rate() {
    mkdir -p "$(dirname "$RATE_FILE")"
    echo "$1" > "$RATE_FILE"
    systemctl --user start power-plan.service && plan_poke      # start waits until it listens
    steppe osd message "Refresh rate · $(name "$1")" video-display-symbolic
}

case "$1" in
status)
    if [ "$choice" = auto ]; then echo "Auto · $(name "$now")"; else name "$choice"; fi ;;
auto) pick_rate auto ;;
variable)
    [ "$varies" = true ] || { echo "This screen can't vary its refresh rate." >&2; exit 1; }
    pick_rate variable ;;
[0-9]*)
    [[ " ${rates[*]} " == *" $1 "* ]] || { echo "This screen has: ${rates[*]} Hz" >&2; exit 1; }
    pick_rate "$1" ;;
"")
    pidof -q rofi && { pkill -x rofi; exit 0; }          # the pill again: close the open menu instead
    GREEN="#6ec882" options=(auto) rows=()
    tick="  <span font_family=\"$ICON_FONT\" size=\"13.2pt\" rise=\"-1464\" foreground=\"$GREEN\">"$'\uea5e'"</span>"
    [ "$varies" = true ] && options+=(variable)
    options+=("${rates[@]}")
    for o in "${options[@]}"; do
        case $o in
            auto) icon=$'\ueed6' about="follows the charger"; [ "$choice" = auto ] && about="now $(name "$now")" ;;
            variable) icon=$'\ued23' about="slows down when little moves; may flicker" ;;
            *) icon=$'\ueab1' about="" ;;
        esac
        if [ "$o" = "$choice" ]; then rows+=("$(row "$icon" "$(name "$o")" "$about" "$GREEN" "$tick")")
        else rows+=("$(row "$icon" "$(name "$o")" "$about")"); fi
    done
    i=$(printf '%s\n' "${rows[@]}" | pick "Refresh rate" quick "${#rows[@]}") && pick_rate "${options[$i]}" ;;
*) echo "usage: steppe refresh-rate [auto|variable|HZ|status]" >&2; exit 2 ;;
esac
