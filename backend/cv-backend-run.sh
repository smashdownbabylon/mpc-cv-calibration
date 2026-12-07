#!/bin/sh
# Launch the playback-correction service with the CV app's bundled Python (from 25-cv-prepare's session).
set -u
D=/run/cv-shadow-c2.boot; HERE=$(dirname "$0")
i=0; while [ ! -x "$D/runtime/bin/python3.13" ] && [ $i -lt 120 ]; do sleep 1; i=$((i+1)); done
export PYTHONHOME="$D/runtime" LD_LIBRARY_PATH="$D/runtime/lib" PYTHONDONTWRITEBYTECODE=1 CVCAL_DIR="$D"
export MPC_CV_PROFILE_ROOT=$(cat "$D/profile-root" 2>/dev/null || echo /data/cv-calibration/profiles)
exec "$D/runtime/bin/python3.13" "$HERE/cv_playback_service.py"
