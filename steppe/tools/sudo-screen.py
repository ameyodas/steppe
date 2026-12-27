#!/usr/bin/env python3
"""sudo's password question on a screen of its own: a small card, and the terminal as it was afterwards.

  steppe sudo-screen [COMMAND…]     ask, if sudo needs to (COMMAND is only shown on the card)
                                  exit code: 0 = go on, 1 = cancelled or refused

fish's `sudo` and claw call it before the real command, which then finds sudo unlocked. Anywhere else, or
if this can't draw, sudo asks as it always does; sudo's own settings aren't touched.

The password goes from here into `sudo -S -v` through a pipe, and nowhere else: not on a command line, in a
file or a log. sudo only starts at Enter, because PAM counts a cancelled question as a wrong password, and
three of those lock sudo, the lock screen and the login for 10 minutes. Cancelling before that is free; after
a wrong one it counts, and it says so. The symbol for a letter is [sudo_screen] in ~/.config/steppe/config.toml.
"""
import ctypes
import os
import re
import resource
import select
import shutil
import subprocess
import sys
import termios
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "../lib"))
from steppelib import setting  # noqa: E402

WIDTH, HEIGHT = 46, 7       # the card, borders included
INPUT = 4                   # the line in it with the symbols
ROOM = WIDTH - 8            # how many of them fit
ASKS = "[sudo-screen]"      # sudo's prompt, on its stderr: it wants a password now
HINT = "Enter  continue   ·   Ctrl+C  cancel"

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
BLUE, RED, GREY = "\033[34m", "\033[31m", "\033[90m"      # the terminal's own colours, so the wallpaper's


def at(row, col):
    return f"\033[{row};{col}H"


