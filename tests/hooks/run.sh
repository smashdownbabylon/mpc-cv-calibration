#!/bin/sh
# Offline test of hooks/cv-prepare.sh: which tile it finds, and that it never stops the other hooks from loading.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d); T=$(cd "$T" && pwd); trap 'rm -rf "$T"' EXIT; pass=0; fail=0
ck() { if eval "$2"; then pass=$((pass+1)); echo "PASS $1"; else fail=$((fail+1)); echo "FAIL $1 :: $out"; fi; }
tile() { mkdir -p "$1/Launchers/cv-calibration"; printf '#!/bin/sh\necho "ran $AZ0X_SCRIPT_SRCDIR $1"; exit %s\n' "${2:-0}" > "$1/Launchers/cv-calibration/start.sh"; }
run() { out=$(CVCAL_INTERNAL="$T/nvme" CVCAL_MEDIA="$T/media" sh "$ROOT/hooks/cv-prepare.sh" "$T/media/My SSD" "$T/ram" 2>&1); rc=$?; }
mkdir -p "$T/media/My SSD" "$T/nvme"
run; ck "no tile: says so, exit 0" '[ $rc = 0 ] && echo "$out" | grep -q "no CV Calibration tile found"'
tile "$T/media/USB"; run; ck "tile on any connected drive" 'echo "$out" | grep -q "ran $T/media/USB/Launchers/cv-calibration prepare"'
tile "$T/nvme"; run; ck "internal drive before connected ones" 'echo "$out" | grep -q "ran $T/nvme/Launchers/cv-calibration prepare"'
tile "$T/media/My SSD"; run; ck "Hooky's own drive first (space in its name)" 'echo "$out" | grep -q "ran $T/media/My SSD/Launchers/cv-calibration prepare"'
tile "$T/media/My SSD" 1; run; ck "failing setup: reported, exit 0" '[ $rc = 0 ] && echo "$out" | grep -q "setup failed"'
printf '\nHOOKS: %d passed, %d failed\n' $pass $fail; [ $fail = 0 ]
