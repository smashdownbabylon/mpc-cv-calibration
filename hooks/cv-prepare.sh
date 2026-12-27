#!/bin/sh
# Hooky prepare for CV Calibration (hook folder 05-cv-prepare): runs the CV tile's own setup, `start.sh prepare`, which
# unpacks the app (checked against its payload.sha256), writes the correction table and creates the rings. Always exits 0:
# a missing or broken CV tile must not stop the other hooks; the CV hooks then load but stay off (they fail open).
# The tile can be on any drive: Hooky's own ($1) first, then the internal ones, then the connected ones.
L=""
for d in "${1:-}" ${CVCAL_INTERNAL:-/nvme /sdcard /data} "${CVCAL_MEDIA:-/media}"/*; do
  [ -n "$d" ] && [ -f "$d/Launchers/cv-calibration/start.sh" ] && { L=$d/Launchers/cv-calibration; break; }
done
[ -n "$L" ] || { echo "CV: no CV Calibration tile found; CV hooks load but stay off"; exit 0; }
echo "CV: tile $L"; cd "$L" && AZ0X_SCRIPT_SRCDIR="$L" sh "$L/start.sh" prepare || echo "CV: setup failed (rc $?); CV hooks load but stay off"
exit 0
