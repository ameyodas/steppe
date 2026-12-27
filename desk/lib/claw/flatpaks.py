#!/usr/bin/env python3
"""Flatpak on the same clean screen as the rest of claw: a short plan, one question, one progress line.

  flatpaks.py install flathub ID…   install these apps
  flatpaks.py update [ID…]          update everything, or only these
  flatpaks.py uninstall ID…         remove these apps

It uses Flatpak's own library, so there's no text to guess at: the library works out what's needed, and
this shows it and asks. Old runtimes go when the flatpak command would remove them too. An update that
wants more access than the app had says so above the question. If the library is missing, or this
isn't a terminal, the flatpak command does it all.
"""
import signal
signal.signal(signal.SIGINT, signal.SIG_DFL)        # a Ctrl+C while the rest loads just ends it, without a traceback
import os  # noqa: E402 (and the rest: after the line above)
import re
import subprocess
import sys
import threading
import time
import warnings

from view import View, ask_plan, dim, green, human, plural, red, took, yellow

FLATHUB = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "claw/flathub.tsv")
VERBS = {"install": ("Install", "Installing", "Installed"), "update": ("Update", "Updating", "Updated"), "uninstall": ("Remove", "Removing", "Removed")}


def access(permissions):
    """What a Flatpak may reach outside its sandbox, in words, the wide ones in yellow."""
    p, out = permissions or {}, []
    files = [f for f in p.get("filesystems") or [] if not f.startswith("!")]
    names = {f.split(":")[0]: "read " if f.endswith(":ro") else "" for f in files}
    wide = [w for f, w in (("host", "all your files"), ("home", "your home folder")) if f in names]
    if wide:
        out.append(yellow(names["host" if "host" in names else "home"] + wide[0]))
    else:
        folders = [f.removeprefix("xdg-").removeprefix("~/") for f in names if f.startswith(("xdg-", "~/", "/")) and not f.startswith("xdg-run")]
        if folders:
            out.append("folders: " + ", ".join(folders[:6]))
    if "network" in (p.get("shared") or []):
        out.append("the internet")
    if "all" in (p.get("devices") or []):
        out.append("all devices (camera, controllers)")
    if "pulseaudio" in (p.get("sockets") or []):
        out.append("sound and microphone")
    return out