class Card:
    def __init__(self, tty, command):
        size = os.get_terminal_size(tty)
        self.tty = tty
        self.top = max(1, (size.lines - HEIGHT) // 2)
        self.left = max(1, (size.columns - WIDTH) // 2 + 1)
        command = "".join(c if c.isprintable() else " " for c in command)
        self.command = command if len(command) <= ROOM else command[:ROOM - 1] + "…"
        # kitty has the Nerd Font lock built in, in one colour like the rest
        self.lock = "\U000f033e" if "kitty" in os.environ.get("TERM", "") else "*"
        self.symbol = setting("sudo_screen", "symbol", "•")[:1]

    def write(self, text):
        os.write(self.tty, text.encode())

    def line(self, n, text="", length=0):
        """Line n of the card; length: how wide the text is on the screen."""
        return f"{at(self.top + n, self.left)}{GREY}│{RESET}{text}{' ' * (WIDTH - 2 - length)}{GREY}│{RESET}"

    def draw(self, note=HINT, colour=DIM):
        title = f"Password for {os.environ.get('USER', 'you')}"[:WIDTH - 10]
        bar = "─" * (WIDTH - 2)
        self.write("\033[2J"
                   + f"{at(self.top, self.left)}{GREY}╭{bar}╮{RESET}"
                   + self.line(1, f"  {BLUE}{self.lock}{RESET}  {BOLD}{title}{RESET}", 5 + len(title))
                   + self.line(2, f"     {DIM}{self.command}{RESET}", 5 + len(self.command))
                   + self.line(3)
                   + self.line(5)
                   + f"{at(self.top + 6, self.left)}{GREY}╰{bar}╯{RESET}")
        self.note(note, colour)
        self.typed(0)

    def note(self, text, colour=DIM):
        """The line under the card."""
        row = self.top + HEIGHT + 1
        self.write(f"\0337{at(row, 1)}\033[2K{at(row, self.left + max(0, (WIDTH - len(text)) // 2))}{colour}{text}{RESET}\0338")

    def typed(self, letters):
        shown = self.symbol * min(letters, ROOM)
        self.write(self.line(INPUT, f"  {BLUE}❯{RESET} {shown}", 4 + len(shown)) + at(self.top + INPUT, self.left + 5 + len(shown)))


def tries():
    """PAM's count of wrong passwords (pam_faillock) -> (how many, how many lock it, until when: "08:59" or "")"""
    limits = {"deny": 3, "unlock_time": 600}
    try:
        with open("/etc/security/faillock.conf") as f:
            for key, value in re.findall(r"^\s*(deny|unlock_time)\s*=\s*(\d+)", f.read(), re.M):
                limits[key] = int(value)
        out = subprocess.run(["faillock", "--user", os.environ["USER"]], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
        when = [time.mktime(time.strptime(ln[:19], "%Y-%m-%d %H:%M:%S")) for ln in out.splitlines() if ln.rstrip().endswith(" V")]
    except (OSError, KeyError, ValueError):
        return 0, 0, ""
    until = ""
    if limits["deny"] and len(when) >= limits["deny"]:
        end = max(when) + limits["unlock_time"]
        if end >= time.time():
            until = time.strftime("%H:%M", time.localtime(end + 59))
    return len(when), limits["deny"], until


def tell(tty, *lines):
    os.write(tty, "".join(f"  {ln}{RESET}\n" for ln in lines).encode())


def refused(tty, until):
    tell(tty, f"{RED}✗{RESET} sudo is locked until {until}, after too many wrong or cancelled passwords.",
         f"  {DIM}The lock screen won't take your password until then either.")
    return 1


def read_password(tty, card):
    """What's typed until Enter, as bytes to wipe after use; None when cancelled (Ctrl+C, Ctrl+D or Esc)."""
    typed = bytearray()
    while True:
        keys = os.read(tty, 1024)
        if not keys or keys == b"\x1b":
            typed[:] = bytes(len(typed))
            return None
        keys = re.sub(rb"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1bO.", b"", keys)        # arrows and the like; marks around a paste
        for key in keys:
            if key in (3, 4):
                typed[:] = bytes(len(typed))
                return None
            if key in (10, 13):
                if typed:                   # an empty one would only count as wrong
                    return typed
            elif key in (8, 127):           # a letter can be several bytes: 10xxxxxx continue one
                while typed and typed.pop() & 0xC0 == 0x80:
                    pass
            elif key in (21, 23):           # Ctrl+U, Ctrl+W
                typed.clear()
            elif key >= 32:
                typed.append(key)
        card.typed(sum(b & 0xC0 != 0x80 for b in typed))


def answer(sudo, tty):
    """sudo's next word after a password -> True: right, False: it asks again, None: it gave up, or Ctrl+C here."""
    said, err = "", sudo.stderr.fileno()
    while True:
        ready = select.select([err, tty], [], [])[0]
        if tty in ready and b"\x03" in os.read(tty, 1024):       # anything else typed meanwhile is dropped
            return None, None
        if err in ready:
            data = os.read(err, 4096)
            said += data.decode(errors="replace")
            if ASKS in said:
                return False, said
            if not data:
                return (True if sudo.wait() == 0 else None), said


def ask(tty, command):
    # not readable by other programs of yours, and no copy of it in a crash dump
    ctypes.CDLL(None).prctl(4, 0)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    card = Card(tty, command)
    before = termios.tcgetattr(tty)
    keys = termios.tcgetattr(tty)
    keys[3] &= ~(termios.ECHO | termios.ICANON | termios.ISIG | termios.IEXTEN)      # Ctrl+C arrives as a key
    count, sudo, result, said = tries()[0], None, None, None
    try:
        termios.tcsetattr(tty, termios.TCSAFLUSH, keys)
        card.write("\033[?1049h")
        card.draw()
        while (password := read_password(tty, card)) is not None:
            card.note("Checking…")
            if sudo is None:
                sudo = subprocess.Popen(["sudo", "-S", "-v", "-p", ASKS], stdin=subprocess.PIPE, stderr=subprocess.PIPE,
                                        bufsize=0, env={**os.environ, "LC_ALL": "C.UTF-8"})
                result, said = answer(sudo, tty)
            if result is False:
                password.append(10)
                try:
                    sudo.stdin.write(password)
                except OSError:             # it's gone already: what it said comes next
                    pass
                password[:] = bytes(len(password))
                result, said = answer(sudo, tty)
            password[:] = bytes(len(password))
            if result is not False:
                break
            card.draw("That wasn't right. Try again", RED)
    finally:
        termios.tcsetattr(tty, termios.TCSAFLUSH, before)
        card.write("\033[?1049l")
        if sudo:
            sudo.stdin.close()              # still asking: that's a no
            sudo.stderr.close()
    if result:
        return 0
    if said is None or result is False or sudo is None:       # cancelled
        now, deny, until = tries()
        for _ in range(10 if sudo else 0):  # PAM writes it down a little later
            if now != count:
                break
            time.sleep(0.03)
            now, deny, until = tries()
        if until:
            tell(tty, f"{DIM}Cancelled.")
            return refused(tty, until)
        tell(tty, f"{DIM}Cancelled." + (f" {deny - now} wrong tries left before sudo locks for a while." if now else ""))
        return 1
    if until := tries()[2]:
        return refused(tty, until)
    said = [ln for ln in said.replace(ASKS, "").splitlines() if ln.strip()]
    tell(tty, f"{RED}✗{RESET} Wrong password." if any("incorrect password attempt" in ln for ln in said) else "\n  ".join(said) or "sudo refused.")
    return 1


def main():
    if subprocess.run(["sudo", "-n", "-v"], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0:
        return 0                                        # still unlocked
    try:
        tty = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
        size = os.get_terminal_size(tty)
    except OSError:
        return 0                                        # no terminal: sudo sees to it
    if size.columns < WIDTH + 2 or size.lines < HEIGHT + 4 or not shutil.which("sudo"):
        return 0
    if until := tries()[2]:
        return refused(tty, until)
    return ask(tty, " ".join(sys.argv[1:]))


if __name__ == "__main__":
    sys.exit(main())
