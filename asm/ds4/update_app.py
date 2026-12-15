#!/usr/bin/env python3
"""Rebuild asm/ds4 (pack.py) and write the result into nyxitool/features.py: the block between
'# >>> ds4 build' and '# <<< ds4 build'. Run after changing ds4.c, fx.c, stubs.S or tramp.S;
asm/verify_sources.py then checks the app matches the sources."""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
FEATURES = os.path.join(HERE, "..", "..", "nyxitool", "features.py")
sys.path.insert(0, HERE)
import pack  # noqa: E402

out = subprocess.run([sys.executable, os.path.join(HERE, "pack.py")], check=True, capture_output=True,
                     text=True).stdout
regions = [(int(a, 16), h) for kind, a, h in (l.split() for l in out.splitlines() if l.startswith("region "))]
tramp = next(l.split()[2] for l in out.splitlines() if l.startswith("tramp "))
syms = {n: int(a, 16) for _, n, a in (l.split() for l in out.splitlines() if l.startswith("sym "))}
if syms["CFG"] != pack.CFG_ADDR or syms["FX"] != pack.CFG_ADDR + 16:
    sys.exit("update_app: the settings block moved; the app expects CFG at 0x10011094 and FX right after")

lines = ["# >>> ds4 build (asm/ds4/update_app.py writes this block; do not edit by hand)", "DS4_CODE = ["]
lines += [f'    (0x{a:08X}, "{h}"),' for a, h in regions]
lines += ["]", f'DS4_TRAMP = (0x10007B98, "{tramp}")         # runs in RAM at 0x53F98',
          "DS4_SYMS = {" + ", ".join(f'"{k}": 0x{v:08X}' for k, v in syms.items()) + "}",
          "DS4_HOLES = [" + ", ".join(f"(0x{a:08X}, 0x{n:X})" for a, n in pack.REGIONS) + "]",
          "# <<< ds4 build"]
src = open(FEATURES).read()
new, n = re.subn(r"# >>> ds4 build.*?# <<< ds4 build", "\n".join(lines), src, flags=re.S)
if n != 1:
    sys.exit("update_app: markers not found in features.py")
open(FEATURES, "w").write(new)
print(f"features.py: {len(regions)} regions, {sum(len(h) // 2 for _, h in regions)} bytes")