class Flatpaks(View):
    def __init__(self, what, ids):
        super().__init__(["flatpak", what, *ids], "flatpak")
        import gi
        gi.require_version("Flatpak", "1.0")
        from gi.repository import Flatpak, Gio, GLib
        self.F, self.GLib = Flatpak, GLib
        self.what, self.ids = what, ids
        self.stop = Gio.Cancellable()
        warnings.filterwarnings("ignore", message=".*g_value_get_flags")        # PyGObject, about an argument not used here
        # the ones in use: with apps in just one of them, the other may never have been made
        self.places = [p for p in Flatpak.get_system_installations() + [Flatpak.Installation.new_user()]
                       if os.path.isdir(os.path.join(p.get_path().get_path(), "repo"))]
        self.names, self.new = {}, {}       # app or runtime -> its name; "id//branch" -> the version on Flathub
        self.finished, self.problems, self.notes = [], 0, []
        self.plan = self.answer = None      # the worker leaves a plan here, the screen puts an answer
        self.planned, self.answered = threading.Event(), threading.Event()

    # ── names and versions
    def name(self, ref):
        return self.names.get(ref.get_name()) or ref.get_name()

    def look_up(self, place):
        for r in place.list_installed_refs():
            self.names[r.get_name()] = r.get_appdata_name() or r.get_name()
        try:
            with open(FLATHUB) as f:
                for name, _, _, app in (ln.rstrip("\n").split("\t") for ln in f):
                    self.names.setdefault(app, name)
        except (OSError, ValueError):
            pass

    def versions(self):
        out = subprocess.run(["flatpak", "remote-ls", "--updates", "--columns=application,branch,version"], capture_output=True, text=True,
                             timeout=60, stdin=subprocess.DEVNULL).stdout
        for ln in out.splitlines():
            app, branch, version = (ln.split("\t") + ["", ""])[:3]
            self.new[f"{app}//{branch}"] = version

    # ── what to do
    def fill(self, txn, place):
        """Put the wanted apps into the transaction; which of the IDs were found here."""
        F, found = self.F, set()
        if self.what == "install":
            remote = place.get_remote_by_name("flathub", self.stop)
            for app in self.ids:
                branch = remote.get_default_branch() or "stable"
                ref = place.fetch_remote_ref_sync("flathub", F.RefKind.APP, app, None, branch, self.stop)
                txn.add_install("flathub", ref.format_ref(), None)
                found.add(app)
            return found
        for r in place.list_installed_refs(self.stop):
            if self.ids and r.get_name() not in self.ids:
                continue
            found.add(r.get_name())
            if self.what == "uninstall":
                txn.add_uninstall(r.format_ref())
                continue
            try:
                txn.add_update(r.format_ref(), None, None)
            except self.GLib.Error as e:
                if not e.matches(F.Error.quark(), F.Error.REMOTE_NOT_FOUND):        # installed from a file: it has no updates
                    raise
        return found

    def places_for(self):
        if self.what != "install":
            return self.places
        have = [p for p in self.places if any(r.get_name() == "flathub" for r in p.list_remotes())]
        return have[:1]

    def work(self):
        """In a thread of its own: Flatpak's calls block, and the screen has to keep moving."""
        try:
            if self.what == "update":
                threading.Thread(target=self.versions, daemon=True).start()
            places, left = self.places_for(), set(self.ids)
            if not places:
                raise LookupError("Flathub isn't set up: flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo")
            for place in places:
                self.look_up(place)
                txn = self.F.Transaction.new_for_installation(place, self.stop)
                if len(self.places) > 1:
                    txn.add_default_dependency_sources()
                txn.set_include_unused_uninstall_ops(self.what != "install")
                found = self.fill(txn, place)
                left -= found
                if not found:
                    continue
                txn.connect("ready", self.ready)
                txn.connect("new-operation", self.operation)
                txn.connect("operation-done", lambda _t, op, *_: self.finished.append(op))
                txn.connect("operation-error", self.failed)
                txn.connect("choose-remote-for-ref", lambda _t, _for, _runtime, remotes: remotes.index("flathub") if "flathub" in remotes else 0)
                txn.connect("end-of-lifed-with-rebase", self.end_of_life)
                try:
                    txn.run(self.stop)
                except self.GLib.Error as e:
                    if self.answer is False:
                        return
                    if e.matches(self.F.Error.quark(), self.F.Error.ABORTED) and self.problems:     # said already
                        return
                    raise
            if left:
                raise LookupError(f"not installed: {', '.join(sorted(left))}")
        except (self.GLib.Error, LookupError) as e:
            if not self.stopped:
                self.problem(str(getattr(e, "message", e)))
        except Exception as e:  # noqa: BLE001 (it would vanish with the thread)
            self.problem(f"{type(e).__name__}: {e}")

    def problem(self, text, name=""):
        self.problems += 1
        self.log.write(f"error: {name} {text}\n")
        self.notes.append((red("✗"), f"{name}: {text}" if name else text))

    # ── what the library tells
    def ready(self, txn):
        ops = [op for op in txn.get_operations() if not op.get_is_skipped()]
        for op in ops:
            self.log.write(f"{op.get_operation_type().value_nick} {op.get_ref()}\n")
        if not ops:
            return True
        self.plan = ops
        self.answered.clear()
        self.planned.set()
        self.answered.wait()
        return self.answer

    def operation(self, _txn, op, progress, *_):
        T, ref = self.F.TransactionOperationType, self.F.Ref.parse(op.get_ref())
        word = {T.UPDATE: "Updating", T.UNINSTALL: "Removing"}.get(op.get_operation_type(), "Installing")
        self.done += 1

        def changed(*_):
            self.status = f"{word}  {self.name(ref)}" + (f"  {progress.get_progress()}%" if progress.get_progress() else "")
        changed()
        progress.set_update_frequency(200)
        progress.connect("changed", changed)

    def failed(self, _txn, op, error, _details):
        if error.matches(self.F.Error.quark(), self.F.Error.SKIPPED) or self.stop.is_cancelled():
            return True
        self.problem(error.message, self.name(self.F.Ref.parse(op.get_ref())))
        return self.what == "update"        # one that fails doesn't keep the others waiting

    def end_of_life(self, _txn, _remote, ref, reason, rebased, _ids):
        ref = self.F.Ref.parse(ref)
        if ref.get_kind() == self.F.RefKind.APP:
            self.notes.append((yellow("!"), f"{self.name(ref)} isn't maintained any more" + (f": {reason}" if reason else "")
                               + (f". It goes on as {rebased.split('/')[1]}" if rebased else "")))
        return False

    # ── the question
    def lists(self, metadata):
        """The permissions in an app's metadata, like Flathub's: {"filesystems": […], …, "talks to": […]}"""
        found = {}
        for key in ("shared", "sockets", "devices", "filesystems"):
            try:
                found[key] = [x for x in metadata.get_string_list("Context", key) if x and not x.startswith("!")]
            except (self.GLib.Error, AttributeError):
                found[key] = []
        found["talks to"] = []
        for group in ("Session Bus Policy", "System Bus Policy"):
            try:
                found["talks to"] += [k for k in metadata.get_keys(group)[0] if metadata.get_string(group, k) in ("talk", "own")]
            except (self.GLib.Error, AttributeError):
                pass
        return found

    def reach(self, op, name):
        """A line about what a new app can reach, or what an update adds."""
        T, now = self.F.TransactionOperationType, self.lists(op.get_metadata())
        if op.get_operation_type() == T.INSTALL:
            return f"{name} can reach: " + (" · ".join(access(now)) or "nothing outside its own folder")
        before = self.lists(op.get_old_metadata())
        more = {k: [x for x in v if x not in before[k]] for k, v in now.items()}
        if not any(more.values()):
            return ""
        words = access(more) or [f"{k} {', '.join(v)}" for k, v in more.items() if v]
        return f"{yellow('!')} {name} now also wants: " + " · ".join(re.sub(r"[^\x20-\x7e\x1b]", "", w) if "\n" in w else w for w in words)

    def ask(self):
        T, F = self.F.TransactionOperationType, self.F
        have = {r.format_ref(): r for p in self.places for r in p.list_installed_refs()}
        items, notes, apps, runtimes, size = [], [], 0, 0, 0
        for op in sorted(self.plan, key=lambda op: self.name(F.Ref.parse(op.get_ref())).lower()):
            ref, kind = F.Ref.parse(op.get_ref()), op.get_operation_type()
            app, mine, name = ref.get_kind() == F.RefKind.APP, have.get(op.get_ref()), self.name(ref)
            apps, runtimes, size = apps + app, runtimes + (not app), size + op.get_download_size()
            old = (mine.get_appdata_version() or "") if mine and app else ""
            new = self.new.get(f"{ref.get_name()}//{ref.get_branch()}", "") if app and kind == T.UPDATE else ""
            if kind == T.UNINSTALL:
                items.append((name, old or ("" if app else ref.get_branch()), "", "removed"))
            elif app:
                items.append((name, old if new and new != old else "", new, ""))
            else:
                items.append((name, "", ref.get_branch(), "runtime"))
            if app and kind != T.UNINSTALL and (line := self.reach(op, name)):
                notes.append(line)
        items.sort(key=lambda i: (i[3] == "runtime", i[3] != "removed", i[0].lower()))
        if len(items) > 8:                  # the plan names what has a note; here that's the runtimes
            items = [(n, o, v, "" if note == "runtime" else note or " ") for n, o, v, note in items]
        self.total = len(self.plan) if len(self.plan) > 1 else 0
        verb = VERBS[self.what][0]
        facts = [plural(apps, "app") if apps else "", plural(runtimes, "runtime") if runtimes else "", f"{human(size)} to download" if size else ""]
        return ask_plan(f"{verb} now?", "Flatpak" if self.what == "update" else verb, facts, items, notes=notes) is True

    # ── running
    def interrupt(self, *_):
        super().interrupt()
        self.stop.cancel()

    def run(self):
        signal.signal(signal.SIGINT, self.interrupt)
        self.status = {"update": "Checking Flatpak for updates"}.get(self.what, "Checking")
        worker = threading.Thread(target=self.work, daemon=True)
        worker.start()
        sys.stdout.write("\033[?25l")
        self.log.flush()
        errors = os.dup(2)                  # the library also writes to stderr itself: into the log with that
        os.dup2(self.log.fileno(), 2)
        try:
            while worker.is_alive():
                if self.planned.is_set():
                    self.planned.clear()
                    self.clear()
                    sys.stdout.write("\033[?25h")
                    self.asking, asked = True, time.time()
                    try:
                        self.answer = self.ask()
                    except KeyboardInterrupt:
                        print()
                        self.answer = False
                    except Exception as e:  # noqa: BLE001 (the worker is waiting: never leave it without an answer)
                        self.problem(f"{type(e).__name__}: {e}")
                        self.answer = False
                    self.asking = False
                    self.start += time.time() - asked
                    self.done, self.status = 0, "Starting"
                    sys.stdout.write("\033[?25l")
                    self.answered.set()
                self.draw()
                worker.join(0.1)
        finally:
            self.clear()
            sys.stdout.write("\033[?25h")
            sys.stdout.flush()
            self.log.close()
            os.dup2(errors, 2)
        with open(self.log_path, errors="replace") as f:
            if "Treating remote fetch error as non-fatal" in f.read():     # it carries on as if there were no updates
                self.problems += 1
                self.notes.append((red("✗"), "Couldn't ask for updates (no connection?), so some apps may have one"))
        return 130 if self.stopped else 1 if self.problems or self.answer is False else 0

    def finish(self, code):
        T, F = self.F.TransactionOperationType, self.F
        done = {}
        for op in self.finished:
            word = {T.UPDATE: "updated", T.UNINSTALL: "removed"}.get(op.get_operation_type(), "installed")
            ref = F.Ref.parse(op.get_ref())
            apps, runtimes = done.setdefault(word, ([], []))
            (apps if ref.get_kind() == F.RefKind.APP else runtimes).append(self.name(ref))
        what = []
        for word, (apps, runtimes) in done.items():
            named = ([", ".join(apps)] if len(apps) <= 3 else [plural(len(apps), "app")]) if apps else []
            what.append(f"{word} " + " and ".join(named + ([plural(len(runtimes), "runtime")] if runtimes else [])))
        if what:
            text = " · ".join(what)
            print(f"  {green('✓')} {text[0].upper()}{text[1:]}" + dim(f"   {took(time.time() - self.start)}"))
        for mark, text in dict.fromkeys(self.notes):
            print(f"  {mark} {text}")
        if self.stopped:
            print(dim("  Stopped." if what else "  Nothing changed."))
        elif self.answer is False:
            print(dim("  Nothing changed."))
        elif not what and not self.problems:
            print(f"  {green('✓')} Flatpak is up to date" if self.what == "update" else f"  {green('✓')} Nothing to do")


def main():
    args = sys.argv[1:]
    what, ids = args[0] if args else "", [a for a in args[1:] if a != "flathub"]
    if what not in VERBS or (what != "update" and not ids):
        print(__doc__.strip())
        return 2
    try:
        if not (sys.stdout.isatty() and sys.stderr.isatty()):
            raise ImportError
        view = Flatpaks(what, ids)
    except (ImportError, ValueError):       # no PyGObject, or no typelib
        os.execvp("flatpak", ["flatpak", *args])
    code = view.run()
    view.finish(code)
    return code


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        sys.exit(main())
    except KeyboardInterrupt:               # before or after run(), which has its own way with it
        print("\r\033[K\033[?25h")
        sys.exit(130)
