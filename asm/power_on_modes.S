# Power-on mode buttons (NYXI Chaos tool). Jumped to from 0x10016410, replacing the stock
# "andi a1,a4,0x18" check of Y/X. Table at TBL: entries of (byte offset, bit mask, mode),
# checked in order; mask 0 ends the table. First held button wins.
# Live registers from the stock code: a2 = 0x11000, a5 = pairing-window counter (kept for
# the no-button path).
    .option norvc
    .text
    .globl _start
_start:
    lui   t1, %hi(TBL)
    addi  t1, t1, %lo(TBL)
    lui   t2, 0x11
    addi  t2, t2, 0x2b8         # button bytes after remapping
1:  lbu   t0, 1(t1)             # mask
    beqz  t0, 2f
    lbu   a1, 0(t1)             # byte offset
    add   a1, a1, t2
    lbu   a1, 0(a1)
    and   a1, a1, t0
    addi  t1, t1, 3
    beqz  a1, 1b
    lbu   a4, -1(t1)            # mode for this button
    lui   a5, 0x11
    j     STORE                 # stock: sb a4,0x2b4(a5) then continue to "mode chosen"
2:  li    a1, 0
    j     NONE                  # stock no-button path (counts to 600, then the no-button mode)
