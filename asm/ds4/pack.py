#!/usr/bin/env python3
"""Build the PS4 mode / effects / Switch-fix code and pack it into free gaps of the firmware.

Every function and every constant goes into its own section; the settings block (CFG, then FX)
stays at a fixed address because the app writes it. Everything else is placed best-fit into
REGIONS: runs of zero bytes in the stock firmware that lie between functions, with nothing in the
firmware pointing into them (checked against the firmware map; see docs/FIRMWARE_MAP.md). The app
lists the same regions (features.DS4_HOLES) so a rebuild without these features zeroes them again.

Prints "region ADDRESS HEX" for each region used, "tramp ADDRESS HEX" and "sym NAME ADDRESS".
Needs clang and riscv64-unknown-elf binutils. Fails if anything does not fit."""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_ADDR = 0x10011094
REGIONS = [                     # (start, size); the first one holds the settings block
    (0x10011094, 0x16C), (0x10017FF4, 0x1D8), (0x10029A34, 0x1CC), (0x10029C48, 0x1B8),
    (0x10029E50, 0x1B0), (0x1002A498, 0x168), (0x1003BCAC, 0x14C), (0x10045EC0, 0x140),
    (0x10017D68, 0x94), (0x1001BD98, 0x64), (0x1001BF80, 0x78), (0x1002A124, 0xD8),
    (0x1002A2AC, 0x4C), (0x1002A314, 0xE8), (0x1003BB14, 0xE8), (0x100401A4, 0x58),
    (0x10046118, 0xE0), (0x1002A6C4, 0x38), (0x1002A9C8, 0x34), (0x1000CE60, 0xA0),
    (0x1000CF18, 0xE0), (0x10010354, 0xA8),
]
CC = ["clang", "--target=riscv32", "-march=rv32imc", "-mabi=ilp32", "-Oz", "-ffreestanding", "-fno-builtin",
      "-nostdlib", "-mno-relax", "-fno-jump-tables", "-mcmodel=medany", "-ffunction-sections",
      "-fdata-sections", "-c"]
SYMS = ["get_hook", "out_hook", "led_hook", "spi_hook", "ds4_report", "swap_hook", "cap_changed", "cap_same", "swap_now"]
TRAMP_AT = 0x53F98


def run(*a, **k):
    return subprocess.run(list(a), check=True, capture_output=True, text=True, **k).stdout


def sections(obj):
    out = []
    for line in run("riscv64-unknown-elf-readelf", "-S", "-W", obj).splitlines():
        m = re.match(r"\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+\S+\s+\S+\s+([0-9a-f]+)\s+\S+\s+(\S*)\s+\S+\s+\S+\s+(\d+)", line)
        if not m:
            continue
        name, typ, size, flags, align = m.group(1), m.group(2), int(m.group(3), 16), m.group(4), int(m.group(5))
        if "A" not in flags or size == 0:
            continue
        if typ == "NOBITS" or name.startswith((".data", ".bss", ".sdata", ".sbss")):
            sys.exit(f"pack: {obj} has writable data {name}; this code must not have any")
        out.append((name, size, max(align, 1)))
    return out


