"""Shared bits for the steppe scripts: where things are, your settings, running another steppe command.

    from steppelib import STEPPE, REPO, setting, notify, steppe

Settings live in ~/.config/steppe/config.toml, one [section] per script (the repo's copy lists
every key with its default). A script asks for one value with its default, so a missing file, a
missing key or a wrong type simply means the default (a wrong type also prints a note).

Shell scripts use the same file through lib/steppelib.sh (`setting night_light temperature 4500`),
which runs this file: `steppelib.py setting SECTION KEY DEFAULT` prints the value.

What's about you rather than the desktop (name, country, keyboard, apps, disks) is in me/me.toml beside
it, read the same way with `me(section, key, default)`; the section "" is the top of the file.
"""
import os
import subprocess
import sys
import tomllib

HOME = os.path.expanduser("~")
LIB = os.path.dirname(os.path.realpath(__file__))
STEPPE_HOME = os.path.dirname(LIB)                      # steppe/
REPO = os.path.dirname(STEPPE_HOME)                     # the Steppe repo (wallpapers/, seed/, .config/)
STEPPE = os.environ.get("STEPPE") or os.path.join(STEPPE_HOME, "steppe")   # runs a steppe command by name
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", f"{HOME}/.config"), "steppe", "config.toml")
STATE = f"{HOME}/.local/state"
CACHE = f"{HOME}/.cache"
RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/tmp")

ME = os.path.join(os.path.dirname(CONFIG), "me", "me.toml")

_read = {}


def _load(path):
    if path not in _read:
        try:
            with open(path, "rb") as f:
                _read[path] = tomllib.load(f)
        except FileNotFoundError:
            _read[path] = {}
        except (OSError, tomllib.TOMLDecodeError) as e:
            print(f"steppe: ignoring {path}: {e}", file=sys.stderr)
            _read[path] = {}
    return _read[path]


def _value(path, section, key, default):
    table = _load(path).get(section, {}) if section else _load(path)
    value = table.get(key, default) if isinstance(table, dict) else default
    if default is None or type(value) is type(default):
        return value
    if isinstance(default, float) and isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    kind = {int: "a whole number", float: "a number", str: "text", bool: "true or false",
            list: "a list", dict: "a table"}.get(type(default), "something else")
    name = f"{section}.{key}" if section else key
    print(f"steppe: {name} in {path} should be {kind}; using {default!r}", file=sys.stderr)
    return default


def setting(section, key, default):
    """[section] key from config.toml if it has the default's type, else the default."""
    return _value(CONFIG, section, key, default)


def me(section, key, default):
    """The same from me/me.toml; section "" for the lines at the top, key "" for a whole [section]."""
    if not key:
        return _value(ME, "", section, default)
    return _value(ME, section, key, default)


def notify(summary, body="", app="Desktop", icon="dialog-information", replace=None, urgency=None, timeout=None):
    """A notification (notify-send). replace: a tag, so a newer one replaces the last with that tag."""
    cmd = ["notify-send", "-a", app, "-i", icon]
    if replace:
        cmd += ["-h", f"string:x-canonical-private-synchronous:{replace}"]
    if urgency:
        cmd += ["-u", urgency]
    if timeout:
        cmd += ["-t", str(timeout)]
    subprocess.Popen(cmd + [summary] + ([body] if body else []), start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def steppe(*args, wait=False):
    """Run another steppe command (`steppe("osd", "message", "Hi")`); detached unless wait=True."""
    if wait:
        return subprocess.run([STEPPE, *args], capture_output=True, text=True).stdout
    subprocess.Popen([STEPPE, *args], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return None


if __name__ == "__main__":
    # steppelib.py setting|me SECTION KEY DEFAULT: the value, typed like DEFAULT (for shell scripts)
    if len(sys.argv) == 5 and sys.argv[1] in ("setting", "me"):
        _, which, section, key, raw = sys.argv
        try:
            default = int(raw)
        except ValueError:
            try:
                default = float(raw)
            except ValueError:
                default = {"true": True, "false": False}.get(raw, raw)
        value = (me if which == "me" else setting)(section, key, default)
        print(str(value).lower() if isinstance(value, bool) else value)
    else:
        sys.exit("usage: steppelib.py setting SECTION KEY DEFAULT")
