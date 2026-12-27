#!/usr/bin/env python3
"""Power plan: what Auto does for the power mode, caffeine and the refresh rate. On Auto, the charger decides.

                power mode     refresh rate   caffeine
  plugged in    Performance    the highest    Awake (never sleeps); dims / locks / blanks at 14.5 / 15 / 16 min
  on battery    Balanced       the highest    Off, the usual 4.5 / 5 / 6 min
  low battery   Power saver    60 Hz          Off                    (below [battery] low, 30%)

Going to and from 60 Hz blanks the screen for a moment. With auto_variable = true in [power_plan], Auto
uses Variable on battery instead, which doesn't, but makes some panels flicker (off by default).

A pill on one of its own modes (Eco, Bal, Perf; Off, Awake, Always On) is left alone. Auto is a file
in ~/.local/state/steppe/auto/ (power, caffeine), so it survives a reboot; the pills' scripts set it and
poke this service (SIGUSR1). The refresh rate (built-in screen only) has its own choice, in
~/.local/state/steppe/refresh-rate (steppe refresh-rate): this sets it whether it's Auto or not, since a
login or a Hyprland reload would undo it. Settings: [power_plan] in ~/.config/steppe/config.toml. Event-driven
(UPower over D-Bus, Hyprland's event socket for config reloads, which reset the refresh rate); runs
as power-plan.service.

  steppe power-plan               the service
  steppe power-plan status        the state and what Auto would set
  steppe power-plan idle early|late     for hypridle.conf's condition_cmd: exit 0 if these idle timings apply
  steppe power-plan idle dim|undim      dim the screen / restore it only if it was dimmed here
"""
import json
import os
import shlex
import signal
import socket
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))
from steppelib import STEPPE, RUNTIME, setting  # noqa: E402

DIR = os.path.join(RUNTIME, "power-plan")
STATE = os.path.join(DIR, "state")      # shell-readable: state=… why=… profile=… caffeine=…
IDLE = os.path.join(DIR, "idle")        # "late" while plugged in; missing = the usual timings
DIMMED = os.path.join(DIR, "dimmed")    # set while the screen is dimmed by `idle dim`
CHOICES = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "steppe")
AUTO = os.path.join(CHOICES, "auto")
RATE = os.path.join(CHOICES, "refresh-rate")    # auto (or no file), variable, or a rate in Hz

DEFAULTS = {
    "plugged": {"profile": "performance", "caffeine": "awake", "lock": "late"},
    "battery": {"profile": "balanced", "caffeine": "off"},
    "low": {"profile": "power-saver", "caffeine": "off", "hz": 60},
}
WHY = {"plugged": "plugged in", "battery": "on battery", "low": "battery low"}
PP = ["org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles",
      "org.freedesktop.UPower.PowerProfiles", "ActiveProfile"]


def plan(state):
    """The settings for a state: the defaults above, with [power_plan] STATE's keys on top."""
    return {**DEFAULTS[state], **setting("power_plan", state, {})}


def run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


# ---- the small commands (hypridle and the bar run these; no GTK / D-Bus imports) ----

def idle(arg):
    late = os.path.exists(IDLE)
    if arg == "early":
        sys.exit(1 if late else 0)
    if arg == "late":
        sys.exit(0 if late else 1)
    if arg == "dim":
        os.makedirs(DIR, exist_ok=True)
        if subprocess.run(["brightnessctl", "-q", "-s", "set", "10%"]).returncode == 0:
            open(DIMMED, "w").close()
    elif arg == "undim" and os.path.exists(DIMMED):
        os.remove(DIMMED)
        subprocess.run(["brightnessctl", "-q", "-r"])


# ---- the service ----

