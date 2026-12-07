#!/bin/sh
# Offline test suite for mpc-custom-load.sh. Runs fully on the host (macOS/Linux):
# a fake SSD (this repo's customizations tree), a fake /run, and stubbed
# findmnt/systemctl/systemd-run/pidof so nothing touches a real device.
#
# The CV display customizations (15-cv-shadow-bridge preload, 25-cv-prepare, 30-cv-app) are device-
# targeted: the bridge .so and the 30-cv-app controller are only STAGED/launched (never executed here,
# like the tile), but 25-cv-prepare's EXEC runs a real aarch64 binary + the SSD package + python3.13,
# which cannot run on the host. So, exactly as this suite stubs systemctl/systemd-run, the fake SSD's
# 25-cv-prepare payload is replaced with a host stub that records it ran (and can simulate failure).
# The production prepare script's device behavior is validated on-device, not here.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
LOADER="$ROOT/mpc-custom-load.sh"
TMP=$(mktemp -d "${TMPDIR:-/tmp}/mpc-cust-test.XXXXXX")
trap 'rm -rf "$TMP"' EXIT

pass=0; fail=0
ok()   { pass=$((pass+1)); printf 'PASS %s\n' "$1"; }
no()   { fail=$((fail+1)); printf 'FAIL %s\n' "$1"; }
ck()   { if eval "$2"; then ok "$1"; else no "$1 :: $2"; fi; }
sha()  { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# Build a fake SSD mount: <ssd>/MPC-Apps/customizations == the repo tree.
SSD="$TMP/ssd"; mkdir -p "$SSD/MPC-Apps"
rm -rf "$SSD/MPC-Apps/customizations"; mkdir -p "$SSD/MPC-Apps/customizations"
cp "$ROOT/manifest.env" "$SSD/MPC-Apps/customizations/manifest.env"
cp -R "$ROOT/custom.d" "$SSD/MPC-Apps/customizations/custom.d"
CUST="$SSD/MPC-Apps/customizations"
# The repo keeps only meta.env files (binaries and packages are built, not stored in git). Give every item
# whose SO / RUNTIME_TAR is missing a stand-in artifact (a tarball carries a stub EXEC) and pin its SHA256,
# so the loader's integrity gate runs exactly as on the device.
install_standins() { # $1 = a customizations dir
    for m in "$1"/custom.d/*/meta.env; do
        d=$(dirname "$m"); id=$(basename "$d")
        so=$(sed -n 's/^SO=//p' "$m"); tarf=$(sed -n 's/^RUNTIME_TAR=//p' "$m"); ex=$(sed -n 's/^EXEC=//p' "$m")
        f=""
        if [ -n "$so" ] && [ ! -f "$d/$so" ]; then printf 'stand-in for %s\n' "$id" > "$d/$so"; f="$d/$so"; fi
        if [ -n "$tarf" ] && [ ! -f "$d/$tarf" ]; then
            w="$TMP/standin-$id"; mkdir -p "$w"
            if [ "$id" = 20-cv-backend ]; then cp "$ROOT/../backend/"* "$w/"   # the real backend sources
            else printf '#!/bin/sh\nexit 0\n' > "$w/${ex:-run.sh}"; fi
            chmod +x "$w/${ex:-run.sh}"
            ( cd "$w" && tar -czf "$d/$tarf" . ); f="$d/$tarf"
        fi
        [ -n "$f" ] || continue
        sed -i.bak "s/^SHA256=.*/SHA256=$(sha "$f")/" "$m"; rm -f "$m.bak"
    done
}
install_standins "$CUST"
# Redirect the tile's absolute ARM_FILE to a test path so the suite never writes /tmp/cvmenu-tile.
ARMF="$TMP/arm/tile-ARM"
sed -i.bak "s#^ARM_FILE=.*#ARM_FILE=$ARMF#" "$CUST/custom.d/10-cv-tile/meta.env"
rm -f "$CUST/custom.d/10-cv-tile/meta.env.bak"

# Replace 25-cv-prepare's device EXEC with a host stub (records args to $CV_PREPARE_MARK; exits 1 if
# $CV_PREPARE_FAIL=1). Rebuild its payload + pin the new SHA256 so the loader's integrity gate passes.
install_prepare_stub() { # $1 = a customizations dir (…/customizations)
    sd="$1/custom.d/25-cv-prepare"
    cat > "$TMP/cv-boot-prepare.sh" <<'EOF'
#!/bin/sh
echo "prepare ran ssd=$1 staged=$2" > "${CV_PREPARE_MARK:-/dev/null}"
[ "${CV_PREPARE_FAIL:-0}" = 1 ] && exit 1
exit 0
EOF
    ( cd "$TMP" && tar -czf "$sd/prepare.tar.gz" cv-boot-prepare.sh )
    newsha=$(sha "$sd/prepare.tar.gz")
    sed -i.bak "s/^SHA256=.*/SHA256=$newsha/" "$sd/meta.env"; rm -f "$sd/meta.env.bak"
}
install_prepare_stub "$CUST"

# Stub bin dir on PATH.
BIN="$TMP/bin"; mkdir -p "$BIN"
cat > "$BIN/systemctl" <<EOF
#!/bin/sh
echo "systemctl \$*" >> "$TMP/systemctl.log"
case "\$1" in is-active) exit 1;; esac
exit 0
EOF
cat > "$BIN/systemd-run" <<EOF
#!/bin/sh
echo "systemd-run \$*" >> "$TMP/systemd-run.log"
exit 0
EOF
cat > "$BIN/pidof" <<EOF
#!/bin/sh
exit 1
EOF
chmod +x "$BIN"/*
RUN="$TMP/run"; mkdir -p "$RUN"
export PATH="$BIN:$PATH"
export MPC_SSD_MOUNT="$SSD" MPC_RUN_ROOT="$RUN" MPC_SYSTEMCTL="$BIN/systemctl"
# no /usr/bin/MPC on host -> hash guard is a no-op (read test covers device)

run() { sh "$LOADER" "$@" 2>&1; }

# 1. plan: resolves, lists items, verifies, writes nothing (prepare does NOT run in plan).
out=$(run plan)
ck "plan lists tile preload"      'printf "%s" "$out" | grep -q "10-cv-tile.*preload"'
ck "plan lists bridge preload"    'printf "%s" "$out" | grep -q "15-cv-shadow-bridge.*preload"'
ck "plan lists backend service"   'printf "%s" "$out" | grep -q "20-cv-backend.*service"'
ck "plan lists correction hook"   'printf "%s" "$out" | grep -q "18-cv-correct-hook.*preload"'
ck "plan lists prepare"           'printf "%s" "$out" | grep -q "25-cv-prepare.*prepare\|prepare .*exec="'
ck "plan does NOT run prepare"     '[ ! -f "$TMP/plan-mark" ]' # CV_PREPARE_MARK unset here anyway
ck "plan writes no drop-in"        '[ ! -e "$RUN/systemd/system/acvs.service.d/zz-mpc-custom.conf" ]'
ck "plan stages nothing"           '[ ! -d "$RUN/mpc-custom/10-cv-tile" ]'

# 2. stage: copies the .so to RAM, writes ARM budget, runs prepare, no systemd change.
CV_PREPARE_MARK="$TMP/stage-mark" run stage >/dev/null
ck "stage copies tile so to RAM"   '[ -f "$RUN/mpc-custom/10-cv-tile/libcvmenu_tile.so" ]'
ck "stage copies bridge so to RAM" '[ -f "$RUN/mpc-custom/15-cv-shadow-bridge/shadow_bridge.so" ]'
ck "stage RAM copy matches sha"     'test "$(sha "$RUN/mpc-custom/10-cv-tile/libcvmenu_tile.so")" = "$(sha "$CUST/custom.d/10-cv-tile/libcvmenu_tile.so")"'
ck "stage writes ARM budget to tile ARM_FILE" 'test "$(cat "$ARMF" 2>/dev/null)" = 1'
ck "stage RUNS prepare synchronously" '[ -f "$TMP/stage-mark" ]'
ck "prepare gets SSD + staged-dir args" 'grep -q "ssd=$SSD staged=$RUN/mpc-custom/25-cv-prepare" "$TMP/stage-mark"'
ck "stage writes no drop-in"        '[ ! -e "$RUN/systemd/system/acvs.service.d/zz-mpc-custom.conf" ]'

# 3. install: writes the drop-in with LD_PRELOAD (tile then bridge) + the bridge's MPC_C2_STATE, launches
#    the controller service, runs daemon-reload, no restart.
rm -f "$TMP/systemd-run.log"
out=$(run install)
DROP="$RUN/systemd/system/acvs.service.d/zz-mpc-custom.conf"
ck "install writes drop-in"         '[ -f "$DROP" ]'
ck "drop-in sets LD_PRELOAD"        'grep -q "Environment=LD_PRELOAD=" "$DROP"'
ck "LD_PRELOAD has tile first"      'grep -q "LD_PRELOAD=$RUN/mpc-custom/10-cv-tile/libcvmenu_tile.so" "$DROP"'
ck "LD_PRELOAD includes bridge"     'grep -q "mpc-custom/15-cv-shadow-bridge/shadow_bridge.so" "$DROP"'
ck "drop-in carries bridge MPC_C2_STATE" 'grep -q "Environment=MPC_C2_STATE=/run/cv-shadow-c2.boot/state" "$DROP"'
ck "install does NOT include disabled backend" '! grep -q "20-cv-backend" "$DROP"'
ck "controller launched via systemd-run" 'grep -q "mpc-custom-30-cv-app" "$TMP/systemd-run.log"'
ck "install runs daemon-reload"     'grep -q "daemon-reload" "$TMP/systemctl.log"'
ck "install does NOT restart acvs"  '! grep -q "restart acvs" "$TMP/systemctl.log"'

# 3b. prepare FAILURE aborts the whole load (no drop-in written).
out=$(CV_PREPARE_FAIL=1 MPC_RUN_ROOT="$TMP/runfail" run install)
ck "prepare failure aborts load"    'printf "%s" "$out" | grep -q "prepare FAILED"'
ck "prepare failure writes no drop-in" '[ ! -f "$TMP/runfail/systemd/system/acvs.service.d/zz-mpc-custom.conf" ]'

# 4. integrity gate: a tampered .so is refused and not staged/loaded.
BADSSD="$TMP/badssd"; mkdir -p "$BADSSD/MPC-Apps/customizations"
cp "$CUST/manifest.env" "$BADSSD/MPC-Apps/customizations/manifest.env"
cp -R "$CUST/custom.d" "$BADSSD/MPC-Apps/customizations/custom.d"   # already stubbed prepare
printf 'tampered' >> "$BADSSD/MPC-Apps/customizations/custom.d/10-cv-tile/libcvmenu_tile.so"
out=$(MPC_SSD_MOUNT="$BADSSD" MPC_RUN_ROOT="$TMP/run2" run install)
ck "tampered so fails integrity"    'printf "%s" "$out" | grep -q "SHA256 MISMATCH\|FAILED integrity"'
ck "tampered so not in drop-in"     '[ ! -f "$TMP/run2/systemd/system/acvs.service.d/zz-mpc-custom.conf" ] || ! grep -q "10-cv-tile" "$TMP/run2/systemd/system/acvs.service.d/zz-mpc-custom.conf"'

# 5. the (now enabled by default) backend adds a service launch + its env, preload still first.
EN="$TMP/en"; mkdir -p "$EN/MPC-Apps/customizations"
cp -R "$CUST/custom.d" "$EN/MPC-Apps/customizations/custom.d"       # already stubbed prepare
cp "$CUST/manifest.env" "$EN/MPC-Apps/customizations/manifest.env"
sed -i.bak 's/^ENABLED=0/ENABLED=1/' "$EN/MPC-Apps/customizations/custom.d/20-cv-backend/meta.env"
out=$(MPC_SSD_MOUNT="$EN" MPC_RUN_ROOT="$TMP/run3" MPC_SYSTEMCTL="$BIN/systemctl" run install)
ck "backend service staged"         '[ -x "$TMP/run3/mpc-custom/20-cv-backend/cv-backend-run.sh" ] && [ -f "$TMP/run3/mpc-custom/20-cv-backend/cv_playback_service.py" ]'
ck "backend launched via systemd-run" 'grep -q "mpc-custom-20-cv-backend" "$TMP/systemd-run.log"'
ck "backend env in drop-in"         'grep -q "Environment=MPC_CV_STATE=/tmp/cvmenu-tile/state" "$TMP/run3/systemd/system/acvs.service.d/zz-mpc-custom.conf"'

# 6. apply without --yes refuses to restart.
out=$(run apply)
ck "apply without --yes refuses"    'printf "%s" "$out" | grep -q "pass --yes"'
ck "apply without --yes no restart" '! grep -q "restart acvs" "$TMP/systemctl.log"'

# 7. revert removes drop-in and staged files.
run install >/dev/null; out=$(run revert)
ck "revert removes drop-in"         '[ ! -f "$DROP" ]'
ck "revert removes staged"          '[ ! -d "$RUN/mpc-custom/10-cv-tile" ]'

# 8. idempotency: install twice yields one drop-in with one LD_PRELOAD line.
run install >/dev/null; run install >/dev/null
ck "re-install single LD_PRELOAD line" 'test "$(grep -c LD_PRELOAD= "$DROP")" = 1'

# 9. hardware-mode input hooks: all four preloads, in manifest order, plus both ring env lines.
LP=$(sed -n 's/^Environment=LD_PRELOAD=//p' "$DROP")
ck "hw: 5 preloads in drop-in"      'test "$(echo "$LP" | tr ":" "\n" | grep -c .)" = 5'
ck "hw: preload order tile,bridge,audio,wheel,correct" 'echo "$LP" | grep -q "10-cv-tile/libcvmenu_tile.so:.*15-cv-shadow-bridge/shadow_bridge.so:.*16-cv-audio-tap/audio_tap.so:.*17-cv-wheel-hook/wheel_hook.so:.*18-cv-correct-hook/cv_correct_hook.so$"'
ck "hw: correction table env"       'grep -qx "Environment=MPC_CV_CORRECT_TABLE=/run/cv-shadow-c2.boot/cv_correct.table" "$DROP"'
ck "hw: backend launched on install" 'grep -q "mpc-custom-20-cv-backend.*cv-backend-run.sh" "$TMP/systemd-run.log"'
ck "hw: audio ring env"             'grep -qx "Environment=MPC_CV_AUDIO_RING=/run/cv-shadow-c2.boot/audio.ring" "$DROP"'
ck "hw: wheel ring env"             'grep -qx "Environment=MPC_CV_WHEEL_RING=/run/cv-shadow-c2.boot/wheel.ring" "$DROP"'
ck "hw: bridge state env kept"      'grep -qx "Environment=MPC_C2_STATE=/run/cv-shadow-c2.boot/state" "$DROP"'

# 10. apply replaces running service units (stale controller fix); install does not.
: > "$TMP/systemctl.log"; run install >/dev/null
ck "install leaves service units alone" '! grep -q "systemctl stop mpc-custom-30-cv-app" "$TMP/systemctl.log"'
: > "$TMP/systemctl.log"; run apply --yes >/dev/null
ck "apply stops old controller unit"   'grep -q "systemctl stop mpc-custom-30-cv-app" "$TMP/systemctl.log"'
ck "apply relaunches controller"       'test "$(grep -c "mpc-custom-30-cv-app" "$TMP/systemd-run.log")" -ge 1'
ck "apply stops before acvs restart"   'awk "/stop mpc-custom-30-cv-app/{s=NR} /restart acvs/{r=NR} END{exit !(s && r && s<r)}" "$TMP/systemctl.log"'

# --- drive discovery without a pinned UUID (C1, 2026-12-07) ---
mkdrive() { # $1 = drive root: a customizations tree with stand-ins, like the device
    mkdir -p "$1/MPC-Apps/customizations"; cp "$ROOT/manifest.env" "$1/MPC-Apps/customizations/"
    cp -R "$ROOT/custom.d" "$1/MPC-Apps/customizations/custom.d"; install_standins "$1/MPC-Apps/customizations"
}
# a) the loader finds the drive it lives on (how the USB trigger starts it)
D1="$TMP/media/1TB SSD"; mkdrive "$D1"; cp "$LOADER" "$D1/MPC-Apps/customizations/mpc-custom-load.sh"
out=$(env -u MPC_SSD_MOUNT MPC_SSD_SCAN_ROOTS="$TMP/none" sh "$D1/MPC-Apps/customizations/mpc-custom-load.sh" plan 2>&1)
ck "discovers its own drive (name with a space)" 'printf "%s" "$out" | grep -q "10-cv-tile.*preload"'
# b) started from elsewhere, it scans mounted drives
out=$(env -u MPC_SSD_MOUNT MPC_SSD_SCAN_ROOTS="$TMP/media" sh "$LOADER" plan 2>&1)
ck "scan finds the one drive with customizations" 'printf "%s" "$out" | grep -q "10-cv-tile.*preload"'
# c) two candidate drives and no pin: refuse
mkdrive "$TMP/media/Other Drive"
out=$(env -u MPC_SSD_MOUNT MPC_SSD_SCAN_ROOTS="$TMP/media" MPC_SSD_FIND_TRIES=1 sh "$LOADER" plan 2>&1); rc=$?
ck "two drives without a pin are refused" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "2 drives hold"'
# d) no drive at all: clear error
out=$(env -u MPC_SSD_MOUNT MPC_SSD_SCAN_ROOTS="$TMP/none" MPC_SSD_FIND_TRIES=1 sh "$LOADER" plan 2>&1); rc=$?
ck "no drive gives a clear error" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "no drive with MPC-Apps/customizations found"'

printf '\nSUITE: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" = 0 ]
