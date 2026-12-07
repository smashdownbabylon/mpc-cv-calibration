#!/bin/sh
# mpc-custom-load.sh — repeatable loader for MPC XL in-memory customizations.
#
# Loads a declarative set of customizations (each a Mode-Menu tile preload or a
# background service) from persistent files on the 1 TB SSD into RAM, and arranges
# for MPC to start with them — WITHOUT ever modifying /usr/bin/MPC or the rootfs.
#
# Why it works this way (device facts, 2026-11-30, all read-only verified):
#   * The drive holding MPC-Apps/customizations is persistent but may be mounted noexec, so shared objects
#     and runtimes are copied to /run (tmpfs) and used from there.
#   * /etc and /usr are read-only overlays, so a persistent systemd unit or an
#     on-disk LD_PRELOAD cannot be installed. The MPC preload is therefore applied
#     through a systemd drop-in recreated in /run on each load (same mechanism the
#     logging/tile sessions already use), and MPC picks it up on its next start.
#   * This script does NOT by itself decide when to run at boot. A trigger (USB
#     autorun calling --apply, or an SSH session) invokes it; see README.
#
# Customizations live on the SSD under  <SSD>/MPC-Apps/customizations/ :
#   manifest.env            global settings + the ordered ENABLED id list
#   custom.d/<id>/meta.env   one per customization (TYPE, ENABLED, artifact, SHA256, ...)
#   custom.d/<id>/<files>    the artifact(s): a .so for a preload, a runtime.tar.gz for a service
#
# Customization TYPEs:
#   preload  a .so added to MPC's LD_PRELOAD (in ENABLED order). May carry ENV= for MPC itself.
#   service  a background helper (runtime.tar.gz + EXEC) started once per load, after the drop-in.
#   prepare  a one-shot EXEC run SYNCHRONOUSLY during stage (before the drop-in/restart), for RAM
#            state that must exist before MPC starts. It is given "<SSD-mount> <its-staged-dir>".
#            A non-zero exit aborts the load (no restart). Not run in the dry-run 'plan' phase.
#
# Phases (each a subcommand; higher phases imply the lower ones except restart):
#   plan     resolve SSD, read manifest, verify every enabled artifact, print the plan. No writes. (default)
#   stage    plan + copy enabled artifacts from SSD to /run/mpc-custom/<id>/ (RAM). No systemd change.
#   install  stage + write the acvs LD_PRELOAD drop-in and arm one-shot markers in /run. No restart.
#   apply    install + ONE `systemctl restart acvs` so MPC comes up customized. ** restarts MPC **
#   status   show what is currently staged/installed/mapped.
#   revert   remove the drop-in and staged files (daemon-reload). Does not restart MPC.
#
# 'apply' is the only phase that restarts MPC; it refuses unless --yes is given, and
# every preload carries a one-shot ARM budget so a crash-restart under systemd comes
# back stock. 'install' lets an external restart (e.g. the USB boot flow's own
# `systemctl restart acvs`) pick up the drop-in without this script restarting anything.
set -u

SSD_UUID=${MPC_SSD_UUID:-}                     # optional: pin the drive by filesystem UUID
RUN_ROOT=${MPC_RUN_ROOT:-/run}
CUST_SUBDIR=${MPC_CUST_SUBDIR:-MPC-Apps/customizations}
STAGE_ROOT="$RUN_ROOT/mpc-custom"
DROPDIR="$RUN_ROOT/systemd/system/acvs.service.d"
DROP="$DROPDIR/zz-mpc-custom.conf"
LOG=${MPC_CUST_LOG:-$STAGE_ROOT/load.log}
PINNED_MPC_SHA=${MPC_PINNED_SHA:-bd55df49a40bc030da13b67578d5bf88a33abd0b4b9fbdc1da7bc3db00bc61aa}
SYSTEMCTL=${MPC_SYSTEMCTL:-systemctl}          # overridable for offline tests

say() { printf '%s\n' "$*"; }
log() { s=$(date '+%Y-%m-%dT%H:%M:%S' 2>/dev/null || echo now); mkdir -p "$STAGE_ROOT" 2>/dev/null || true
        printf '%s %s\n' "$s" "$*" >>"$LOG" 2>/dev/null || true; }
warn() { say "warning: $*"; log "warning: $*"; }
die()  { say "error: $*";   log "error: $*"; exit 1; }