class Plan:
    def __init__(self):
        from gi.repository import Gio
        self.Gio = Gio
        self.state = None
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM)
        self.upower = Gio.DBusProxy.new_sync(bus, 0, None, "org.freedesktop.UPower",
                                             "/org/freedesktop/UPower", "org.freedesktop.UPower", None)
        self.display = Gio.DBusProxy.new_sync(bus, 0, None, "org.freedesktop.UPower",
                                              "/org/freedesktop/UPower/devices/DisplayDevice",
                                              "org.freedesktop.UPower.Device", None)
        for proxy in (self.upower, self.display):
            proxy.connect("g-properties-changed", lambda *_: self.check())

    def prop(self, proxy, name, default):
        v = proxy.get_cached_property(name)
        return v.unpack() if v is not None else default

    def current(self):
        if not self.prop(self.upower, "OnBattery", False):
            return "plugged"
        low = setting("battery", "low", 30)
        return "low" if self.prop(self.display, "Percentage", 100.0) <= low else "battery"

    def check(self, force=False):
        state = self.current()
        if force or state != self.state:
            self.state = state
            self.apply(state)

    def apply(self, state):
        """Set what's on Auto; for the rest, undo only what Auto itself changes (the late lock)."""
        p = plan(state)
        power, caffeine = (os.path.exists(os.path.join(AUTO, n)) for n in ("power", "caffeine"))
        os.makedirs(DIR, exist_ok=True)
        if power and p.get("profile"):
            subprocess.run(["busctl", "--system", "set-property", *PP, "s", p["profile"]], capture_output=True)
        run("pkill", "-RTMIN+11", "-x", "waybar")
        if caffeine and p.get("caffeine"):
            subprocess.run([STEPPE, "caffeine", p["caffeine"], "plan"], capture_output=True)
        run("pkill", "-RTMIN+8", "-x", "waybar")
        if caffeine and p.get("lock") == "late":
            open(IDLE, "w").close()
        elif os.path.exists(IDLE):
            os.remove(IDLE)
        self.refresh_rate()
        with open(STATE, "w") as f:
            for k, v in (("state", state), ("why", WHY[state]), ("profile", p.get("profile", "")),
                         ("caffeine", p.get("caffeine", ""))):
                f.write(f"{k}={shlex.quote(str(v))}\n")
        print(f"power-plan: {WHY[state]}: {p} (Auto: {'power ' if power else ''}{'caffeine' if caffeine else ''})", flush=True)

    def wanted_rate(self):
        """"variable", a rate in Hz, or None for the highest: the one picked, or what Auto means now."""
        try:
            with open(RATE) as f:
                choice = f.read().strip()
        except OSError:
            choice = ""
        if choice in ("", "auto"):
            if self.state != "plugged" and setting("power_plan", "auto_variable", False) and self.can_vary():
                return "variable"
            return plan(self.state).get("hz")
        return int(choice) if choice.isdigit() else choice

    @staticmethod
    def can_vary():
        """Whether the built-in screen has a variable refresh rate (else Auto keeps to the fixed ones)."""
        try:
            mons = json.loads(run("hyprctl", "monitors", "-j") or "[]")
        except ValueError:
            return False
        return any(m["name"].startswith("eDP") and m.get("hardwareDetails", {}).get("vrrCapable") for m in mons)

    def refresh_rate(self):
        """Put the built-in screen on the wanted rate, at its own resolution. Variable keeps the highest
        mode and lets the screen skip frames, so unlike a change of mode it doesn't blank the screen."""
        want = self.wanted_rate()
        try:
            mons = json.loads(run("hyprctl", "monitors", "-j") or "[]")
        except ValueError:
            return
        for m in mons:
            if not m["name"].startswith("eDP"):
                continue
            size = f"{m['width']}x{m['height']}"
            rates = [float(x.split("@")[1].rstrip("Hz")) for x in m["availableModes"] if x.startswith(size + "@")]
            if not rates:
                continue
            target = min(rates, key=lambda r: abs(r - want)) if isinstance(want, (int, float)) else max(rates)
            vary = want == "variable" and m.get("hardwareDetails", {}).get("vrrCapable", False)
            if abs(m["refreshRate"] - target) < 1 and m["vrr"] == vary:
                continue    # already there
            run("hyprctl", "eval", f'hl.monitor({{ output = "{m["name"]}", mode = "{size}@{target:.2f}", '
                f'position = "{m["x"]}x{m["y"]}", scale = {m["scale"]} }})')
            # Through misc:vrr, not the rule's own vrr: Hyprland (0.57) overlooks a rule where only that
            # changed. It takes the new rule with its next frame, so look, and ask again if it was too early.
            for _ in range(5):
                run("hyprctl", "eval", f"hl.config({{ misc = {{ vrr = {int(vary)} }} }})")
                time.sleep(0.15)
                now = json.loads(run("hyprctl", "monitors", "-j") or "[]")
                if any(n["name"] == m["name"] and n["vrr"] == vary for n in now):
                    break
            else:
                print(f"power-plan: {m['name']} didn't take vrr = {int(vary)}", flush=True)

    def watch_hyprland(self):
        """A config reload puts the screen back on its preferred mode: put the wanted rate back."""
        from gi.repository import GLib
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        if not sig:
            return
        path = os.path.join(RUNTIME, "hypr", sig, ".socket2.sock")
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(path)
        except OSError:
            return
        for line in s.makefile(encoding="utf-8", errors="replace"):
            if line.startswith("configreloaded>>") and self.state:
                GLib.idle_add(lambda: self.refresh_rate() and False)


def ready():
    """Tell systemd the service has started (Type=notify): a poke before SIGUSR1 is handled would kill it."""
    if path := os.environ.get("NOTIFY_SOCKET"):
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect("\0" + path[1:] if path[0] == "@" else path)
            s.send(b"READY=1")


def serve():
    from gi.repository import GLib
    try:
        from gi.repository import GLibUnix
        on_signal = GLibUnix.signal_add
    except ImportError:     # older PyGObject
        on_signal = GLib.unix_signal_add
    p = Plan()
    on_signal(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: p.check(force=True) or True)
    ready()
    p.check(force=True)

    def stop():
        for f in (STATE, IDLE):
            if os.path.exists(f):
                os.remove(f)
        loop.quit()
        return False
    on_signal(GLib.PRIORITY_DEFAULT, signal.SIGTERM, stop)
    on_signal(GLib.PRIORITY_DEFAULT, signal.SIGINT, stop)
    threading.Thread(target=p.watch_hyprland, daemon=True).start()
    loop = GLib.MainLoop()
    loop.run()


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        serve()
    elif args[0] == "idle" and len(args) == 2:
        idle(args[1])
    elif args == ["status"]:
        print(open(STATE).read().strip() if os.path.exists(STATE) else "off (power-plan.service isn't running)")
        print("auto=" + " ".join(n for n in ("power", "caffeine") if os.path.exists(os.path.join(AUTO, n))))
    else:
        sys.exit(__doc__)
