#!/bin/sh
# MPC XL (native 3.10.1.12) — boot trigger for ALL SSD customizations (operating mode, 2 Dec 2026).
# Lives at the ROOT of a USB stick. MPC's Developer Mode (Enhancements.DeveloperPanel=1) offers to run an
# unsigned autorun.sh from an attached drive; tap to run. It finds the drive holding MPC-Apps/customizations and runs
# the customizations loader's `apply --yes` ONCE: every enabled item in custom.d/ is staged to RAM, the
# acvs drop-in is written to /run, and MPC restarts with all preloads/services. Nothing persistent on the
# rootfs changes; a power cycle (or a crash-restart, by the one-shot ARM budget) returns MPC to stock.
#   Loop-safe: if the running MPC already has the loader's preloads mapped, it does nothing.
#   Detached: the loader runs as a transient systemd unit, so MPC's restart cannot cut it off.
#   Result: <stick>/mpc-custom-result.txt (also /run/mpc-custom-usb-trigger.log).
set -u
SSD_UUID=""   # optional: set to your drive's filesystem UUID if more than one drive holds MPC-Apps/customizations
CUST=MPC-Apps/customizations
here=$(cd "$(dirname "$0")" 2>/dev/null && pwd || echo /run)
log=/run/mpc-custom-usb-trigger.log
result="$here/mpc-custom-result.txt"
say(){ printf '%s %s\n' "$(date '+%F %T' 2>/dev/null)" "$*" | tee -a "$log" >> "$result" 2>/dev/null || printf '%s\n' "$*" >> "$log"; }
: > "$result" 2>/dev/null || true
say "usb-trigger v2 (stick: $here)"

p=$(pidof MPC 2>/dev/null | awk '{print $1}')
if [ -n "$p" ] && grep -q /run/mpc-custom/ "/proc/$p/maps" 2>/dev/null; then
    say "MPC pid $p already runs the customizations; nothing to do."; exit 0
fi

m=""; i=0
while [ "$i" -lt 40 ]; do
    if [ -n "$SSD_UUID" ]; then m=$(findmnt -n -o TARGET -S "UUID=$SSD_UUID" 2>/dev/null || true)
    else
        n=0; m=""
        for c in /media/* /media/*/* /run/media/*/* /mnt/*; do   # globs keep names with spaces intact
            [ -f "$c/$CUST/mpc-custom-load.sh" ] || continue; m=$c; n=$((n+1))
        done
        [ "$n" -gt 1 ] && { say "ERROR: $n drives hold $CUST; set SSD_UUID in this file. MPC stays stock."; exit 1; }
    fi
    [ -n "$m" ] && break; sleep .25; i=$((i+1))
done
[ -n "$m" ] || { say "ERROR: no drive with $CUST found${SSD_UUID:+ (UUID $SSD_UUID)}; MPC stays stock."; exit 1; }
loader="$m/$CUST/mpc-custom-load.sh"
[ -f "$loader" ] || { say "ERROR: loader not found at $loader; MPC stays stock."; exit 1; }

systemctl reset-failed mpc-custom-apply 2>/dev/null || true
if systemd-run --quiet --unit=mpc-custom-apply --collect /bin/sh -c 'sh "$1" apply --yes >> /run/mpc-custom-usb-trigger.log 2>&1; echo "loader rc=$?" >> /run/mpc-custom-usb-trigger.log' _ "$loader"; then
    say "loader started (unit mpc-custom-apply): installing customizations; MPC restarts once."
else
    say "systemd-run unavailable; running loader inline."; sh "$loader" apply --yes >> "$log" 2>&1; say "loader rc=$?"
fi
# Report the outcome onto the stick once the new MPC is up (bounded wait).
i=0; while [ "$i" -lt 90 ]; do
    sleep 1; i=$((i+1)); q=$(pidof MPC 2>/dev/null | awk '{print $1}')
    if [ -n "$q" ] && [ "$q" != "$p" ] && grep -q /run/mpc-custom/ "/proc/$q/maps" 2>/dev/null; then
        sleep 3; say "OK: MPC pid $q runs the customizations ($(grep -c /run/mpc-custom/ /proc/$q/maps) preload mappings)."
        sh "$loader" status >> "$result" 2>&1 || true; exit 0
    fi
done
say "WARNING: no customized MPC after 90 s; see /run/mpc-custom-usb-trigger.log"; exit 1
