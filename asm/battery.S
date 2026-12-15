# Battery read-out command for the KeyLinker channel (NYXI Chaos tool).
# Jumped to from 0x1004AC1A, which held "addi a4,zero,0x91" (the info-command check).
# Command 0x93 replies: [0]=0x19 [1]=len 0x0B [2]=index [3]=session byte
#   [4]=0x93 [5]=smoothed battery level (0x113B2) [6]=battery status flags (0x112DB)
#   [7]=stability counter (0x112E7) [8]=live reading (ADC >> 2) [9]=power bits (reg 0x6C >> 19)
#   [10]=CRC (added by the stock tail).
# Live registers from the stock dispatcher: a5 = command, s1 = reply buffer 0x116CC.
    .option norvc
    .text
    .globl _start
_start:
    li    a4, 0x93
    bne   a5, a4, 2f
    sb    a4, 4(s1)
    lui   a3, 0x11
    lbu   a4, 0x3b2(a3)
    sb    a4, 5(s1)
    lbu   a4, 0x2db(a3)
    sb    a4, 6(s1)
    lbu   a4, 0x2e7(a3)
    sb    a4, 7(s1)
    li    a4, 0
    lui   a3, 0x12
    lw    a3, 0x7c(a3)          # ADC block pointer used by the stock battery routine
    beqz  a3, 1f
    lw    a4, 0x30(a3)
    srli  a4, a4, 2
1:  sb    a4, 8(s1)
    lw    a4, 0x6c(zero)
    srli  a4, a4, 19
    andi  a4, a4, 3
    sb    a4, 9(s1)
    li    a5, 0x0b
    j     TAIL                  # stock: sb a5,1(s1), CRC, send
2:  li    a4, 0x91
    j     BACK                  # stock: bne a5,a4,... (the info-command check)
