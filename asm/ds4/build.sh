#!/bin/sh
# Build the PS4 mode / ring effects / Switch-fix code and pack it into free gaps of the firmware.
# Prints "region ADDRESS HEX", "tramp ADDRESS HEX" and "sym NAME ADDRESS" lines (see pack.py).
# Needs clang and riscv64-unknown-elf binutils.
set -e
exec python3 "$(cd "$(dirname "$0")" && pwd)/pack.py"
