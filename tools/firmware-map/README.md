# Re-create the firmware map yourself

These scripts load a NYXI Chaos / ECHTPower controller firmware into
[Ghidra](https://github.com/NationalSecurityAgency/ghidra) (free, open source) with the right
memory layout, so you can browse and decompile it. No vendor code is included here: you need
your own firmware (`nyxi-tool` can extract the code from your backup or from the official
updater) and your own copy of the chip's boot ROM if you want ROM calls named.

1. Get the code: `python -m nyxitool extract-code SOURCE app.bin --split`.
2. `--split` also writes the three blocks that run from RAM (copied there at start-up):
   `app_ram_14400.bin` (`app.bin[0x200:0x3C00]`), `app_ram_50000.bin` (`[0x3C00:0x7C00]`) and
   `app_ram_54000.bin` (`[0x7C00:0xA000]`). Put them, and optionally `rom.bin`, next to `Setup.java`
   (the script finds them there).
3. Import and analyse (about 30 seconds):

       analyzeHeadless PROJECT_DIR nyxi -import app.bin -loader BinaryLoader \
         -loader-baseAddr 0x10000000 -processor RISCV:LE:32:RV32IMC \
         -scriptPath . -preScript Setup.java
       analyzeHeadless PROJECT_DIR nyxi -process app.bin -scriptPath . -postScript MoreFuncs.java

4. Open the project in the Ghidra GUI, or export everything with `Export.java`.

`labels.txt` names the functions identified so far; `docs/FIRMWARE_MAP.md` explains them.
