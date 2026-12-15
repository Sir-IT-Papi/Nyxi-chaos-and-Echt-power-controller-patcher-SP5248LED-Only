"""What is plugged in right now, read from sysfs (Linux, no administrator rights needed)."""
import glob
import sys

GAMEPAD_IDS = {("045e", "028e"): "Xbox mode", ("057e", "2009"): "Switch mode", ("0079", "181c"): "generic mode"}
NONE, NORMAL, UPDATE, RECOVERY = "none", "normal", "update", "recovery"


def _read(p):
    try:
        with open(p) as f:
            return f.read().strip()
    except OSError:
        return ""


def mode(sysfs="/sys"):
    """(state, text) for the first controller found."""
    if not sys.platform.startswith("linux"):
        return NONE, "Controller detection works on Linux only"
    for sb in glob.glob(sysfs + "/block/sd*"):
        v, m = _read(sb + "/device/vendor"), _read(sb + "/device/model")
        if v == "Generic" and m.startswith("Bootloader"):
            return RECOVERY, "Recovery mode (Generic Bootloader)"
        if v == "Gamepad" and m.startswith("Updater"):
            return UPDATE, "Update mode (Gamepad Updater)"
    for d in glob.glob(sysfs + "/bus/usb/devices/*"):
        ids = (_read(d + "/idVendor").lower(), _read(d + "/idProduct").lower())
        if ids in GAMEPAD_IDS:
            return NORMAL, f"Running normally on USB ({GAMEPAD_IDS[ids]})"
    return NONE, "No controller on USB"
