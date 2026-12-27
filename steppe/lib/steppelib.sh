# Shared bits for the steppe shell scripts (source it: `. "$STEPPE_HOME/lib/steppelib.sh"`).
#   setting SECTION KEY DEFAULT   a value from ~/.config/steppe/config.toml, else DEFAULT
#   me SECTION KEY DEFAULT        the same from me/me.toml (what's about you: apps, country…)
#   is_auto / auto_on / auto_off  a pill's Auto option (power, caffeine), see below
# steppe/steppe exports STEPPE_HOME and puts itself on PATH, so scripts call each other as `steppe NAME`.
STEPPE_HOME=${STEPPE_HOME:-$(dirname "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")")}

setting() { python3 "$STEPPE_HOME/lib/steppelib.py" setting "$1" "$2" "$3"; }
me() { python3 "$STEPPE_HOME/lib/steppelib.py" me "$1" "$2" "$3"; }

# Auto (steppe power-plan): a pill set to Auto has a file here, and the power plan sets it from the charger.
#   is_auto NAME   auto_on NAME   auto_off NAME    (NAME: power, caffeine)
AUTO_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/steppe/auto"
is_auto() { [ -e "$AUTO_DIR/$1" ]; }
plan_poke() { systemctl --user is-active -q power-plan.service && systemctl --user kill -s USR1 power-plan.service; return 0; }
auto_on() {
    mkdir -p "$AUTO_DIR" && touch "$AUTO_DIR/$1"
    systemctl --user start power-plan.service && plan_poke      # start waits until it listens
}
auto_off() { is_auto "$1" || return 0; rm -f "$AUTO_DIR/$1"; plan_poke; }

# The built-in screen's refresh rate (steppe refresh-rate): auto, variable or a number; the power plan sets it.
RATE_FILE="${XDG_STATE_HOME:-$HOME/.local/state}/steppe/refresh-rate"
rate_choice() { local c; read -r c 2>/dev/null < "$RATE_FILE"; echo "${c:-auto}"; }
