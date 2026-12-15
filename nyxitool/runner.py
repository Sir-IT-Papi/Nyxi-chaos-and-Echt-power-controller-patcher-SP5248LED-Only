"""Run the controller helper scripts (updater and recovery) and stream their output.

Sending the updater's vendor commands needs administrator rights on Linux (the kernel
filters them for normal users), so the helpers run as root through pkexec using the
system Python. On Windows the built updater .exe is the flasher, so nothing runs here.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HELPERS = {"updater": "gamepad_updater.py", "recovery": "bt_flash.py", "recmode": "recovery_mode.py"}


def helper_dir():
    """Copy the helpers out of the app bundle so root can read them (AppImage mounts are per-user).

    A new private folder (mode 0700) is made for every run: the scripts run as root, so they must
    not come from a shared, predictable path that another user could have prepared."""
    d = tempfile.mkdtemp(prefix="nyxi-tool-helpers-")
    for f in HELPERS.values():                  # recovery_mode.py loads the other two from its folder
        shutil.copyfile(os.path.join(HERE, "helpers", f), os.path.join(d, f))
    return d


def system_python():
    for p in ("/usr/bin/python3", "/usr/local/bin/python3", "/bin/python3"):
        if os.path.exists(p):
            return p
    return shutil.which("python3")


def linux_command(name, args, folder):
    """Command line that runs a helper with root rights."""
    py = system_python()
    if not py:
        raise RuntimeError("python3 was not found on this system; install it (Arch: sudo pacman -S python)")
    cmd = [py, "-I", "-u", os.path.join(folder, HELPERS[name])] + list(args)   # -I: ignore env and user site
    if os.geteuid() != 0:
        if not shutil.which("pkexec"):
            raise RuntimeError("pkexec was not found; start this app with sudo instead")
        cmd = ["pkexec"] + cmd
    return cmd


def run(name, args, on_line, stdin_text=None):
    """Run a helper; call on_line(text) for every output line. Returns the exit code."""
    if not sys.platform.startswith("linux"):
        raise RuntimeError("talking to the controller directly is only available on Linux; "
                           "on Windows use 'Open the built updater'")
    folder = helper_dir()
    try:
        cmd = linux_command(name, args, folder)
        on_line("$ " + " ".join(cmd))
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", bufsize=1)
        try:
            if stdin_text is not None:
                proc.stdin.write(stdin_text)
            proc.stdin.close()
        except BrokenPipeError:                  # the helper ended early; its output says why
            pass
        for line in proc.stdout:
            on_line(line.rstrip("\n").replace("\r", ""))
        code = proc.wait()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    if code in (126, 127) and cmd[0] == "pkexec":
        on_line("(the administrator password prompt was cancelled or failed)")
    return code


def open_file(path):
    """Open a file with the system's default handler (runs the updater .exe on Windows)."""
    if sys.platform.startswith("win"):
        os.startfile(path)                      # the Windows updater asks for rights itself
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])