# --- drive discovery (overridable for tests) --------------------------------
# Order: MPC_SSD_MOUNT (tests) > MPC_SSD_UUID > the drive this script lives on > a scan of mounted drives
# for <mount>/MPC-Apps/customizations/manifest.env. More than one match without a pin is an error.
ssd_from_self() {
    self=$(cd "$(dirname "$0")" 2>/dev/null && pwd -P) || return 1
    case "$self" in */"$CUST_SUBDIR") base=${self%/"$CUST_SUBDIR"} ;; *) return 1 ;; esac
    [ -f "$base/$CUST_SUBDIR/manifest.env" ] && printf '%s\n' "$base"
}
ssd_scan() {
    found=""; n=0
    for m in ${MPC_SSD_SCAN_ROOTS:-/media /run/media /mnt}; do
        for c in "$m"/* "$m"/*/*; do        # globs keep names with spaces intact (e.g. "/media/1TB SSD")
            [ -f "$c/$CUST_SUBDIR/manifest.env" ] || continue
            found=$c; n=$((n+1))
        done
    done
    [ "$n" = 1 ] && { printf '%s\n' "$found"; return 0; }
    [ "$n" -gt 1 ] && say "error: $n drives hold $CUST_SUBDIR; set MPC_SSD_UUID to choose one" >&2
    return 1
}
resolve_ssd() {
    if [ -n "${MPC_SSD_MOUNT:-}" ]; then printf '%s\n' "$MPC_SSD_MOUNT"; return 0; fi
    i=0; while [ "$i" -lt "${MPC_SSD_FIND_TRIES:-20}" ]; do
        if [ -n "$SSD_UUID" ]; then m=$(findmnt -n -o TARGET -S "UUID=$SSD_UUID" 2>/dev/null || true)
        else m=$(ssd_from_self || ssd_scan || true); fi
        [ -n "$m" ] && { printf '%s\n' "$m"; return 0; }
        sleep .25; i=$((i+1))
    done; return 1
}

sha_of() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# --- manifest + per-item metadata -------------------------------------------
# manifest.env: ENABLED="10-cv-tile 20-cv-backend"  (ordered; preload order follows this)
#               plus optional MPC_RESTART_TIMEOUT etc. Ids not listed are ignored.
read_manifest() {
    CUST_DIR="$1/$CUST_SUBDIR"
    [ -d "$CUST_DIR" ] || die "no customizations dir at $CUST_DIR"
    ENABLED=""
    if [ -f "$CUST_DIR/manifest.env" ]; then
        # shellcheck disable=SC1090
        . "$CUST_DIR/manifest.env" 2>/dev/null || warn "manifest.env failed to source"
    fi
    [ -n "${ENABLED:-}" ] || warn "manifest ENABLED list is empty"
}

# Load one item's meta into i_* vars. Returns 1 if the item should be skipped.
load_item() {
    id=$1; d="$CUST_DIR/custom.d/$id"
    i_ID=$id; i_DIR=$d; i_TYPE=""; i_NAME=$id; i_ENABLED=1
    i_SO=""; i_SHA256=""; i_ARM_BUDGET=1; i_ARM_FILE=""; i_EXEC=""; i_RUNTIME_TAR=""; i_ENV=""
    [ -d "$d" ] || { warn "[$id] missing dir $d; skipping"; return 1; }
    [ -f "$d/meta.env" ] || { warn "[$id] missing meta.env; skipping"; return 1; }
    unset TYPE NAME ENABLED SO SHA256 ARM_BUDGET ARM_FILE EXEC RUNTIME_TAR ENV 2>/dev/null
    # shellcheck disable=SC1090
    . "$d/meta.env" 2>/dev/null || { warn "[$id] meta.env failed to source; skipping"; return 1; }
    i_TYPE=${TYPE:-}; i_NAME=${NAME:-$id}; i_ENABLED=${ENABLED:-1}
    i_SO=${SO:-}; i_SHA256=${SHA256:-}; i_ARM_BUDGET=${ARM_BUDGET:-1}; i_ARM_FILE=${ARM_FILE:-}
    i_EXEC=${EXEC:-}; i_RUNTIME_TAR=${RUNTIME_TAR:-}; i_ENV=${ENV:-}
    [ "$i_ENABLED" = 1 ] || { say "  [$id] disabled in meta.env; skipping"; return 1; }
    case "$i_TYPE" in
        preload) [ -n "$i_SO" ] || { warn "[$id] preload has no SO=; skipping"; return 1; } ;;
        service) [ -n "$i_EXEC" ] || { warn "[$id] service has no EXEC=; skipping"; return 1; } ;;
        prepare) [ -n "$i_EXEC" ] || { warn "[$id] prepare has no EXEC=; skipping"; return 1; } ;;
        *) warn "[$id] unknown TYPE='$i_TYPE'; skipping"; return 1 ;;
    esac
    return 0
}

