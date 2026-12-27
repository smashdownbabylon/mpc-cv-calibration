#!/bin/sh
# Build the release package from build/aarch64 (run tools/build.sh first) and the sources.
#   tools/package.sh [version]  ->  build/package/ (Launchers/cv-calibration + MPC-Apps/hooks/...: copy both to a drive)
#                                   build/release/mpc-cv-calibration-<version>.zip (+ .sha256)
# Tile folder: launcher.json, button.png, start.sh, payload.tar.gz (+ payload.sha256, checked on every first tap).
# Runs inside the pinned official Python image (tools/third-party.env) on arm64; bundles that image's CPython and
# the hash-pinned Pillow wheel. Reproducible: fixed order, owners and times.
set -eu
ROOT=$(cd "$(dirname "$0")/.." && pwd)
. "$ROOT/tools/third-party.env"

assemble() { # inside the container, in /src
    B=build/package; W=$B/work; L=$B/Launchers/cv-calibration; BIN=build/aarch64
    rm -rf "$B"; mkdir -p "$W" "$L"; P=$W/payload; mkdir -p "$P/runtime/bin" "$P/runtime/lib" "$P/vendor" "$P/licenses"
    cp app/*.py app/touch.affine backend/cv_active.py backend/cv_playback_map.py "$P/"
    cp tile/env.sh tile/ui.sh tile/ui_stopped.sh tile/outputs.conf "$P/"
    for f in overlay_owner touch_helper cv_correct_ctl2 cv_correct_hook2.so \
             audio_tap.so audio_control pitch_native cv_notes cv1_write midi_fd_info wheel_control; do cp "$BIN/$f" "$P/"; done
    cp /usr/local/bin/python3.13 "$P/runtime/bin/"; cp /usr/local/lib/libpython3.13.so.1.0 "$P/runtime/lib/"
    tar -C /usr/local/lib -cf - --exclude=python3.13/test --exclude=python3.13/site-packages --exclude=__pycache__ \
        python3.13 | tar -C "$P/runtime/lib" -xf -
    echo "$PILLOW_REQ" > "$W/req.txt"
    pip download -q --disable-pip-version-check --no-deps --require-hashes --only-binary=:all: \
        --platform manylinux2014_aarch64 --python-version 3.13 --implementation cp --abi cp313 -r "$W/req.txt" -d "$W/wheels"
    python3 -m zipfile -e "$W"/wheels/pillow-*.whl "$P/vendor/"
    cp LICENSE "$P/licenses/mpc-cv-calibration.txt"; cp "$P/runtime/lib/python3.13/LICENSE.txt" "$P/licenses/cpython.txt"
    cp "$P"/vendor/pillow-*.dist-info/licenses/LICENSE "$P/licenses/pillow.txt"
    find "$P" -type d -exec chmod 755 {} +; find "$P" -type f -exec chmod 644 {} +
    chmod 755 "$P"/*.sh "$P/runtime/bin/python3.13" "$P"/overlay_owner "$P"/touch_helper "$P"/cv_correct_ctl2 "$P"/audio_control "$P"/pitch_native "$P"/cv_notes "$P"/cv1_write "$P"/midi_fd_info "$P"/wheel_control
    ( cd "$P" && find . -type f ! -name SHA256SUMS | LC_ALL=C sort | xargs sha256sum > SHA256SUMS )
    tar --sort=name --mtime="@$SOURCE_DATE_EPOCH" --owner=0 --group=0 --numeric-owner --format=gnu -C "$P" -cf - . \
        | gzip -9n > "$L/payload.tar.gz"
    ( cd "$L" && sha256sum payload.tar.gz > payload.sha256 )
    cp tile/launcher.json tile/start.sh "$L/"
    PYTHONPATH="$P/vendor" python3 - "$L/button.png" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFont
im = Image.new('RGBA', (70, 70), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
d.rounded_rectangle((2, 2, 67, 67), radius=12, fill='#398b85')
d.line((10, 50, 22, 38, 32, 44, 46, 24, 60, 18), fill='#f0bc57', width=4)   # a tracking curve
try: f = ImageFont.truetype('DejaVuSans-Bold.ttf', 20)
except OSError: f = ImageFont.load_default()
d.text((35, 14), 'CV', font=f, fill='#f0f3f1', anchor='mm')
im.save(sys.argv[1], optimize=True)
PY
    find "$B/Launchers" -type d -exec chmod 755 {} +; find "$B/Launchers" -type f -exec chmod 644 {} +
    hooky_folders
    rm -rf "$W"; zip_release
}

# The CV hooks as Hooky hook folders (github.com/smashdownbabylon/hooky): copied to MPC-Apps/hooks/ on the drive; the user adds the
# names to hooks.env ORDER. Hooky loads them with one MPC restart; the wheel goes through Hooky input (00-input).
hooky_folders() {
    H=$B/MPC-Apps/hooks; MPC_PIN=${MPC_PIN:-8afce27830f43ce23a0eb2e60775c27801cd7cea11776abd6828f4cf790939fd}   # MPC 3.11.0.12
    mkdir -p "$H/05-cv-prepare" "$H/10-cv-correct" "$H/11-cv-audio-tap"
    cp hooks/cv-prepare.sh "$H/05-cv-prepare/"; cp "$BIN/cv_correct_hook2.so" "$H/10-cv-correct/"; cp "$BIN/audio_tap.so" "$H/11-cv-audio-tap/"
    pin() { sha256sum "$1" | cut -d' ' -f1; }
    { echo '# CV Calibration: before the MPC restart, runs the CV tile'"'"'s own setup (start.sh prepare): unpacks the app, writes the'
      echo '# correction table from the saved active list and creates the audio + wheel rings the hooks open at MPC start.'
      echo '# Never fails the Hooky load: without the CV tile the CV hooks load but stay off. The wheel ring is served by Hooky input.'
      echo 'TYPE=prepare'; echo 'NAME="CV Calibration setup"'; echo 'EXEC=cv-prepare.sh'
      echo "SHA256=$(pin "$H/05-cv-prepare/cv-prepare.sh")"; echo 'ENV="MPC_CV_WHEEL_RING=/run/cv-correct/wheel.ring"'
    } > "$H/05-cv-prepare/hook.env"
    { echo '# CV Calibration: CV1 playback correction (native/correct/cv_correct_hook2.c); off unless an output'"'"'s correction is on.'
      echo 'TYPE=preload'; echo 'NAME="CV correction"'; echo 'SO=cv_correct_hook2.so'
      echo "SHA256=$(pin "$H/10-cv-correct/cv_correct_hook2.so")"; echo "MPC_SHA256=\"$MPC_PIN\""
      echo 'ENV="MPC_CV_CORRECT_TABLE=/run/cv-correct/table2"'
    } > "$H/10-cv-correct/hook.env"
    { echo '# CV Calibration: audio input tap for live calibration (native/hardware/audio_tap.c); copies MPC'"'"'s input, never changes it.'
      echo 'TYPE=preload'; echo 'NAME="CV audio tap"'; echo 'SO=audio_tap.so'
      echo "SHA256=$(pin "$H/11-cv-audio-tap/audio_tap.so")"; echo "MPC_SHA256=\"$MPC_PIN\""
      echo 'ENV="MPC_CV_AUDIO_RING=/run/cv-correct/audio.ring"'
    } > "$H/11-cv-audio-tap/hook.env"
    find "$H" -type d -exec chmod 755 {} +; find "$H" -type f -exec chmod 644 {} +
}

zip_release() { # the two folders and the licence files, in one zip
    mkdir -p "$B/licenses" build/release; cp LICENSE "$B/licenses/mpc-cv-calibration.txt"; Z=mpc-cv-calibration-$VERSION.zip
    python3 - "$B" "build/release/$Z" <<'PY'
import os, sys, time, zipfile
src, out = sys.argv[1:]
stamp = time.gmtime(max(int(os.environ["SOURCE_DATE_EPOCH"]), 315532800))[:6]
files = sorted(os.path.relpath(os.path.join(d, f), src) for d, _, fs in os.walk(src) for f in fs)
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for f in files:
        i = zipfile.ZipInfo(f, stamp); i.compress_type = zipfile.ZIP_DEFLATED; i.create_system = 3
        i.external_attr = (0o100755 if f.endswith(".sh") else 0o100644) << 16
        z.writestr(i, open(os.path.join(src, f), "rb").read())
print("\n".join(files))
PY
    ( cd build/release && sha256sum "$Z" | tee "$Z.sha256" )
}

case "${1:-}" in
_assemble) assemble ;;
*)
    VERSION=${1:-$(git -C "$ROOT" describe --tags --always --dirty 2>/dev/null || echo dev)}
    SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || echo 315532800)}
    [ -f "$ROOT/build/aarch64/SHA256SUMS" ] || { echo "run tools/build.sh first"; exit 1; }
    ( cd "$ROOT/build/aarch64" && sha256sum -c --quiet SHA256SUMS ) || { echo "build/aarch64 does not match its SHA256SUMS"; exit 1; }
    docker run --rm --platform linux/arm64 -v "$ROOT":/src -w /src -u "$(id -u):$(id -g)" -e HOME=/tmp \
        -e VERSION="$VERSION" -e SOURCE_DATE_EPOCH="$SOURCE_DATE_EPOCH" -e PILLOW_REQ="$PILLOW_REQ" "$PYTHON_IMAGE" sh tools/package.sh _assemble ;;
esac
