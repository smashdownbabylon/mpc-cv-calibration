#!/bin/sh
# cv-prewarm-ctl — pre-warm controller for the enter-swap design on MPC-XL 3.10.1.12.
# The display BRIDGE's `active` is driven by the tile itself (libcvmenu_tile.so sets active+deadline on
# mode ENTER, clears on EXIT), so MPC's own enter-transition flip substitutes the app frame with NO
# "coming soon". This controller only: (1) PRE-WARMS the app at boot so the setup screen is already in
# shadow_fb (owner alive, bridge configured ready=1, active=0, no touch grab yet); (2) on tile ENTER writes
# touch.start so the app begins touch interaction (patches update the pre-warmed buffer in place); (3) on
# EXIT stops the app and re-pre-warms for the next entry. It NEVER sets active and NEVER restarts MPC.
set -u
: "${CVCAL_DIR:=/run/cv-shadow-c2.boot}"
: "${CVCAL_STATE_FILE:=/tmp/cvmenu-tile/state}"
: "${CVCAL_UI_UNIT:=cv-cal-ui}"
: "${CVCAL_POLL:=0.2}"
: "${CVT_DIR:=/tmp/cvmenu-tile}"   # tile dir: exitreq flag lives here
: "${CVCAL_MPC_STABLE:=3}"   # seconds MPC pid must be steady before we pre-warm (past startup re-exec)
log(){ printf '%s %s\n' "$(date +%H:%M:%S)" "$*" >> "$CVCAL_DIR/ctl.log" 2>/dev/null; }
mpc_pid(){ pidof MPC 2>/dev/null | awk '{print $1}'; }
card_fd(){ for x in /proc/"$1"/fd/*; do [ "$(readlink "$x" 2>/dev/null)" = /dev/dri/card0 ] && { basename "$x"; return 0; }; done; return 1; }
state_active(){ sed -n 's/^active=\([0-9]*\).*/\1/p' "$CVCAL_STATE_FILE" 2>/dev/null | head -n 1; }
ui_active(){ systemctl is-active "$CVCAL_UI_UNIT" 2>/dev/null; }

case "$CVCAL_DIR" in /run/cv-shadow-c2.*) ;; *) echo "CVCAL_DIR must start with /run/cv-shadow-c2."; exit 2;; esac

# Hardware mode: record MPC's CV1 MIDI descriptor (midiC0D0, card 0 subdevice 1) for cv1_write. Must be
# exactly one match; otherwise no route is written and the app refuses CV ("CV1 route requires verification").
write_cv1_route(){
  rm -f "$CVCAL_DIR/cv1.route"
  [ -f "$CVCAL_DIR/hardware.ready" ] && [ -x "$CVCAL_DIR/midi_fd_info" ] || return 0
  route=""; n=0
  for x in /proc/"$1"/fd/*; do
    [ "$(readlink "$x" 2>/dev/null)" = /dev/snd/midiC0D0 ] || continue
    [ "$("$CVCAL_DIR/midi_fd_info" "$1" "${x##*/}" 2>/dev/null)" = "card=0 device=0 subdevice=1 stream=0" ] || continue
    route=${x##*/}; n=$((n+1))
  done
  if [ "$n" = 1 ]; then printf '%s %s\n' "$1" "$route" > "$CVCAL_DIR/cv1.route"; log "cv1.route: pid=$1 fd=$route"
  else log "cv1.route: $n candidate fds; NOT written (CV disabled this session)"; fi
}
launch_prewarm(){
  p=$(mpc_pid); [ -n "$p" ] || { log "prewarm: no MPC"; return 1; }
  grep -qF shadow_bridge "/proc/$p/maps" 2>/dev/null || { log "prewarm: bridge not preloaded"; return 1; }
  fd=$(card_fd "$p") || { log "prewarm: no card0 fd"; return 1; }
  printf '%s\n' "$p" > "$CVCAL_DIR/mpc.pid"; printf '%s\n' "$fd" > "$CVCAL_DIR/mpc.fd"
  write_cv1_route "$p"
  rm -f "$CVCAL_DIR/app.ready" "$CVCAL_DIR/touch.start" "$CVCAL_DIR/touch.ready" "$CVCAL_DIR/touch.calibrated" "$CVCAL_DIR/app-errors.log"
  systemctl reset-failed "$CVCAL_UI_UNIT" 2>/dev/null
  systemd-run --quiet --unit="$CVCAL_UI_UNIT" --property=TimeoutStopSec=3s --property=KillMode=control-group \
    --property="ExecStopPost=/bin/sh $CVCAL_DIR/poststop.sh $CVCAL_DIR" \
    /bin/sh -c 'export PYTHONHOME="$1/runtime" LD_LIBRARY_PATH="$1/runtime/lib" PYTHONDONTWRITEBYTECODE=1 TMPDIR="$1"; MPC_CV_PROFILE_ROOT=$(cat "$1/profile-root" 2>/dev/null || echo "$1/profiles"); export MPC_CV_PROFILE_ROOT; exec "$1/runtime/bin/python3.13" "$1/native_ui_process.py" --approved-simulated-session "$1" "$2" "$3"' \
    _ "$CVCAL_DIR" "$p" "$fd" || { log "prewarm: systemd-run failed"; return 1; }
  i=0; while [ $i -lt 200 ] && [ ! -f "$CVCAL_DIR/app.ready" ]; do
    case "$(ui_active)" in active|activating) ;; *) log "prewarm: UI died before ready"; return 1;; esac
    sleep 0.1; i=$((i+1)); done
  if [ -f "$CVCAL_DIR/app.ready" ]; then log "prewarm READY (setup in shadow_fb, active=0, awaiting touch.start)"; return 0
  else log "prewarm: app.ready timeout"; return 1; fi
}
begin_touch(){ : > "$CVCAL_DIR/touch.start"; log "ENTER: touch.start written (begin interaction)"; }
reset_session(){ systemctl stop "$CVCAL_UI_UNIT" 2>/dev/null; log "EXIT: UI stopped; re-pre-warming"; launch_prewarm || log "EXIT: re-prewarm failed (will retry while idle)"; }

