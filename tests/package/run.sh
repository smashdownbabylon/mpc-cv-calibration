#!/bin/sh
# Check the package built by tools/package.sh, without an MPC, in an arm64 container with BusyBox (as on the MPC):
#  1. the tile's setup (`start.sh prepare`) with the real files; a damaged payload is refused;
#  2. the Python tests against the app as packaged, on the bundled CPython + Pillow;
#  3. with HOOKY=<a checkout of Hooky>: Hooky stages the three hook folders and runs the setup.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd); . "$ROOT/tools/third-party.env"
[ -f "$ROOT/build/package/Launchers/cv-calibration/payload.tar.gz" ] || { echo "run tools/package.sh first"; exit 1; }
docker run --rm --platform linux/arm64 -v "$ROOT":/src:ro ${HOOKY:+-v "$HOOKY":/hooky:ro} "$PYTHON_IMAGE" sh -c '
fail=0; ok() { echo "PASS $1"; }; no() { echo "FAIL $1"; fail=1; }
apt-get update -qq >/dev/null 2>&1; apt-get install -y -qq busybox fonts-liberation >/dev/null 2>&1 || { echo "FAIL apt"; exit 1; }
mkdir /bb && busybox --install -s /bb && export PATH=/bb:$PATH
D="/media/Test Drive"; mkdir -p "$D"; cp -r /src/build/package/* "$D/"; L="$D/Launchers/cv-calibration"; S=/run/cvcal; T=/run/cv-correct
out=$(sh "$D/MPC-Apps/hooks/05-cv-prepare/cv-prepare.sh" "$D" /tmp 2>&1); echo "$out" | sed "s/^/  /"
[ -s $T/table2 ] && [ -s $T/audio.ring ] && [ -s $T/wheel.ring ] && [ -x $S/overlay_owner ] && echo "$out" | grep -q "table ok, rings 2" && ok "setup: app, table and rings" || no "setup"
cp -r "$L" /tmp/bad; printf x >> /tmp/bad/payload.tar.gz; AZ0X_SCRIPT_SRCDIR=/tmp/bad sh /tmp/bad/start.sh prepare > /tmp/bad.out 2>&1 && no "damaged payload accepted" || { grep -q "missing or damaged" /tmp/bad.out && ok "damaged payload refused" || no "damaged payload"; }
mkdir -p /tmp/r; cp -r /src/tests /tmp/r/tests; ln -s $S /tmp/r/app
export CV_CORRECT_CTL2=$S/cv_correct_ctl2 CV_OUTPUTS_CONF=$S/outputs.conf PYTHONHOME=$S/runtime LD_LIBRARY_PATH=$S/runtime/lib PYTHONPATH=$S/vendor:$S PYTHONDONTWRITEBYTECODE=1
$S/runtime/bin/python3.13 -W ignore -m unittest discover -s /tmp/r/tests/python -t /tmp/r/tests/python > /tmp/ut 2>&1; grep -E "^(ERROR|FAIL):|Error:" /tmp/ut | head -12; tail -n 3 /tmp/ut
grep -q "^OK$" /tmp/ut && ok "Python tests on the bundled runtime, none skipped" || no "Python tests on the bundled runtime"
unset PYTHONHOME LD_LIBRARY_PATH PYTHONPATH
if [ -d /hooky ]; then
  H="$D/MPC-Apps/hooks"; cp /hooky/hooky.sh /hooky/on-stop.sh "$H/"; echo "ORDER=\"05-cv-prepare 10-cv-correct 11-cv-audio-tap\"" > "$H/hooks.env"; rm -rf $T
  out=$(sh "$H/hooky.sh" stage 2>&1); echo "$out" | sed "s/^/  /"
  echo "$out" | grep -q "hooks: 3 ready, 0 skipped" && [ -s $T/table2 ] && [ -s /run/hooky/10-cv-correct/cv_correct_hook2.so ] && ok "Hooky stages all three" || no "Hooky"
fi
exit $fail' && echo "PACKAGE: OK" || { echo "PACKAGE: FAILED"; exit 1; }
