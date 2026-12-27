#!/bin/sh
# cvcal-ui unit: the resident overlay app
. /run/cvcal/env.sh
exec /run/cvcal/runtime/bin/python3.13 /run/cvcal/overlay_ui.py /run/cvcal
