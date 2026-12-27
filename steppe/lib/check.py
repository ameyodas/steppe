"""steppe --check and steppe --index: keep steppe/ honest.

  check   every command has a header line, names are unique, Python compiles and passes ruff
          (real errors only: F, E9), shell scripts parse (and pass shellcheck's error level when it's
          installed), nothing still calls a script by an old path, every `steppe NAME` anyone runs
          exists, and steppe/README.md is up to date. Exit 1 on any problem. The pre-push hook runs it.
          Also mentions system/pacman/ files that changed since they were copied into /etc.
  index   rewrite steppe/README.md: every command, what it does (its header's first line) and what
          runs it (keybinds, the bar, units, other scripts), found by reading the callers.
"""
import json
import os
import re
import shutil
import subprocess
import sys

from steppelib import me

LIB = os.path.dirname(os.path.realpath(__file__))
STEPPE_HOME = os.path.dirname(LIB)
REPO = os.path.dirname(STEPPE_HOME)
GROUPS = {"actions": "one-shots, mostly on keys", "apps": "GTK windows and cards", "daemons": "always-running services",
          "bar": "waybar and lock-screen modules", "menus": "rofi menus", "theme": "colours from the wallpaper",
          "tools": "commands you type"}
INDEX = os.path.join(STEPPE_HOME, "README.md")
DATA = (".svg", ".tsv", ".md", ".toml", ".png")


def commands():
    """(group, name, path) for every command, like steppe/steppe finds them."""
    out = []
    for g in GROUPS:
        d = os.path.join(STEPPE_HOME, g)
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            p = os.path.join(d, f)
            if f.startswith("_") or f.endswith(DATA) or (os.path.isdir(p) and not os.path.exists(f"{p}/__main__.py")):
                continue
            out.append((g, re.sub(r"\.(sh|py)$", "", f), p))
    return out


def entry(path):
    return os.path.join(path, "__main__.py") if os.path.isdir(path) else path


def summary(path):
    """The header's first sentence: from a docstring or the comments after the shebang (up to 2 lines)."""
    lines, doc = [], False
    for i, line in enumerate(open(entry(path), encoding="utf-8")):
        line = line.rstrip("\n")
        if i == 0 and line.startswith("#!"):
            continue
        if not lines and line.startswith('"""'):
            doc, line = True, line[3:]
        elif not doc and line.startswith("# "):
            line = line[2:]
        elif not (doc and lines):
            break
        text = line.split('"""')[0].strip()
        if not text or (lines and (line.startswith(("  ", "#  ")) or text.startswith("steppe "))):
            break
        lines.append(text)
        if text.endswith((".", ":", ")")) or len(lines) == 2 or '"""' in line:
            break
    return " ".join(lines).rstrip(":")


