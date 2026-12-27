#!/bin/sh
# ExecStopPost of cvcal-ui: makes sure no picture of ours is left on the screen (after a crash of the app).
S=/run/cvcal
exec >>$S/ui.log 2>&1
echo "== $(date '+%F %T') app stopped (unit result: ${SERVICE_RESULT:-?})"
[ -f $S/overlay.state ] && $S/overlay_owner --clear $S/overlay.state
exit 0