mkdir -p "$CVCAL_DIR" 2>/dev/null
trap 'systemctl stop "$CVCAL_UI_UNIT" 2>/dev/null; exit 0' TERM INT
log "pre-warm controller start (dir=$CVCAL_DIR state=$CVCAL_STATE_FILE gate=${CVCAL_MPC_STABLE}s)"
last_pid=""; pid_since=0; prev=0
while :; do
  now=$(date +%s); p=$(mpc_pid)
  # Never hold /dev/dri/card0 into an MPC restart: the moment MPC's pid changes or vanishes, drop the
  # app at once, and gate all pre-warming until the new MPC has been steady for CVCAL_MPC_STABLE seconds
  # (past its startup re-exec) and has the bridge mapped.
  if [ "$p" != "$last_pid" ]; then
     case "$(ui_active)" in active|activating) systemctl stop "$CVCAL_UI_UNIT" 2>/dev/null; log "MPC pid $last_pid -> ${p:-none}: dropped app (free card0)";; esac
     last_pid="$p"; pid_since=$now; rm -f "$CVCAL_DIR/exit-signalled"
  fi
  stable=0
  if [ -n "$p" ] && [ $((now - pid_since)) -ge "$CVCAL_MPC_STABLE" ] && grep -qF shadow_bridge "/proc/$p/maps" 2>/dev/null; then stable=1; fi

  cur=$(state_active); cur=${cur:-0}
  if [ "$stable" = 1 ]; then
     if [ "$cur" = 1 ] && [ "$prev" != 1 ]; then
        rm -f "$CVCAL_DIR/exit-signalled"
        [ -f "$CVCAL_DIR/app.ready" ] || launch_prewarm
        begin_touch
     elif [ "$cur" = 1 ]; then
        # in CV mode: if the app has exited (user Cancel / touch timeout), ask the tile to return to MPC
        case "$(ui_active)" in
          active|activating) ;;
          *) if [ ! -f "$CVCAL_DIR/exit-signalled" ]; then
                : > "$CVT_DIR/exitreq"; : > "$CVCAL_DIR/exit-signalled"; log "in-mode app exited -> exitreq set (tile returns to MPC)"
             fi ;;
        esac
     elif [ "$cur" != 1 ] && [ "$prev" = 1 ]; then
        rm -f "$CVCAL_DIR/exit-signalled"; reset_session
     elif [ "$cur" != 1 ]; then
        case "$(ui_active)" in active|activating) ;; *) launch_prewarm || sleep 1 ;; esac
     fi
  fi
  prev=$cur; sleep "$CVCAL_POLL"
done
