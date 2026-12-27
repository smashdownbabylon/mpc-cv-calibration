#!/bin/sh
# CV Calibration tile (MPC 3.11 Launchers). Runs on tap, as root, while MPC keeps running.
# First tap after boot: unpacks the app into /run/cvcal (checked against payload.sha256), loads the active
# correction list (every output's profile and on/off) and starts the app in its own unit, cvcal-ui. The app
# shows itself on a hardware overlay plane above MPC. Later taps just show the resident app again.
#   start.sh prepare   (run by Hooky before its MPC restart, hook folder 05-cv-prepare): the same unpack, plus the
#                      correction table and the audio + wheel rings that the hooks open when MPC starts; no app.
SRC=${AZ0X_SCRIPT_SRCDIR:-$(pwd)}; S=/run/cvcal; T=/run/cv-correct; MODE=${1:-tap}
LOG=$SRC/cvcal.log; touch "$LOG" 2>/dev/null || LOG=/run/cvcal-tile.log
[ "$MODE" = prepare ] || exec >>"$LOG" 2>&1   # prepare: Hooky keeps the output in its own log
echo "== $(date '+%F %T') $MODE"
want=$(cut -d' ' -f1 "$SRC/payload.sha256" 2>/dev/null)
running=0; systemctl -q is-active cvcal-ui 2>/dev/null && running=1
if [ "$MODE" = tap ] && [ $running = 1 ] && [ "$(cat $S/.payload 2>/dev/null)" = "$want" ]; then
  exec 3<>$S/ui.fifo && echo show >&3 && exec 3>&- && echo "show sent" && exit 0
fi
have=$(sha256sum "$SRC/payload.tar.gz" 2>/dev/null | cut -d' ' -f1)
[ -n "$want" ] && [ "$want" = "$have" ] || { echo "payload missing or damaged"; exit 1; }
if [ "$(cat $S/.payload 2>/dev/null)" != "$want" ]; then
  [ $running = 1 ] && { systemctl stop cvcal-ui; echo "stopped the old app for an update"; }
  rm -rf $S.new && mkdir -p -m 700 $S.new && tar -xzf "$SRC/payload.tar.gz" -C $S.new || { echo "unpack failed"; exit 1; }
  ( cd $S.new && sha256sum -c -s SHA256SUMS ) || { echo "payload contents do not match"; rm -rf $S.new; exit 1; }
  echo "$want" > $S.new/.payload; rm -rf $S.old; [ -d $S ] && mv $S $S.old; mv $S.new $S; rm -rf $S.old
  echo "unpacked payload $want"
fi
for f in device.env touch.affine; do [ -f "$SRC/local/$f" ] && cp "$SRC/local/$f" $S/$f; done   # per-unit overrides (emulator)
mkdir -p -m 700 $T; [ -p $S/ui.fifo ] || mkfifo -m 600 $S/ui.fifo
[ -f $T/wheel.ring ] || { $S/wheel_control $T/wheel.ring create >/dev/null && chmod 600 $T/wheel.ring && echo "wheel ring created"; } || echo "wheel ring NOT created"
[ -f $T/audio.ring ] || { $S/audio_control $T/audio.ring create >/dev/null && chmod 600 $T/audio.ring && echo "audio ring created"; } || echo "audio ring NOT created (live calibration unavailable)"
. $S/env.sh
python3 $S/cv_active.py apply $T/table2 $S/cv_correct_ctl2 $S/outputs.conf || echo "active list not applied (correction stays off)"
[ "$MODE" = prepare ] && { echo "prepared for Hooky: table $( [ -f $T/table2 ] && echo ok || echo MISSING ), rings $(ls $T | grep -c ring)"; exit 0; }
: > $S/show.req; systemctl reset-failed cvcal-ui 2>/dev/null
systemd-run --unit=cvcal-ui --collect --property=KillMode=control-group --property=TimeoutStopSec=10 \
  --property="ExecStopPost=/bin/sh $S/ui_stopped.sh" /bin/sh $S/ui.sh && echo "started cvcal-ui"
