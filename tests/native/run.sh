#!/bin/sh
# Native unit and mock tests. They need Linux (aarch64) headers, so on macOS this re-runs itself inside the
# build container (tools/Dockerfile.build). Expects build/aarch64/ from `tools/build.sh`.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd); N="$ROOT/native"
if [ "$(uname -s)-$(uname -m)" != Linux-aarch64 ] || [ "${FORCE_DOCKER:-0}" = 1 ]; then
    docker build -q -t mpc-cv-calibration-build:bullseye -f "$ROOT/tools/Dockerfile.build" "$ROOT/tools" >/dev/null || exit 1
    exec docker run --rm --platform linux/arm64 -v "$ROOT":/src mpc-cv-calibration-build:bullseye sh tests/native/run.sh
fi
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
pass=0; fail=0
ok(){ pass=$((pass+1)); echo "PASS $1"; }; no(){ fail=$((fail+1)); echo "FAIL $1"; }
W="-std=gnu11 -O1 -g -Wall -Wextra -Wno-unused-parameter -I$N/include"
SAN="-fsanitize=address,undefined"

# playback-correction hook: map lookup, enable/bypass, message rewriting
gcc $W -I"$N/correct" -DCVC_TEST -o "$T/test_hook" "$N/correct/test_hook.c" "$N/correct/cv_correct_hook.c" -ldl \
  && "$T/test_hook" > "$T/hook.out"; rc=$?; tail -n 1 "$T/hook.out"; [ $rc = 0 ] && ok "correction hook unit tests" || no "correction hook unit tests"

# touch decoder (sanitizers on)
gcc $W $SAN -I"$N/display" -o "$T/test_decoder" "$N/display/touch_decoder.c" "$N/display/test_decoder.c" \
  && "$T/test_decoder" >/dev/null && ok "touch decoder" || no "touch decoder"

# touch helper against a mock input driver: the happy path, then every failure is rejected with cleanup
gcc $W $SAN -I"$N/display" -DCV_TOUCH_MOCK -o "$T/touch_mock" "$N/display/touch_helper.c" "$N/display/touch_decoder.c" "$N/display/mock_driver.c" || no "touch helper mock build"
out=$("$T/touch_mock" --approved-touch-test 3 2>&1)
printf '%s\n' "$out" | grep -q '^READY 0 2047 0 2047$' && printf '%s\n' "$out" | grep -q '^D 0 100 200$' \
  && printf '%s\n' "$out" | grep -q 'MOCK grabbed=1 released=1 closed=1' && ok "touch helper mock: normal" || no "touch helper mock: normal"
# the limit the app itself passes (app/native_ui_process.py; 0 = until stopped) must be accepted
arg=$(sed -n "s/.*'--approved-touch-test','\([0-9]*\)'.*/\1/p" "$ROOT/app/native_ui_process.py" | head -n 1)
out=$(timeout 3 "$T/touch_mock" --approved-touch-test "${arg:-missing}" 2>&1)
[ -n "$arg" ] && printf '%s\n' "$out" | grep -q '^READY 0 2047 0 2047$' && ok "touch helper mock: app's limit ($arg) accepted" || no "touch helper mock: app's limit (${arg:-missing})"
# a dropped or ambiguous stream cancels the gesture (C) and resynchronizes instead of exiting
out=$(CV_MOCK=drop "$T/touch_mock" --approved-touch-test 3 2>&1)
printf '%s\n' "$out" | grep -q '^C$' && printf '%s\n' "$out" | grep -q 'resynchronized' \
  && printf '%s\n' "$out" | grep -q 'MOCK grabbed=1 released=1 closed=1' && ok "touch helper mock: drop resynchronized" || no "touch helper mock: drop"
for s in wrong_name bad_caps busy_before grab_denied busy_after outside poll_error short_read release_fail; do
    out=$(CV_MOCK=$s "$T/touch_mock" --approved-touch-test 3 2>&1); rc=$?
    good=1; [ "$rc" -ne 0 ] || good=0
    case $s in busy_after|outside|poll_error|short_read|release_fail)
        printf '%s\n' "$out" | grep -q 'MOCK grabbed=1 released=1 closed=1' || good=0;; esac
    [ $good = 1 ] && ok "touch helper mock: $s rejected" || no "touch helper mock: $s"
done

# display bridge (drmIoctl interposer) against a fake libdrm
gcc $W -DC2_TEST -fPIC -shared -I"$N/display" -o "$T/shadow_bridge_test.so" "$N/display/shadow_bridge.c" "$N/display/atomic_bridge.c" -ldl -pthread \
 && gcc $W -fPIC -shared -I"$N/display" -o "$T/fake_drm.so" "$N/display/fake_drm.c" \
 && gcc $W -I"$N/display" -o "$T/test_interposer" "$N/display/test_interposer.c" -L"$T" -Wl,-rpath,"$T" -l:fake_drm.so -pthread \
 && LD_PRELOAD="$T/shadow_bridge_test.so" "$T/test_interposer" >/dev/null && ok "display bridge interposer" || no "display bridge interposer"

# menu tile install gate: SHA-256 vectors, hook-site hash mismatch refused
gcc $W $SAN -I"$N/tile" -o "$T/test_patch_gate" "$N/tile/test_patch_gate.c" "$N/tile/patch.c" \
  && "$T/test_patch_gate" > "$T/gate.out"; rc=$?; tail -n 1 "$T/gate.out"; [ $rc = 0 ] && ok "menu tile install gate" || { cat "$T/gate.out"; no "menu tile install gate"; }

# menu tile: patch/unpatch on stand-in functions (built by tools/build.sh)
if [ -x "$ROOT/build/aarch64/cvmenu_tile_selftest" ]; then
    "$ROOT/build/aarch64/cvmenu_tile_selftest" > "$T/tile.out"; rc=$?; tail -n 1 "$T/tile.out"; [ $rc = 0 ] && ok "menu tile selftest" || no "menu tile selftest"
else no "menu tile selftest (run tools/build.sh first)"; fi

printf '\nNATIVE: %d passed, %d failed\n' $pass $fail; [ $fail = 0 ]
