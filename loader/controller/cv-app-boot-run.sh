#!/bin/sh
# Boot wrapper: run the pre-warm controller against the boot session dir prepared by 25-cv-prepare.
set -u
HERE=$(dirname "$0")
export CVCAL_DIR=/run/cv-shadow-c2.boot
export CVCAL_STATE_FILE=/tmp/cvmenu-tile/state
exec /bin/sh "$HERE/cv-prewarm-ctl.sh"
