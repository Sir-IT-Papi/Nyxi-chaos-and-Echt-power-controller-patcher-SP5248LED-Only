# Xbox mode: send the battery report the descriptor already declares (report 4, one byte of
# flags in the real Xbox One format: bit 7 online, bit 4 charging, bits 3-2 = 10 battery pack,
# bits 1-0 level 0..3). Jumped to from the end of the Xbox report builder (0x10016918, which
# set a4 = 0x11 and a5 = 0x11000 there); once every 256 ticks (1.28 s) the input report in the
# send buffer is swapped for the battery report for that tick. Input reports are re-sent for
# 6 ticks after any change, so no button press is lost.
    .option norvc
    .text
    .globl _start
_start:
    li    a4, 0x11              # the two instructions this replaces: report length 17
    lui   a5, 0x11
    lui   t0, 0x11
    lbu   t1, 0x36(t0)          # tick counter, +1 every 5 ms
    bnez  t1, 9f
    lbu   t1, 0x31(t0)          # battery bits (Switch format: 0x80 full .. 0x20 critical)
    li    t2, 0x88              # online, battery pack
    andi  t3, t1, 0x80
    bnez  t3, 3f
    andi  t3, t1, 0x40
    bnez  t3, 2f
    andi  t3, t1, 0x20
    beqz  t3, 4f
    ori   t2, t2, 1
    j     4f
2:  ori   t2, t2, 2
    j     4f
3:  ori   t2, t2, 3
4:  lbu   t1, 0x35c(t0)         # charge state: 2 = charging
    li    t3, 2
    bne   t1, t3, 5f
    ori   t2, t2, 0x10
5:  li    t1, 4
    sb    t1, 0x85(t0)          # report id 4
    sb    t2, 0x86(t0)          # flags
    li    a4, 3                 # length: A1 04 flags
    li    t1, 1
    sb    t1, 8(t0)             # send this tick
9:  j     BACK