# Verify an item's primary artifact against its recorded SHA256.
verify_item() {
    case "$i_TYPE" in
        preload) art="$i_DIR/$i_SO" ;;
        service) art="$i_DIR/${i_RUNTIME_TAR:-$i_SO}" ;;
        prepare) art="$i_DIR/${i_RUNTIME_TAR:-$i_EXEC}" ;;
        *) return 1 ;;
    esac
    [ -f "$art" ] || { warn "[$i_ID] artifact missing: $art"; return 1; }
    [ -n "$i_SHA256" ] || { warn "[$i_ID] no SHA256 in meta.env (refusing unverified artifact)"; return 1; }
    got=$(sha_of "$art")
    [ "$got" = "$i_SHA256" ] || { warn "[$i_ID] SHA256 MISMATCH ($got != $i_SHA256)"; return 1; }
    ART="$art"; return 0
}

# --- phases -----------------------------------------------------------------
PRELOADS=""   # colon-joined staged .so paths, in ENABLED order
SERVICES=""   # newline list: "id<TAB>staged_exec<TAB>env"
ENVLINES=""   # extra Environment= lines for the drop-in (service env)

walk() { # $1 = do_stage (0/1)
    do_stage=$1; n_ok=0; n_skip=0
    for id in $ENABLED; do
        if ! load_item "$id"; then n_skip=$((n_skip+1)); continue; fi
        if ! verify_item;      then n_skip=$((n_skip+1)); warn "[$id] FAILED integrity; not loaded"; continue; fi
        case "$i_TYPE" in
        preload)
            staged="$STAGE_ROOT/$id/$i_SO"
            if [ "$do_stage" = 1 ]; then
                mkdir -p "$STAGE_ROOT/$id" || die "cannot create $STAGE_ROOT/$id"
                cp "$ART" "$staged" || die "[$id] copy to RAM failed"
                g=$(sha_of "$staged"); [ "$g" = "$i_SHA256" ] || die "[$id] staged copy corrupt"
                # one-shot ARM budget consumed by the preload's own constructor. ARM_FILE is
                # where THAT preload looks for it (a compile-time path); default to the staged dir.
                armfile=${i_ARM_FILE:-$STAGE_ROOT/$id/ARM}
                mkdir -p "$(dirname "$armfile")" 2>/dev/null || true
                printf '%s\n' "$i_ARM_BUDGET" > "$armfile" 2>/dev/null || warn "[$id] could not write ARM to $armfile"
                say "  [$id] preload staged -> $staged (arm=$i_ARM_BUDGET at $armfile)"
            else
                say "  [$id] preload '$i_NAME'  $i_SO  (sha ok)"
            fi
            PRELOADS="${PRELOADS:+$PRELOADS:}$staged"
            # a preload may carry an ENV= line for MPC itself (e.g. the bridge's MPC_C2_STATE).
            [ -n "$i_ENV" ] && ENVLINES="${ENVLINES}Environment=$i_ENV
"
            ;;
        prepare)
            # synchronous one-shot: materialize RAM state (session dir, shared bridge state, ...) that
            # must exist BEFORE MPC starts. Runs during stage (before the drop-in/restart); never at plan.
            staged_dir="$STAGE_ROOT/$id"; staged_exec="$staged_dir/$i_EXEC"
            if [ "$do_stage" = 1 ]; then
                mkdir -p "$staged_dir" || die "cannot create $staged_dir"
                if [ -n "$i_RUNTIME_TAR" ]; then
                    tar -xzf "$ART" -C "$staged_dir" || die "[$id] prepare payload extract failed"
                else
                    cp "$ART" "$staged_exec" || die "[$id] copy prepare exec failed"
                fi
                chmod +x "$staged_exec" 2>/dev/null || true
                say "  [$id] prepare running: $staged_exec"
                "$staged_exec" "$SSD" "$staged_dir" || die "[$id] prepare FAILED (rc $?); refusing to continue"
                say "  [$id] prepare ok"
            else
                say "  [$id] prepare '$i_NAME'  exec=$i_EXEC  (sha ok)"
            fi
            [ -n "$i_ENV" ] && ENVLINES="${ENVLINES}Environment=$i_ENV
"
            ;;
        service)
            staged_dir="$STAGE_ROOT/$id"; staged_exec="$staged_dir/$i_EXEC"
            if [ "$do_stage" = 1 ]; then
                mkdir -p "$staged_dir" || die "cannot create $staged_dir"
                if [ -n "$i_RUNTIME_TAR" ]; then
                    tar -xzf "$ART" -C "$staged_dir" || die "[$id] runtime extract failed"
                else
                    cp "$ART" "$staged_exec" || die "[$id] copy exec failed"
                fi
                chmod +x "$staged_exec" 2>/dev/null || true
                say "  [$id] service staged -> $staged_exec"
            else
                say "  [$id] service '$i_NAME'  exec=$i_EXEC  (sha ok)"
            fi
            SERVICES="${SERVICES}$id	$staged_exec	$i_ENV
