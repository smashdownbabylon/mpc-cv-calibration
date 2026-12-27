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
    so audio_tap.so       -I"$N/hardware" "$N/hardware/audio_tap.c" -ldl -pthread
    so cv_correct_hook2.so -I"$N/correct" "$N/correct/cv_correct_hook2.c" -ldl 
    # helper programs
    gcc $W -o "$O/touch_helper"   -I"$N/display" "$N/display/touch_helper.c" "$N/display/touch_decoder.c"
    gcc $W -o "$O/audio_control"  -I"$N/hardware" "$N/hardware/audio_control.c" -lm
    gcc $W -o "$O/wheel_control"  -I"$N/hardware" "$N/hardware/wheel_control.c"
    gcc $W -o "$O/pitch_native"   "$N/hardware/pitch_native.c" -lm
    gcc $W -o "$O/cv_notes"       "$N/hardware/cv_notes.c" -lasound
    gcc $W -o "$O/cv1_write"      "$N/hardware/cv1_write.c"
    gcc $W -o "$O/midi_fd_info"   "$N/hardware/midi_fd_info.c"
    gcc $W -o "$O/cv_correct_ctl2" -I"$N/correct" "$N/correct/cv_correct_ctl2.c"
    gcc $W -o "$O/overlay_owner"  -I/usr/include/libdrm "$N/overlay/overlay_owner.c" -ldrm   # the app on an overlay plane above MPC
    ( cd "$O" && sha256sum $(ls | grep -v SHA256SUMS) > SHA256SUMS )
}

device() {
    docker build -q -t "$IMAGE" -f "$ROOT/tools/Dockerfile.build" "$ROOT/tools" >/dev/null
    docker run --rm --platform linux/arm64 -v "$ROOT":/src -u "$(id -u):$(id -g)" "$IMAGE" sh tools/build.sh _native
    cat "$ROOT/build/aarch64/SHA256SUMS"
}

host() { # host tools used by the Python tests (tests/python/test_active.py)
    O="$ROOT/build/host"; mkdir -p "$O"
    ${CC:-cc} $W -I"$N/correct" -o "$O/cv_correct_ctl2" "$N/correct/cv_correct_ctl2.c"
    echo "host tools -> build/host"
}

case "${1:-device}" in _native) native ;; device) device ;; host) host ;; all) device; host ;; *) echo "usage: $0 [device|host|all]"; exit 2 ;; esac
