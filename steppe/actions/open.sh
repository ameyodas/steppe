#!/bin/bash
# Show one of Steppe's own cards, or hide it if it's open: steppe open clipboard (the shortcuts use this).
#   steppe open clipboard|wallpapers|snippets|characters|ask|shelf|widget
# They're all running already, hidden, so this only tells one to show itself (~10 ms, where starting it
# takes 250 or more); one that isn't running is started. "bus": it's told over D-Bus, "sig": with SIGUSR1.
#   name       how  who (bus: dev.steppe.WHO, sig: WHO.service)   its command
APPS='
clipboard    bus  ClipboardManager   clipboard
wallpapers   bus  WallpaperPicker    wallpaper-picker
snippets     bus  Snippets           snippets
ask          sig  ask-claude         ask-claude
characters   sig  char-picker        char-picker
shelf        sig  shelf              shelf
widget       sig  sysmon-widget      sysmon-widget
'
while read -r name how who cmd; do
    [ -n "$1" ] && [ "$name" = "$1" ] && break
done <<<"$APPS"
if [ -z "$name" ]; then
    echo "usage: steppe open $(awk 'NF { printf "%s%s", s, $1; s = "|" }' <<<"$APPS")" >&2
    exit 2
fi

if [ "$how" = bus ]; then
    busctl --user -q call "dev.steppe.$who" "/dev/steppe/$who" org.freedesktop.Application Activate 'a{sv}' 0 2>/dev/null && exit
    exec steppe "$cmd"
fi
systemctl --user is-active -q "$who.service" && exec systemctl --user kill --kill-whom=main -s USR1 "$who.service"
[ "$who" = ask-claude ] && exec steppe "$cmd"       # opens on its own; the rest only live as a service
systemctl --user start "$who.service" || exit
[ "$who" = sysmon-widget ] && exit                  # it shows itself when it starts
# the others start hidden, and a signal before they listen for it would end them
bus=dev.steppe.$([ "$who" = shelf ] && echo Shelf || echo CharPicker)
for _ in {1..40}; do busctl --user status "$bus" >/dev/null 2>&1 && break; sleep 0.1; done
sleep 0.5
exec systemctl --user kill --kill-whom=main -s USR1 "$who.service"
