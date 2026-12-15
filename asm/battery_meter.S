# Battery level on the 4 player lights (NYXI Chaos tool). Jumped to from 0x10004454, where the
# stock code stores the player-light pattern: "sb a4,0x1e(s0)". While connected (pattern 9 or 6,
# link state 3, not Switch mode, not pairing) the pattern becomes 1-4 lights from the battery
# reading at 0x113B2; the thresholds (70 / 60 / 50 here) are set by the app.
    .option norvc
    .text
    .globl _start
_start:
    li    t0, 9
    beq   a4, t0, 1f
    li    t0, 6
    bne   a4, t0, 9f
1:  lui   a3, 0x11
    lbu   a3, 0x35d(a3)         # link state
    li    t0, 3
    bne   a3, t0, 9f
    lui   a3, 0x11
    lbu   a3, 0x2b4(a3)         # mode: 6 = Switch (the console sets its own lights)
    li    t0, 6
    beq   a3, t0, 9f
    lui   a3, 0x11
    lbu   a3, 0x239(a3)         # 2 = pairing
    li    t0, 2
    beq   a3, t0, 9f
    lui   a3, 0x11
    lbu   a3, 0x3b2(a3)         # battery reading
    li    a4, 0xf
    li    t0, 70
    bgeu  a3, t0, 9f
    li    a4, 7
    li    t0, 60
    bgeu  a3, t0, 9f
    li    a4, 3
    li    t0, 50
    bgeu  a3, t0, 9f
    li    a4, 1
9:  sb    a4, 0x1e(s0)          # the stock store
    j     BACK
