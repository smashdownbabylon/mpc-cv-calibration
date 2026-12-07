#!/bin/sh
# Build the release package from build/aarch64 (run tools/build.sh first) and the sources.
#   tools/package.sh [version]     -> build/package/MPC-Apps/customizations/  (the folder to copy to a drive)
#                                     build/release/mpc-cv-calibration-<version>.zip (+ .sha256)
# Runs inside the pinned official Python image (tools/third-party.env) on arm64, so the bundled CPython is that
# image's own /usr/local. Needs Docker and network access (image pull, Pillow wheel from PyPI, hash-checked).
# Output is reproducible: fixed file order, owners and times (SOURCE_DATE_EPOCH = last commit time).
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
. "$ROOT/tools/third-party.env"

assemble() { # inside the container, in /src
    B=build/package; W=$B/work; CT=$B/MPC-Apps/customizations; BIN=build/aarch64
    rm -rf "$B"; mkdir -p "$W" "$CT"
    tgz() { # $1 = output, $2 = directory: deterministic ./-prefixed GNU tar (no sparse files), gzip -n
        tar --sort=name --mtime="@$SOURCE_DATE_EPOCH" --owner=0 --group=0 --numeric-owner --format=gnu \
            -C "$2" -cf - . | gzip -9n > "$1"; }
    pin() { # $1 = item id, $2 = artifact file: write its SHA-256 into the item's meta.env
        h=$(sha256sum "$CT/custom.d/$1/$2" | cut -d' ' -f1)
        sed -i "s/^SHA256=.*/SHA256=$h/" "$CT/custom.d/$1/meta.env"; echo "  $1: $2 $h"; }

    # 1. app package: the session folder that 25-cv-prepare unpacks into /run/cv-shadow-c2.boot
    A=$W/app-runtime; mkdir -p "$A/runtime/bin" "$A/runtime/lib" "$A/vendor"
    cp app/*.py app/touch.affine app/poststop.sh "$A/"
    for f in shadow_ctl dynamic_owner touch_helper audio_control wheel_control pitch_native cv_notes cv1_write \
             midi_fd_info cv_correct_ctl audio_tap.so wheel_hook.so shadow_bridge.so; do cp "$BIN/$f" "$A/"; done
    cp /usr/local/bin/python3.13 "$A/runtime/bin/"; cp /usr/local/lib/libpython3.13.so.1.0 "$A/runtime/lib/"
    tar -C /usr/local/lib -cf - --exclude=python3.13/test --exclude=python3.13/site-packages --exclude=__pycache__ \
        python3.13 | tar -C "$A/runtime/lib" -xf -
    echo "$PILLOW_REQ" > "$W/req.txt"
    pip download -q --disable-pip-version-check --no-deps --require-hashes --only-binary=:all: \
        --platform manylinux2014_aarch64 --python-version 3.13 --implementation cp --abi cp313 -r "$W/req.txt" -d "$W/wheels"
    python3 -m zipfile -e "$W"/wheels/pillow-*.whl "$A/vendor/"
    mkdir -p "$A/licenses"; cp LICENSE "$A/licenses/mpc-cv-calibration.txt"
    cp "$A/runtime/lib/python3.13/LICENSE.txt" "$A/licenses/cpython.txt"
    cp "$A"/vendor/pillow-*.dist-info/licenses/LICENSE "$A/licenses/pillow.txt"
    find "$A" -type d -exec chmod 755 {} +; find "$A" -type f -exec chmod 644 {} +
    chmod 755 "$A"/*.sh "$A/runtime/bin/python3.13" "$A"/shadow_ctl "$A"/dynamic_owner "$A"/touch_helper \
        "$A"/audio_control "$A"/wheel_control "$A"/pitch_native "$A"/cv_notes "$A"/cv1_write "$A"/midi_fd_info "$A"/cv_correct_ctl
    ( cd "$A" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum > SHA256SUMS )

    # 2. the customizations folder
    cp loader/mpc-custom-load.sh loader/manifest.env "$CT/"
    for d in loader/custom.d/*/; do id=$(basename "$d"); mkdir -p "$CT/custom.d/$id"; cp "$d"* "$CT/custom.d/$id/"; done
    echo "pins:"
    for x in 10-cv-tile:libcvmenu_tile.so 15-cv-shadow-bridge:shadow_bridge.so 16-cv-audio-tap:audio_tap.so \
             17-cv-wheel-hook:wheel_hook.so 18-cv-correct-hook:cv_correct_hook.so; do
        cp "$BIN/${x#*:}" "$CT/custom.d/${x%%:*}/"; pin "${x%%:*}" "${x#*:}"; done
    mkdir -p "$W/backend" "$W/controller" "$W/prepare"
    cp backend/* "$W/backend/"; cp loader/controller/* "$W/controller/"; chmod 755 "$W"/backend/*.sh "$W"/controller/*.sh
    tgz "$CT/custom.d/20-cv-backend/runtime.tar.gz" "$W/backend"; pin 20-cv-backend runtime.tar.gz
    tgz "$CT/custom.d/30-cv-app/app-ctl.tar.gz" "$W/controller"; pin 30-cv-app app-ctl.tar.gz
    tgz "$CT/custom.d/25-cv-prepare/app-runtime.tar.gz" "$A"
    sha256sum "$CT/custom.d/25-cv-prepare/app-runtime.tar.gz" | cut -d' ' -f1 > "$W/prepare/app-pkg.sha256"
    echo "  25-cv-prepare: app-runtime.tar.gz $(cat "$W/prepare/app-pkg.sha256") (checked by the prepare step)"
    cp loader/prepare/cv-boot-prepare.sh "$W/prepare/"; chmod 755 "$W/prepare/cv-boot-prepare.sh"
    tgz "$CT/custom.d/25-cv-prepare/prepare.tar.gz" "$W/prepare"; pin 25-cv-prepare prepare.tar.gz
    find "$B/MPC-Apps" -type d -exec chmod 755 {} +; find "$B/MPC-Apps" -type f -exec chmod 644 {} +
    chmod 755 "$CT/mpc-custom-load.sh"

    # 3. the release zip: customizations, trigger script, docs
    R=$W/release/mpc-cv-calibration-$VERSION; mkdir -p "$R/usb-trigger" "$R/docs"
    cp -R "$B/MPC-Apps" "$R/"; cp loader/usb-trigger/autorun.sh "$R/usb-trigger/"
    cp README.md LICENSE "$R/"; cp docs/*.md "$R/docs/"
    mkdir -p build/release; Z=build/release/mpc-cv-calibration-$VERSION.zip
    python3 - "$W/release" "$Z" <<'PY'
import os, sys, time, zipfile
src, out = sys.argv[1], sys.argv[2]
stamp = time.gmtime(max(int(os.environ["SOURCE_DATE_EPOCH"]), 315532800))[:6]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for d, ds, fs in os.walk(src):
        ds.sort()
        for f in sorted(fs):
            p = os.path.join(d, f); i = zipfile.ZipInfo(os.path.relpath(p, src), stamp)
            i.external_attr = (os.stat(p).st_mode & 0o777 | 0o100000) << 16; i.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(i, open(p, "rb").read())
PY
    ( cd build/release && sha256sum "$(basename "$Z")" > "$(basename "$Z").sha256" )
    rm -rf "$W"; echo "package: $B/MPC-Apps"; cat "build/release/mpc-cv-calibration-$VERSION.zip.sha256"
}

case "${1:-}" in
_assemble) assemble ;;
*)
    VERSION=${1:-$(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null || echo dev)}
    SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || echo 315532800)}
    [ -f "$ROOT/build/aarch64/SHA256SUMS" ] || { echo "run tools/build.sh first"; exit 1; }
    ( cd "$ROOT/build/aarch64" && sha256sum -c --quiet SHA256SUMS ) || { echo "build/aarch64 does not match its SHA256SUMS"; exit 1; }
    docker run --rm --platform linux/arm64 -v "$ROOT":/src -w /src -u "$(id -u):$(id -g)" -e HOME=/tmp \
        -e VERSION="$VERSION" -e SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" -e PILLOW_REQ="$PILLOW_REQ" \
        "$PYTHON_IMAGE" sh tools/package.sh _assemble ;;
esac
