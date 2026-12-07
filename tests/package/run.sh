#!/bin/sh
# Check the release package built by tools/package.sh, without a device:
#  1. the loader's own `plan` verifies every pinned artifact in build/package;
#  2. in the pinned Python image (arm64), the real prepare step unpacks the app package and sets up the session
#     with the real binaries (hardware mode), and the bundled CPython imports the bundled Pillow;
#  3. the Python test suite runs against the app exactly as unpacked, on the bundled CPython + Pillow.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd); . "$ROOT/tools/third-party.env"
CT="$ROOT/build/package/MPC-Apps/customizations"
[ -f "$CT/mpc-custom-load.sh" ] || { echo "run tools/package.sh first"; exit 1; }
fail=0
echo "== 1. loader plan against the package"
out=$(MPC_SSD_MOUNT="$ROOT/build/package" sh "$CT/mpc-custom-load.sh" plan 2>&1); rc=$?
printf '%s\n' "$out" | tail -n 12
[ $rc = 0 ] && ! printf '%s\n' "$out" | grep -qi "mismatch\|error" && echo "PASS plan" || { echo "FAIL plan"; fail=1; }

echo "== 2+3. prepare step and tests on the bundled runtime (container)"
docker run --rm --platform linux/arm64 -v "$ROOT":/src:ro "$PYTHON_IMAGE" sh -c '
set -u; fail=0
apt-get update -qq >/dev/null 2>&1 && apt-get install -y -qq fonts-liberation >/dev/null 2>&1 || echo "note: fonts-liberation not installed"
STAGED=/tmp/staged; mkdir -p $STAGED; tar -xzf /src/build/package/MPC-Apps/customizations/custom.d/25-cv-prepare/prepare.tar.gz -C $STAGED
export CVCAL_SESSION_DIR=/run/cv-shadow-c2.test CVCAL_PROFILE_STORE=/tmp/profiles
out=$(sh $STAGED/cv-boot-prepare.sh /src/build/package $STAGED 2>&1); rc=$?; printf "%s\n" "$out"
D=$CVCAL_SESSION_DIR
[ $rc = 0 ] && printf "%s\n" "$out" | grep -q "HARDWARE mode" && [ -s $D/state ] && [ -s $D/audio.ring ] && [ -s $D/wheel.ring ] \
  && [ -s $D/cv_correct.table ] && [ "$(cat $D/hardware.ready)" = HARDWARE ] && echo "PASS prepare (hardware mode, rings, table, display state)" \
  || { echo "FAIL prepare"; fail=1; }
# a corrupted app package must stop the load (own session dir: a refused prepare clears its dir)
cp -r /src/build/package /tmp/bad; printf x >> /tmp/bad/MPC-Apps/customizations/custom.d/25-cv-prepare/app-runtime.tar.gz
CVCAL_SESSION_DIR=/run/cv-shadow-c2.bad sh $STAGED/cv-boot-prepare.sh /tmp/bad $STAGED >/tmp/bad.out 2>&1 && { echo "FAIL corrupt package accepted"; fail=1; } \
  || { grep -q "hash mismatch" /tmp/bad.out && echo "PASS corrupt package refused" || { cat /tmp/bad.out; echo "FAIL corrupt package"; fail=1; }; }
# Python tests against the unpacked app, on the bundled runtime (PYTHONPATH = session dir, like the device)
# a repo-shaped folder: app = the unpacked session dir, backend = unpacked from the packaged runtime.tar.gz
R=/tmp/r; mkdir -p $R/backend; cp -r /src/tests $R/tests; ln -s $D $R/app
tar -xzf /src/build/package/MPC-Apps/customizations/custom.d/20-cv-backend/runtime.tar.gz -C $R/backend
PYTHONHOME=$D/runtime LD_LIBRARY_PATH=$D/runtime/lib PYTHONPATH=$D:$R/backend PYTHONDONTWRITEBYTECODE=1 CV_CORRECT_CTL=$D/cv_correct_ctl \
  PYTHONPATH=$D/vendor:$D $D/runtime/bin/python3.13 -c "import sys,PIL; print(sys.version.split()[0], \"Pillow\", PIL.__version__, PIL.__file__)"
PYTHONHOME=$D/runtime LD_LIBRARY_PATH=$D/runtime/lib PYTHONPATH=$D:$R/backend PYTHONDONTWRITEBYTECODE=1 CV_CORRECT_CTL=$D/cv_correct_ctl \
  $D/runtime/bin/python3.13 -m unittest discover -s $R/tests/python -t $R/tests/python > /tmp/ut.full 2>&1; grep -E "^(ERROR|FAIL):|Error:" /tmp/ut.full | head -12; tail -n 3 /tmp/ut.full | tee /tmp/ut.out
grep -q "^OK" /tmp/ut.out && echo "PASS tests on the bundled runtime" || { echo "FAIL tests on the bundled runtime"; fail=1; }
exit $fail' || fail=1
[ $fail = 0 ] && echo "PACKAGE: OK" || { echo "PACKAGE: FAILED"; exit 1; }
