# Fixed idle power-off time. Replaces the start-up call that reads it from settings key 0x444
# (jal at 0x10013C7C): stores the word below into the idle limit 0x11054 instead. The limit is
# counted in 5 ms ticks; 0xFFFFFFFF = never.
    .option norvc
    .text
    .globl _start
_start:
    lui   t0, 0x11
    auipc t1, 0
    lw    t1, 16(t1)            # value, 16 bytes after the auipc
    sw    t1, 0x54(t0)
    ret
value:
    .word 0                     # filled in by nyxi-tool
