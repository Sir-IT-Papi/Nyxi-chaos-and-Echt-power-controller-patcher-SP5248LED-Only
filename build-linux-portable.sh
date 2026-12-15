#!/usr/bin/env bash
# Build a portable single-file Linux program: dist/NYXI_Chaos_Tool (no install needed).
# Needs a Python with Tk (Arch: sudo pacman -S python tk; Debian/Ubuntu: sudo apt install python3-tk).
set -euo pipefail
cd "$(dirname "$0")"
PY=""
for p in ${PYTHON:-} python3 python3.13 python3.12 python3.11 /usr/bin/python3 /usr/bin/python3.12; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import tkinter, venv' 2>/dev/null; then PY="$p"; break; fi
done
if [ -z "$PY" ]; then
    echo "No Python with Tk found; the app would build but could not open its window." >&2
    exit 1
fi
echo "Using $PY ($("$PY" --version))"
rm -rf .build-venv
"$PY" -m venv .build-venv
.build-venv/bin/pip install --quiet pyinstaller sv-ttk
.build-venv/bin/python -m PyInstaller --noconfirm --onefile --windowed --name NYXI_Chaos_Tool --collect-data sv_ttk --collect-submodules nyxitool \
    --add-data "nyxitool/helpers:nyxitool/helpers" --add-data "nyxitool/icon.png:nyxitool" nyxi-tool.py
# a build without Tk opens no window at all; refuse to hand that out
# (list the bundled files; the archive is compressed, so searching its bytes is unreliable)
if ! .build-venv/bin/pyi-archive_viewer -l dist/NYXI_Chaos_Tool 2>/dev/null | grep "_tkinter" >/dev/null; then
    echo "Built program has no Tk support; not usable." >&2
    exit 1
fi
echo "Built dist/NYXI_Chaos_Tool"
