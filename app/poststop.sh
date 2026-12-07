#!/bin/sh
# Called by systemd after the temporary UI stops, including failed startup.
set -u
D=${1:?session}
case "$D" in /run/cv-shadow-c2.*) ;; *) exit 1;; esac
[ -x "$D/shadow_ctl" ] && [ -f "$D/state" ] || exit 0
"$D/shadow_ctl" "$D/state" deactivate >/dev/null 2>&1 || :
echo UI_STOPPED >> "$D/guard.log"