def repo_files():
    out = subprocess.run(["git", "-C", REPO, "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True).stdout
    return [f for f in out.splitlines() if not f.startswith("wallpapers/") and not f.endswith((".png", ".jpg", ".ttf", ".otf", ".svg"))
            and os.path.isfile(os.path.join(REPO, f))]


# how a command is run: a path to the steppe link, steppe itself in a shell script, or STEPPE in Python
CALL = re.compile(r"""\.local/bin/steppe["']?\s+([a-z][a-z0-9-]*)|\{STEPPE\}\s+([a-z][a-z0-9-]*)|\bSTEPPE,\s*["']([a-z][a-z0-9-]*)""")
SHELL_CALL = re.compile(r"""(?:^|[\s;|&({`])steppe\s+([a-z][a-z0-9-]*)""")


def opens():
    """steppe open NAME -> the command behind it, from the table in actions/open.sh."""
    with open(os.path.join(STEPPE_HOME, "actions/open.sh"), encoding="utf-8") as f:
        return dict(re.findall(r"^(\w+) +(?:bus|sig) +\S+ +(\S+)$", f.read(), re.M))


OPENS = opens()


def calls(line, shell):
    """The steppe command names a line of code runs (steppe open NAME: also the one it opens)."""
    names = [next(g for g in m.groups() if g) for m in CALL.finditer(line)]
    if shell:
        names += [m.group(1) for m in SHELL_CALL.finditer(line)]
    if "open" in names:
        names += [OPENS.get(n, f"open {n}") for n in re.findall(r"\bsteppe open ([a-z]+)", line)]
    return names


def is_shell(f):
    return f.endswith(".sh") or (f.startswith("steppe/") and "." not in os.path.basename(f))


def callers(names):
    """name -> sorted list of what runs it (a key, the bar, a unit, another command)."""
    found = {n: set() for n in names}
    own = {os.path.relpath(entry(p), REPO): n for _, n, p in commands()}

    def add(name, who):
        if name in found:
            found[name].add(who)

    try:
        binds = json.load(open(os.path.join(REPO, ".config/hypr/keybinds.json")))["binds"]
    except (OSError, ValueError, KeyError):
        binds = []
    for b in binds:
        for n in calls(b.get("exec", ""), True):
            add(n, b.get("keys", "").title().replace(" + ", "+"))
    for f in repo_files():
        if f.endswith("keybinds.json") or f.startswith("steppe/README") or f == "README.md":
            continue
        try:
            text = open(os.path.join(REPO, f), encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        if "steppe" not in text:
            continue
        if f.startswith(".config/systemd/user/"):
            who = os.path.basename(f)
        elif f.startswith(".config/waybar/"):
            who = "waybar"
        elif f.startswith(".config/swaync/"):
            who = "swaync"
        elif f.endswith("hyprlock.conf"):
            who = "lock screen"
        elif f.endswith("exec.lua"):
            who = "login"
        elif f.endswith("binds.lua"):
            who = "keybind"   # refined per line below
        elif f in own:
            who = f"steppe {own[f]}"
        elif f.startswith("steppe/"):
            parts = f.split("/")
            who = f"steppe {parts[2]}" if len(parts) > 3 else None   # a module inside a package
        elif f == "setup.sh":
            who = "setup.sh"
        else:
            who = None
        if not who:
            continue
        for line in text.splitlines():
            if line.lstrip().startswith(("#", "--", "//")):
                continue
            here = who
            if who == "keybind":
                k = re.search(r'key\("([^"]+)"\)', line)
                here = f"Super+{k.group(1).title()}" if k else who
            for n in calls(line, is_shell(f) or "sh -c" in line):
                if f"steppe {n}" != here:
                    add(n, here)
    return {n: sorted(w) for n, w in found.items()}


def render():
    cmds = commands()
    who = callers([n for _, n, _ in cmds])
    out = ["# steppe: the desktop's scripts", "",
           "Generated by `steppe --index` from each script's header and from what calls it; edit those, not this file.", "",
           "Every script runs as `steppe NAME [ARGS]` (`steppe/steppe`, linked to `~/.local/bin/steppe`). Keybinds, the bar,",
           "swaync, systemd units and the scripts themselves call that, never a file path, so a script can move",
           "between folders or change language without touching its callers. `steppe --list` prints this list,",
           "`steppe --path NAME` shows the file, `steppe --check` lints everything (the pre-push hook runs it).", "",
           "- A script is `GROUP/NAME.sh`, `GROUP/NAME.py`, `GROUP/NAME`, or a package `GROUP/NAME/` (`__main__.py`).",
           "- Its header says what it does (first line, shown here), who calls it and its arguments (`steppe NAME ...`).",
           "- `lib/` is shared code: `steppelib` (paths, settings, notify, running another command), `devices`",
           "  (who uses the mic / camera / screen), `theme_css` + `layer_shell` (the shared card look, also used by",
           "  Spotlight), `hypr_binds` (the keybinds), `menu-lib.sh` (the rofi menus' look), `steppelib.sh`, and",
           "  `claw/`, the clean screen `claw` runs yay, pacman and flatpak behind.",
           "- Settings: `~/.config/steppe/config.toml` (in this repo: `.config/steppe/config.toml`), one section per script.", ""]
    for g, what in GROUPS.items():
        rows = [(n, p) for gg, n, p in cmds if gg == g]
        if not rows:
            continue
        out += [f"## {g}: {what}", "", "| Command | What it does | Run by |", "|---|---|---|"]
        for n, p in rows:
            rel = os.path.relpath(p, STEPPE_HOME) + ("/" if os.path.isdir(p) else "")
            runs = ", ".join(who.get(n, [])) or "you"
            out.append(f"| [`{n}`]({rel}) | {summary(p).replace('|', '/')} | {runs} |")
        out.append("")
    return "\n".join(out)


def stale_copies():
    """Files in system/ that were copied into /etc (root reads those) and changed here since. Not a
    problem of the repo, so --check only mentions them."""
    copies = {"zz-dotfiles.conf": "/etc/pacman.d/zz-dotfiles.conf", "zz-after-update.hook": "/etc/pacman.d/hooks/zz-after-update.hook",
              "after-update": "/usr/local/lib/dotfiles/after-update", "reflector.conf": "/etc/xdg/reflector/reflector.conf"}
    if not os.path.exists(copies["zz-dotfiles.conf"]):      # never set up on this machine
        return []

    def code(text):                 # a changed comment is no reason to run it again
        return [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]

    old = []
    for name, dst in copies.items():
        try:
            want = open(os.path.join(REPO, "system/pacman", name), encoding="utf-8").read()
            if name == "reflector.conf":        # install.sh puts your country in
                country = me("", "country", "")
                want = want.replace("@COUNTRY@", f"'{country}'" if " " in country else country) if country else re.sub(r".*@COUNTRY@.*\n", "", want)
            same = code(want) == code(open(dst, encoding="utf-8").read())
        except OSError:
            same = False
        if not same:
            old.append(dst)
    return old


def check():
    problems = []
    cmds = commands()
    names = [n for _, n, _ in cmds]
    for n in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f"'{n}' is in more than one group")
    for _, n, p in cmds:
        if not summary(p):
            problems.append(f"{os.path.relpath(entry(p), REPO)}: no header (a docstring or a comment after the shebang)")
    py, shell = [], []
    for root, dirs, files in os.walk(STEPPE_HOME):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for f in files:
            p = os.path.join(root, f)
            if f.endswith(".py") or ("." not in f and open(p, "rb").read(22) == b"#!/usr/bin/env python3"):
                py.append(p)
            elif f.endswith(".sh") or (not f.endswith(DATA) and "." not in f and open(p, "rb").read(20).startswith(b"#!/bin/bash")):
                shell.append(p)
    env = dict(os.environ, PYTHONPYCACHEPREFIX=os.path.expanduser("~/.cache/steppe/pycache"))
    r = subprocess.run([sys.executable, "-m", "py_compile", *py], capture_output=True, text=True, env=env)
    if r.returncode:
        problems.append("Python doesn't compile:\n" + r.stderr.strip())
    if shutil.which("ruff"):
        r = subprocess.run(["ruff", "check", "-q", "--no-cache", "--output-format", "concise", "--select", "F,E9", *py],
                           capture_output=True, text=True)
        if r.returncode:
            problems.append("ruff:\n" + r.stdout.strip())
    for p in shell:
        r = subprocess.run(["bash", "-n", p], capture_output=True, text=True)
        if r.returncode:
            problems.append(f"{os.path.relpath(p, REPO)}: " + r.stderr.strip())
    if shutil.which("shellcheck"):
        r = subprocess.run(["shellcheck", "-S", "error", "-x", *shell], capture_output=True, text=True)
        if r.returncode:
            problems.append("shellcheck:\n" + r.stdout.strip())
    old = re.compile(r"(hypr|rofi|waybar)/scripts/")
    known = set(names)
    for f in repo_files():
        try:
            text = open(os.path.join(REPO, f), encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if old.search(line) and f != "steppe/lib/check.py":
                problems.append(f"{f}:{i}: an old script path: {line.strip()[:90]}")
            if "steppe" in line and not line.lstrip().startswith(("#", "--", "//")) and not f.endswith((".md", "check.py")):
                for n in calls(line, is_shell(f)):
                    if n not in known:
                        problems.append(f"{f}:{i}: runs `steppe {n}`, which doesn't exist")
    try:
        current = open(INDEX, encoding="utf-8").read()
    except OSError:
        current = ""
    if current.rstrip("\n") != render().rstrip("\n"):
        problems.append("steppe/README.md is out of date: run `steppe --index`")
    return problems


if __name__ == "__main__":
    if sys.argv[1:] == ["index"]:
        open(INDEX, "w", encoding="utf-8").write(render() + "\n")
        print(f"wrote {os.path.relpath(INDEX, REPO)}")
    elif sys.argv[1:] == ["check"]:
        found = check()
        for p in found:
            print("steppe --check:", p)
        if old := stale_copies():
            print(f"steppe --check: note: {', '.join(old)} differ from system/pacman/: run `sudo system/pacman/install.sh`")
        print(f"steppe --check: {len(found)} problem(s)" if found else "steppe --check: all good")
        sys.exit(1 if found else 0)
    else:
        sys.exit(__doc__)
