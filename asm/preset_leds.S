# Per-LED colours for any of the 8 ring presets (NYXI Chaos tool). Hooked from 0x10012DB6, the
# start of the ring's set-colours routine set_leds(a0 = 4 palette indices, a1 = brightness).
# When all four indices are the same preset k (0-7) and bit k of MASK is set, the four colours come
# from TABLE + 12*k (sending order) instead of palette entry k. Anything else runs the stock routine.
# Since app 1.8.0 both exits also record what was drawn for the ring effects (asm/ds4/fx.c):
# V_PRESET = 0x80 | k, V_PRESET+1 = brightness, V_PRESET+4.. = the 12 bytes written; or
# V_PRESET = 0 when the stock routine draws instead.
    .option norvc
    .text
    .globl _start
_start:
    lbu   t0, 0(a0)
    lbu   t1, 1(a0)
    bne   t0, t1, stock
    lbu   t1, 2(a0)
    bne   t0, t1, stock
    lbu   t1, 3(a0)
    bne   t0, t1, stock
    li    t1, 8
    bgeu  t0, t1, stock
    lui   t1, %hi(MASK)
    lbu   t1, %lo(MASK)(t1)
    srl   t1, t1, t0
    andi  t1, t1, 1
    beqz  t1, stock
    li    t1, 12
    mul   t1, t0, t1
    lui   t2, %hi(TABLE)
    addi  t2, t2, %lo(TABLE)
    add   t1, t1, t2            # source: this preset's 4 colours
    lui   t2, 0x11
    addi  t2, t2, 0x3e0         # LED buffer 0x113E0
    li    t3, 12
    li    t4, 255
1:  lbu   t0, 0(t1)
    mul   t0, t0, a1            # scale by brightness, as the stock routine does
    divu  t0, t0, t4
    sb    t0, 0(t2)
    addi  t1, t1, 1
    addi  t2, t2, 1
    addi  t3, t3, -1
    bnez  t3, 1b
    j     SNAP
stock:
    lui   a6, 0x11              # the two instructions the hook replaced
    lui   a7, 0x1004c
    j     STOCK0
    .balign 4
MASK:
    .byte 0, 0, 0, 0
TABLE:
    .space 96
SNAP:                           # after TABLE: record preset k, the brightness and what we drew
    lbu   t0, 0(a0)
    ori   t0, t0, 0x80
    lui   t1, %hi(V_PRESET)
    addi  t1, t1, %lo(V_PRESET)
    sb    t0, 0(t1)
    sb    a1, 1(t1)
    lui   t2, 0x11
    addi  t2, t2, 0x3e0         # LED buffer 0x113E0
    li    t3, 12
2:  lbu   t0, 0(t2)
    sb    t0, 4(t1)             # V_PRESET + 4 = the snapshot
    addi  t1, t1, 1
    addi  t2, t2, 1
    addi  t3, t3, -1
    bnez  t3, 2b
    ret
STOCK0:                         # the stock routine draws: no preset of ours on the ring
    lui   t1, %hi(V_PRESET)
    sb    zero, %lo(V_PRESET)(t1)
    j     BACK
