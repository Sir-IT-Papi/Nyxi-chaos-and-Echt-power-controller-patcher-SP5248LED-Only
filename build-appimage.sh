#!/usr/bin/env bash
# Build NYXI_Chaos_Tool-x86_64.AppImage on Linux (needs python3 and internet access).
set -euo pipefail
cd "$(dirname "$0")"
python3 -m venv .build-venv
.build-venv/bin/pip install --quiet python-appimage
rm -rf build-recipe && cp -r packaging build-recipe
echo "$(pwd)" > build-recipe/requirements.txt          # install this folder into the AppImage
.build-venv/bin/python-appimage build app -p 3.12 build-recipe
mv -f nyxi-tool-x86_64.AppImage NYXI_Chaos_Tool-x86_64.AppImage 2>/dev/null || true
ls -l ./*.AppImage
