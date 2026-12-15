#!/usr/bin/env python3
"""Rebuild every firmware addition from its source here and check it is byte-for-byte what the app
writes. Needs riscv64-unknown-elf binutils and clang (for recovery_startup.c)."""
import os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from nyxitool import features as F, startup                      # noqa: E402

AS = ["riscv64-unknown-elf-as", "-mabi=ilp32"]
LD = ["riscv64-unknown-elf-ld", "-m", "elf32lriscv"]


def asm(src, addr, march="rv32im", **syms):
    with tempfile.TemporaryDirectory() as d:
        o, e, b = (os.path.join(d, x) for x in ("a.o", "a.elf", "a.bin"))
        subprocess.run(AS + [f"-march={march}", os.path.join(HERE, src), "-o", o], check=True)
        subprocess.run(LD + [f"-Ttext={addr:#x}"] + [f"--defsym={k}={v:#x}" for k, v in syms.items()]
                       + [o, "-o", e], check=True)
        subprocess.run(["riscv64-unknown-elf-objcopy", "-O", "binary", e, b], check=True)
        return open(b, "rb").read()


def c_startup():
    with tempfile.TemporaryDirectory() as d:
        src, o, eo, ld, elf, b = (os.path.join(d, x) for x in ("s.c", "s.o", "e.o", "l.ld", "s.elf", "s.bin"))
        open(os.path.join(d, "e.S"), "w").write(".section .text.entry\n.globl _start\n_start:\n    j startup\n")
        open(ld, "w").write("ENTRY(_start)\nSECTIONS { . = 0x10800; .text : { *(.text.entry) *(.text*) "
                            "*(.rodata*) *(.srodata*) } /DISCARD/ : { *(.comment) *(.riscv.attributes) } }\n")
        cc = ["clang", "--target=riscv32", "-march=rv32imc", "-mabi=ilp32", "-Os", "-ffreestanding",
              "-fno-builtin", "-nostdlib", "-mno-relax", "-c"]
        subprocess.run(cc + [os.path.join(HERE, "recovery_startup.c"), "-o", o], check=True)
        subprocess.run(["clang", "--target=riscv32", "-march=rv32imc", "-c", os.path.join(d, "e.S"), "-o", eo],
                       check=True)
        subprocess.run(LD + ["-T", ld, eo, o, "-o", elf], check=True)
        subprocess.run(["riscv64-unknown-elf-objcopy", "-O", "binary", elf, b], check=True)
        return open(b, "rb").read()


checks = [
    ("ring_profiles.S", asm("ring_profiles.S", F.RING_CODE_ADDR, "rv32imc", CFG=F.RING_CFG_ADDR, BACK=0x100136FE),
     bytes.fromhex(F.RING_CODE)),
    ("power_on_modes.S", asm("power_on_modes.S", F.MODE_CODE_ADDR, TBL=F.MODE_TABLE_ADDR, STORE=0x100164EA,
                             NONE=0x100164F0)[:len(F.MODE_CODE) // 2], bytes.fromhex(F.MODE_CODE)),
    ("battery_meter.S", asm("battery_meter.S", F.METER_CODE[0], BACK=0x10004458), bytes.fromhex(F.METER_CODE[2])),
    ("battery.S", asm("battery.S", F.BATTERY_CODE[0], TAIL=0x1004AC64, BACK=0x1004AC1E),
     bytes.fromhex(F.BATTERY_CODE[1])),
    ("preset_leds.S", asm("preset_leds.S", F.PERLED_CODE_ADDR, BACK=0x10012DBC, V_PRESET=0x56F44),
     bytes.fromhex(F.PERLED_CODE) + bytes(F.PERLED_SNAP[0] - F.PERLED_CODE_ADDR - len(F.PERLED_CODE) // 2)
     + bytes.fromhex(F.PERLED_SNAP[1])),
    ("xbox_battery.S", asm("xbox_battery.S", F.XBOX_BATTERY_ADDR, BACK=0x1001691C), bytes.fromhex(F.XBOX_BATTERY_CODE)),
    ("idle_off.S", asm("idle_off.S", F.IDLE_ADDR)[:-4], bytes.fromhex(F.IDLE_CODE)),
    ("recovery_entry.S", asm("recovery_entry.S", 0x10800), startup.STUB),
    ("recovery_startup.c", c_startup(), startup.CODE),
]


def ds4():
    out = subprocess.run(["sh", os.path.join(HERE, "ds4", "build.sh")], capture_output=True, text=True, check=True).stdout
    secs = [l.split() for l in out.splitlines() if not l.startswith("sym")]
    built = b"".join(bytes.fromhex(h) for _, _, h in secs)
    used = b"".join(bytes.fromhex(h) for _, h in F.DS4_CODE) + bytes.fromhex(F.DS4_TRAMP[1])
    return built, used


checks.append(("ds4/ (PS4 mode, ring effects, warnings, Switch fixes)", *ds4()))
sys.path.insert(0, os.path.join(HERE, "ds4"))
import pack                                                       # noqa: E402
checks.append(("ds4/pack.py regions = features.DS4_HOLES", repr(pack.REGIONS).encode(), repr(F.DS4_HOLES).encode()))
bad = 0
for name, built, used in checks:
    same = built == used
    bad += not same
    print(f"[{' OK ' if same else 'FAIL'}] {name}: {len(built)} bytes" + ("" if same else " DIFFERENT"))
sys.exit(1 if bad else 0)
