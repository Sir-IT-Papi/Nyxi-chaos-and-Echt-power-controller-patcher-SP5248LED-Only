# Ring profile colours (NYXI Chaos tool). Hooked from 0x100136F8 (ring tick entry).
# Data block at CFG (filled by the app):
#   CFG+0   12 bytes  generic profile, 4 LEDs x 3 bytes in sending order
#   CFG+12  12 bytes  Xbox profile
#   CFG+24  12 bytes  Switch profile
#   CFG+36  1 byte    blink while pairing: 0 = solid; n = on/off toggle every 2^n ms;
#                     0x80|n = soft pulse, one fade up and down every 512 * 2^n ms
#   CFG+37  1 byte    blink shift while reconnecting
#   CFG+38  1 byte    flags: bit0 = also while connected (solid), bit1 = also on USB (solid)
    .text
    .globl _start
_start:
    lui   a5, 0x11
    lbu   a4, 0x49(a5)          # factory test flag: keep stock behaviour
    bnez  a4, normal
    lui   t1, %hi(CFG)
    addi  t1, t1, %lo(CFG)
    lbu   t2, 38(t1)            # flags
    lbu   a4, 0x35d(a5)         # Bluetooth link: 3 = connected
    li    a3, 3
    bne   a4, a3, 1f
    andi  a4, t2, 1
    beqz  a4, normal
    li    a1, 0                 # solid
    j     pick
1:  lbu   a4, 0x2d(a5)          # host state: 4 = USB
    li    a3, 4
    bne   a4, a3, 2f
    andi  a4, t2, 2
    beqz  a4, normal
    li    a1, 0
    j     pick
2:  lbu   a1, 37(t1)            # reconnecting blink
    lbu   a4, 0x239(a5)         # pairing state 2 or 5 -> pairing blink
    li    a3, 2
    beq   a4, a3, 3f
    li    a3, 5
    bne   a4, a3, pick
3:  lbu   a1, 36(t1)
pick:
    mv    a0, t1                # generic
    lbu   a4, 0x2b4(a5)         # controller mode
    li    a3, 2
    bne   a4, a3, 4f
    addi  a0, t1, 12            # Xbox
    j     5f
4:  li    a3, 6
    bne   a4, a3, 5f
    addi  a0, t1, 24            # Switch
5:  lui   a3, 0x18
    lhu   a3, -0x2ee(a3)        # ring brightness (0x17D12)
    beqz  a1, 6f                # solid
    lw    a2, 0x4f0(a5)         # 1 ms counter
    andi  a4, a1, 0x80
    bnez  a4, 8f
    srl   a2, a2, a1
    andi  a2, a2, 1
    bnez  a2, 6f
    li    a3, 0                 # blink off phase
    j     6f
8:  andi  a1, a1, 0x1f          # soft pulse: triangle 0..255..0
    srl   a2, a2, a1
    andi  a2, a2, 0x1ff
    li    a4, 0x100
    bltu  a2, a4, 9f
    xori  a2, a2, 0x1ff
9:  srli  a4, a2, 3             # keep a glow at the bottom: 32..256
    sub   a2, a2, a4
    addi  a2, a2, 32
    mul   a3, a3, a2
    srli  a3, a3, 8
6:  lui   a5, 0x11
    addi  a5, a5, 0x3e0         # LED buffer
    li    a2, 12
    li    t0, 255
7:  lbu   a4, 0(a0)
    mul   a4, a4, a3
    divu  a4, a4, t0
    sb    a4, 0(a5)
    addi  a0, a0, 1
    addi  a5, a5, 1
    addi  a2, a2, -1
    bnez  a2, 7b
    ret                         # back to the ring tick's caller, which sends the buffer
normal:
    lbu   a5, 0x49(a5)          # displaced original instructions
    j     BACK
