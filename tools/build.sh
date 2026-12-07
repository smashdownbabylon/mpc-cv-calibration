#!/bin/sh
# Build the native binaries.
#   tools/build.sh [device]   MPC XL binaries (aarch64, glibc <= 2.31) in Docker -> build/aarch64/ + SHA256SUMS
#   tools/build.sh host       host tools for the test suites -> build/host/
#   tools/build.sh all        both
# Inside the container this script is run as: tools/build.sh _native
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd); N="$ROOT/native"
W="-std=gnu11 -O2 -Wall -Wextra -Wno-unused-parameter -fno-omit-frame-pointer -I$N/include"
IMAGE=mpc-cv-calibration-build:bullseye

native() { # runs inside the build container (or on any aarch64 Linux with the -dev packages)
    O="$ROOT/build/aarch64"; rm -rf "$O"; mkdir -p "$O"
    LD="-Wl,-z,now -Wl,--build-id=sha1"
    so() { out=$1; shift; gcc $W -fPIC -shared -o "$O/$out" "$@" $LD -Wl,-soname,"$out"; }
    # in-process preloads
    # the tile and its selftest use clang (naked functions, as in the original zig/clang builds)
    # (each source is compiled to a fixed object path first: clang otherwise records a random temporary
    #  object name for tile.S, and the build is not reproducible)
    OB="$ROOT/build/obj"; rm -rf "$OB"; mkdir -p "$OB"
    for src in tile.c tile.S patch.c; do
        clang $W -fPIC -fvisibility=hidden -fasynchronous-unwind-tables -I"$N/tile" -c -o "$OB/$src.o" "$N/tile/$src"; done
    clang $W -fPIC -fvisibility=hidden -fasynchronous-unwind-tables -DCVT_SELFTEST -I"$N/tile" -c -o "$OB/tile.test.o" "$N/tile/tile.c"
    clang $W -fasynchronous-unwind-tables -I"$N/tile" -c -o "$OB/tile_selftest.o" "$N/tile/tile_selftest.c"
    clang -shared -o "$O/libcvmenu_tile.so" "$OB/tile.c.o" "$OB/tile.S.o" "$OB/patch.c.o" -ldl $LD -Wl,-soname,libcvmenu_tile.so
    so shadow_bridge.so   -I"$N/display" "$N/display/shadow_bridge.c" "$N/display/atomic_bridge.c" -ldl -pthread
    so audio_tap.so       -I"$N/hardware" "$N/hardware/audio_tap.c" -ldl -pthread
    so wheel_hook.so      -I"$N/hardware" "$N/hardware/wheel_hook.c" -ldl -pthread
    so cv_correct_hook.so -I"$N/correct" "$N/correct/cv_correct_hook.c" -ldl
    # helper programs
    gcc $W -o "$O/shadow_ctl"     "$N/display/shadow_ctl.c"
    gcc $W -o "$O/dynamic_owner"  -I"$N/display" -I/usr/include/libdrm "$N/display/dynamic_owner.c" -ldrm
    gcc $W -o "$O/touch_helper"   -I"$N/display" "$N/display/touch_helper.c" "$N/display/touch_decoder.c"
    gcc $W -o "$O/audio_control"  -I"$N/hardware" "$N/hardware/audio_control.c" -lm
    gcc $W -o "$O/wheel_control"  -I"$N/hardware" "$N/hardware/wheel_control.c"
    gcc $W -o "$O/pitch_native"   "$N/hardware/pitch_native.c" -lm
    gcc $W -o "$O/cv_notes"       "$N/hardware/cv_notes.c" -lasound
    gcc $W -o "$O/cv1_write"      "$N/hardware/cv1_write.c"
    gcc $W -o "$O/midi_fd_info"   "$N/hardware/midi_fd_info.c"
    gcc $W -o "$O/cv_correct_ctl" -I"$N/correct" "$N/correct/cv_correct_ctl.c"
    clang -o "$O/cvmenu_tile_selftest" "$OB/tile_selftest.o" "$OB/tile.test.o" "$OB/tile.S.o" "$OB/patch.c.o" -ldl
    ( cd "$O" && sha256sum $(ls | grep -v SHA256SUMS) > SHA256SUMS )
}

device() {
    docker build -q -t "$IMAGE" -f "$ROOT/tools/Dockerfile.build" "$ROOT/tools" >/dev/null
    docker run --rm --platform linux/arm64 -v "$ROOT":/src -u "$(id -u):$(id -g)" "$IMAGE" sh tools/build.sh _native
    cat "$ROOT/build/aarch64/SHA256SUMS"
}

host() { # host tools used by the Python tests (tests/python/test_service.py)
    O="$ROOT/build/host"; mkdir -p "$O"
    ${CC:-cc} $W -I"$N/correct" -o "$O/cv_correct_ctl" "$N/correct/cv_correct_ctl.c"
    echo "host tools -> build/host"
}

case "${1:-device}" in _native) native ;; device) device ;; host) host ;; all) device; host ;; *) echo "usage: $0 [device|host|all]"; exit 2 ;; esac
