#!/bin/sh
# cv-boot-prepare: materialize the CV app session and the shared display-bridge state at a FIXED /run path
# BEFORE MPC starts. The bridge (shadow_bridge.so) opens MPC_C2_STATE exactly once in its constructor; if the
# state file is not already present and valid at that instant it stays dormant. So this MUST run
# synchronously before the MPC restart (the loader's 'prepare' type guarantees that ordering).
# Args: $1 = drive mount point, $2 = this customization's staged dir (holds app-runtime.tar.gz).
# HARDWARE MODE (CVCAL_HARDWARE=1, default): creates the audio and wheel rings that 16-cv-audio-tap and
# 17-cv-wheel-hook open at MPC start, and writes hardware.ready. cv1.route (MPC pid + CV1 MIDI fd) is written
# per launch by the controller, never here. Any hardware-setup failure falls back to SIMULATED (never aborts).
#
# Integrity: the loader checks this item's prepare.tar.gz against meta.env; the app package
# (app-runtime.tar.gz, built by tools/package.sh) is checked here against APP_PKG_SHA256 (written at build
# time into app-pkg.sha256), and every file inside it against the package's own SHA256SUMS.
set -eu
SSD="$1"; STAGED="$2"
DIR=${CVCAL_SESSION_DIR:-/run/cv-shadow-c2.boot} # session dir (native_ui_process requires /run/cv-shadow-c2.*)
case "$DIR" in /run/cv-shadow-c2.*) ;; *) echo "session dir must be /run/cv-shadow-c2.*"; exit 2;; esac
PKG="$SSD/${MPC_CUST_SUBDIR:-MPC-Apps/customizations}/custom.d/25-cv-prepare/app-runtime.tar.gz"   # same folder as the loader
PROFILES=${CVCAL_PROFILE_STORE:-/data/cv-calibration/profiles}   # real profiles persist on /data

rm -rf "$DIR"; mkdir -m700 "$DIR"               # idempotent: fresh session each load
echo "$(cat "$STAGED/app-pkg.sha256")  $PKG" | sha256sum -c - >/dev/null || { echo "prepare: app package hash mismatch"; exit 3; }
tar -xzf "$PKG" -C "$DIR"
( cd "$DIR" && sha256sum -c SHA256SUMS >/dev/null ) || { echo "prepare: app package contents do not match SHA256SUMS"; exit 4; }

# Start from simulated: only enable_hardware below creates the hardware markers.
rm -f "$DIR/hardware.ready" "$DIR/cv1.route" "$DIR/audio.ring" "$DIR/wheel.ring"
mkdir -p "$DIR/profiles"; printf '%s\n' "$DIR/profiles" > "$DIR/profile-root"
enable_hardware(){
  for f in audio_tap.so wheel_hook.so audio_control wheel_control pitch_native cv_notes cv1_write midi_fd_info \
           real_reference.py real_controller.py real_profiles.py real_audio.py; do
    [ -s "$DIR/$f" ] || { echo "hw: missing $f"; return 1; }; done
  # (capture format is verified at runtime by audio_tap itself: a mismatched stream is never copied)
  chmod 700 "$DIR/audio_control" "$DIR/wheel_control" "$DIR/pitch_native" "$DIR/cv_notes" "$DIR/cv1_write" "$DIR/midi_fd_info"
  "$DIR/audio_control" "$DIR/audio.ring" create >/dev/null || { echo "hw: audio ring create failed"; return 1; }
  "$DIR/wheel_control" "$DIR/wheel.ring" create >/dev/null || { echo "hw: wheel ring create failed"; return 1; }
  chmod 600 "$DIR/audio.ring" "$DIR/wheel.ring"
  # Real profiles persist on /data (the playback backend reads the same store); /run is lost at reboot.
  mkdir -p -m 700 "$PROFILES" || { echo "hw: profile store unavailable"; return 1; }
  printf '%s\n' "$PROFILES" > "$DIR/profile-root"
  echo HARDWARE > "$DIR/hardware.ready"
  # Playback correction table (opened once by 18-cv-correct-hook at MPC start). Non-fatal: without it MPC's CV
  # simply passes through uncorrected.
  if [ -s "$DIR/cv_correct_ctl" ] && chmod 700 "$DIR/cv_correct_ctl" && "$DIR/cv_correct_ctl" "$DIR/cv_correct.table" create; then
    chmod 600 "$DIR/cv_correct.table"; echo "prepare: playback-correction table created (disabled)"
  else rm -f "$DIR/cv_correct.table"; echo "prepare: playback-correction table NOT created (correction unavailable)"; fi
}
if [ "${CVCAL_HARDWARE:-1}" = 1 ]; then
  if enable_hardware; then echo "prepare: HARDWARE mode (audio + wheel rings created, hardware.ready set)"
  else rm -f "$DIR/hardware.ready" "$DIR/audio.ring" "$DIR/wheel.ring"; printf '%s\n' "$DIR/profiles" > "$DIR/profile-root"
       echo "prepare: hardware setup failed -> SIMULATED mode"; fi
else echo "prepare: SIMULATED mode (CVCAL_HARDWARE=0)"; fi
chmod 700 "$DIR/shadow_ctl" "$DIR/dynamic_owner" "$DIR/touch_helper" "$DIR"/*.sh 2>/dev/null || true
# Pillow sanity (bundled in the package): fail fast before we commit to a restart
PYTHONHOME="$DIR/runtime" LD_LIBRARY_PATH="$DIR/runtime/lib" PYTHONPATH="$DIR/vendor" \
  "$DIR/runtime/bin/python3.13" -c 'from PIL import Image' >/dev/null || { echo PIL_IMPORT_FAIL; exit 6; }
# materialize the shared bridge state the bridge will open at MPC start (0600, owner = root = MPC euid)
"$DIR/shadow_ctl" "$DIR/state" create
[ -s "$DIR/state" ] || { echo STATE_NOT_CREATED; exit 9; }
chmod 600 "$DIR/state" 2>/dev/null || true
# tile start budget (one-shot, consumed by the tile constructor)
mkdir -p /tmp/cvmenu-tile; echo 1 > /tmp/cvmenu-tile/ARM
echo "prepare: session + state materialized at $DIR/state (MPC_C2_STATE must point here)"