def main():
    with tempfile.TemporaryDirectory() as d:
        objs = []
        for src in ("ds4.c", "fx.c", "modes.c"):
            o = os.path.join(d, src + ".o")
            run(*CC, os.path.join(HERE, src), "-o", o)
            objs.append(o)
        o = os.path.join(d, "stubs.o")
        run("riscv64-unknown-elf-as", "-march=rv32imc", "-mabi=ilp32", os.path.join(HERE, "stubs.S"), "-o", o)
        objs.append(o)

        items, seen = [], set()
        for obj in objs:
            for name, size, align in sections(obj):
                if name in seen:
                    sys.exit(f"pack: section {name} appears twice; give the functions unique names")
                seen.add(name)
                if name not in (".cfg", ".cfg.fx"):
                    items.append((name, size, align))
        fixed = [n for n in (".cfg", ".cfg.fx") if n in seen]
        if fixed != [".cfg", ".cfg.fx"]:
            sys.exit("pack: the settings sections .cfg and .cfg.fx are missing")

        # best fit, largest first; region 0 starts after the settings block
        fill = []
        for start, size in REGIONS:
            fill.append({"start": start, "end": start + size, "at": start, "names": []})
        cfg_sizes = {n: s for o in objs for n, s, _ in sections(o) if n in (".cfg", ".cfg.fx")}
        fill[0]["at"] += cfg_sizes[".cfg"] + cfg_sizes[".cfg.fx"]
        for name, size, align in sorted(items, key=lambda x: -x[1]):
            best = None
            for r in fill:
                at = (r["at"] + align - 1) & -align
                left = r["end"] - (at + size)
                if left >= 0 and (best is None or left < best[0]):
                    best = (left, r, at)
            if best is None:
                free = sum(r["end"] - r["at"] for r in fill)
                sys.exit(f"pack: {name} ({size} bytes) does not fit; {free} bytes left in pieces")
            _, r, at = best
            r["names"].append(name)
            r["at"] = at + size

        script = ["SECTIONS {"]
        for i, r in enumerate(fill):
            body = " ".join(f"KEEP(*({n}))" for n in r["names"])
            if i == 0:
                body = "KEEP(*(.cfg)) KEEP(*(.cfg.fx)) " + body
            if body.strip():
                script.append(f"  .r{i} {r['start']:#x} : {{ {body} }}")
        script.append("  /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.note*) }")
        script.append("}")
        ld = os.path.join(d, "pack.ld")
        open(ld, "w").write("\n".join(script) + "\n")
        elf = os.path.join(d, "ds4.elf")
        run("riscv64-unknown-elf-ld", "-m", "elf32lriscv", "-T", ld, "--defsym=GET_CONT=0x1000A0FC",
            "--defsym=GET_SEND=0x1000A0A8", *objs, "-o", elf)

        # the linker must have put everything exactly where we planned, inside its region
        heads = {}
        for line in run("riscv64-unknown-elf-objdump", "-h", elf).splitlines():
            m = re.match(r"\s*\d+\s+(\.r\d+)\s+([0-9a-f]+)\s+([0-9a-f]+)", line)
            if m:
                heads[m.group(1)] = (int(m.group(3), 16), int(m.group(2), 16))
        for i, r in enumerate(fill):
            key = f".r{i}"
            if key not in heads:
                continue
            vma, size = heads[key]
            if vma != r["start"] or vma + size > r["end"]:
                sys.exit(f"pack: region {i} came out at {vma:#x}+{size:#x}, outside {r['start']:#x}-{r['end']:#x}")
            b = os.path.join(d, "r.bin")
            run("riscv64-unknown-elf-objcopy", "-O", "binary", "-j", key, elf, b)
            print(f"region {vma:#010x} {open(b, 'rb').read().hex()}")

        nm = {}
        for line in run("riscv64-unknown-elf-nm", elf).splitlines():
            p = line.split()
            if len(p) == 3:
                nm[p[2]] = int(p[0], 16)
        to = os.path.join(d, "tramp.o")
        te = os.path.join(d, "tramp.elf")
        tb = os.path.join(d, "tramp.bin")
        run("riscv64-unknown-elf-as", "-march=rv32im", "-mabi=ilp32", os.path.join(HERE, "tramp.S"), "-o", to)
        run("riscv64-unknown-elf-ld", "-m", "elf32lriscv", f"-Ttext={TRAMP_AT:#x}", "--defsym=SEND_LOGIC=0x54934",
            f"--defsym=DS4_REPORT={nm['ds4_report']:#x}", f"--defsym=OUT_HOOK={nm['out_hook']:#x}",
            f"--defsym=LED_HOOK={nm['led_hook']:#x}", f"--defsym=SPI_HOOK={nm['spi_hook']:#x}", to, "-o", te)
        run("riscv64-unknown-elf-objcopy", "-O", "binary", te, tb)
        print(f"tramp {TRAMP_AT:#x} {open(tb, 'rb').read().hex()}")
        for s in SYMS + ["CFG", "FX"]:
            print(f"sym {s} {nm[s]:#010x}")
        free = sum(r["end"] - r["at"] for r in fill)
        print(f"free {free}", file=sys.stderr)


if __name__ == "__main__":
    main()
