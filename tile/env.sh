# sourced: the bundled Python runtime and the app's settings
S=/run/cvcal
export PYTHONHOME=$S/runtime LD_LIBRARY_PATH=$S/runtime/lib PYTHONPATH=$S/vendor PYTHONDONTWRITEBYTECODE=1
export MPC_CV_DATA=/data/cv-calibration MPC_CV_TABLE=/run/cv-correct/table2
[ -f $S/device.env ] && . $S/device.env && export CV_TOUCH_NAME CVCAL_IDLE   # per-unit overrides
python3() { $S/runtime/bin/python3.13 "$@"; }