"
            [ -n "$i_ENV" ] && ENVLINES="${ENVLINES}Environment=$i_ENV
"
            ;;
        esac
        n_ok=$((n_ok+1))
    done
    say "customizations: $n_ok loaded, $n_skip skipped"
}

write_dropin() {
    [ -n "$PRELOADS" ] || { warn "no preloads; drop-in will carry services only"; }
    mkdir -p "$DROPDIR" || die "cannot create $DROPDIR"
    tmp="$DROP.new"
    {
        printf '[Service]\n'
        [ -n "$PRELOADS" ] && printf 'Environment=LD_PRELOAD=%s\n' "$PRELOADS"
        printf '%s' "$ENVLINES"
    } > "$tmp" || die "cannot write $tmp"
    mv "$tmp" "$DROP" || die "cannot install $DROP"
    say "drop-in installed: $DROP"
    "$SYSTEMCTL" daemon-reload 2>/dev/null || warn "daemon-reload failed (ok in tests)"
}

launch_services() {
    [ -n "$SERVICES" ] || return 0
    printf '%s' "$SERVICES" | while IFS='	' read -r id exec env; do
        [ -n "$id" ] || continue
        unit="mpc-custom-$id"
        say "  launching service $unit: $exec"
        # transient, collected on stop; never blocks the boot
        # apply (MPC restarting anyway): replace a running unit so newly staged code takes effect. A plain
        # install leaves a running unit alone.
        if [ "${RESTART_SERVICES:-0}" = 1 ]; then
            "$SYSTEMCTL" stop "$unit" 2>/dev/null || true; "$SYSTEMCTL" reset-failed "$unit" 2>/dev/null || true
        fi
        "$SYSTEMCTL" is-active --quiet "$unit" 2>/dev/null && { say "    already active"; continue; }
        systemd-run --quiet --unit="$unit" --collect ${env:+--setenv="$env"} "$exec" \
            2>/dev/null || warn "    systemd-run for $unit failed (backend may be unimplemented)"
    done
}

check_mpc_hash() {
    # read-only guard; only meaningful on-device
    [ -r /usr/bin/MPC ] || return 0
    h=$(sha_of /usr/bin/MPC)
    [ "$h" = "$PINNED_MPC_SHA" ] || die "/usr/bin/MPC hash $h != pinned $PINNED_MPC_SHA (refusing)"
}

phase_plan()    { SSD=$(resolve_ssd) || die "no drive with $CUST_SUBDIR found${SSD_UUID:+ (UUID $SSD_UUID)}"; read_manifest "$SSD"
                  say "SSD: $SSD"; say "enabled: ${ENABLED:-<none>}"; walk 0; }
phase_stage()   { check_mpc_hash; SSD=$(resolve_ssd) || die "no drive with $CUST_SUBDIR found${SSD_UUID:+ (UUID $SSD_UUID)}"; read_manifest "$SSD"
                  say "SSD: $SSD"; walk 1; }
phase_install() { phase_stage; write_dropin; launch_services
                  say "installed. MPC will use the preload on its next start."; }
phase_apply()   { [ "${1:-}" = --yes ] || die "apply restarts MPC; pass --yes (and confirm the project is saved)"
                  RESTART_SERVICES=1; phase_install
                  say "restarting acvs ..."; "$SYSTEMCTL" restart acvs || die "restart failed"
                  say "restarted."; }
phase_status()  { say "drop-in: $( [ -f "$DROP" ] && echo present || echo absent )"
                  [ -f "$DROP" ] && sed 's/^/  /' "$DROP"
                  say "staged:"; ls -1 "$STAGE_ROOT" 2>/dev/null | sed 's/^/  /' || say "  (none)"
                  if [ -r /usr/bin/MPC ]; then p=$(pidof MPC 2>/dev/null || true)
                      [ -n "$p" ] && say "MPC pid $p preload maps: $(grep -c mpc-custom /proc/$p/maps 2>/dev/null || echo 0)"; fi; }
phase_revert()  { rm -f "$DROP"; rmdir "$DROPDIR" 2>/dev/null || true
                  rm -rf "$STAGE_ROOT"; "$SYSTEMCTL" daemon-reload 2>/dev/null || true
                  say "reverted: drop-in and staged files removed (MPC unaffected until next restart)."; }

cmd=${1:-plan}; shift 2>/dev/null || true
case "$cmd" in
    plan)    phase_plan ;;
    stage)   phase_stage ;;
    install) phase_install ;;
    apply)   phase_apply "${1:-}" ;;
    status)  phase_status ;;
    revert)  phase_revert ;;
    *) say "usage: $0 {plan|stage|install|apply --yes|status|revert}"; exit 2 ;;
esac
