# Glue between the stock firmware and ds4.c. Flash code (runs in place).
    .option norvc

# Jumped to (no link) from the GET_REPORT branch at 0x1000A0F8, where s0 = HID slot and
# s1 = request; the stock function has saved ra, so calling C here is safe.
    .section .text.stub_get_hook, "ax"
    .balign 4
    .globl get_hook
get_hook:
    mv    a0, s0
    mv    a1, s1
    call  ds4_get_report
    bnez  a0, 1f
    li    s2, 10                # the two stock instructions this replaces
    mv    a2, s2
    j     GET_CONT              # = 0x1000A0FC
1:  j     GET_SEND              # = 0x1000A0A8: reply is ready, request sending it

# Jumped to (no link) from 0x14B00 in the RAM output-report handler: a5 = mode.
    .section .text.stub_out_hook, "ax"
    .balign 4
    .globl out_hook
out_hook:
    li    t0, 1
    bne   a5, t0, 2f
    call  ds4_output
    lui   t1, %hi(0x14B7C)      # normal return of that function
    jalr  zero, %lo(0x14B7C)(t1)
2:  li    a4, 2                 # stock: c.li a4,2 ; bne a5,a4,0x14B7C
    beq   a5, a4, 3f
    lui   t1, %hi(0x14B7C)
    jalr  zero, %lo(0x14B7C)(t1)
3:  lui   t1, %hi(0x14B06)
    jalr  zero, %lo(0x14B06)(t1)

# Called (ra = 0x54DAC) in place of the ring LED output 0x50164 (takes no arguments).
    .section .text.stub_led_hook, "ax"
    .balign 4
    .globl led_hook
led_hook:
    addi  sp, sp, -16
    sw    ra, 12(sp)
    call  ds4_led               # a0 = 1 if it changed the ring
    sw    a0, 8(sp)
    lui   t1, %hi(0x50164)
    jalr  ra, %lo(0x50164)(t1)  # send the ring colours
    lw    a0, 8(sp)
    beqz  a0, 1f
    call  ds4_led_restore       # put the firmware's own colours back
1:  lw    ra, 12(sp)
    addi  sp, sp, 16
    ret

# Switch mode, SPI flash read reply (RAM 0x55560, in place of "li a3,61"): a5 = address low byte,
# s2 = request (0x11244), s0 = reply (0x11084). The stock code answers only by the low byte and
# knows 0x603D and 0x8010 as whole blocks; drivers that read the parts (Linux hid-nintendo:
# 0x8012, 0x801D, 0x6046) got zeros. Serve those parts here; everything else goes on as before.
    .section .text.stub_spi_hook, "ax"
    .balign 4
    .globl spi_hook
spi_hook:
    lbu   a4, 15(s2)            # length
    lbu   t0, 12(s2)            # address high byte
    li    t1, 0x46
    bne   a5, t1, 1f
    li    t1, 0x60
    bne   t0, t1, 9f
    li    a1, 0x1004F209        # factory calibration, right stick
    j     5f
1:  li    t1, 0x80
    bne   t0, t1, 9f
    li    t1, 0x12
    bne   a5, t1, 2f
    li    a1, 0x1004F22E        # user calibration data, left stick (after its 0xB2A1 marker)
    j     5f
2:  li    t1, 0x1D
    bne   a5, t1, 9f
    li    a1, 0x1004F239        # user calibration data, right stick
5:  mv    a2, a4
    li    t1, 9
    bleu  a2, t1, 6f
    mv    a2, t1
6:  addi  a0, s0, 21            # reply data (0x11099)
    lui   t1, %hi(0x55594)
    jalr  zero, %lo(0x55594)(t1)   # stock tail: restore registers, copy a2 bytes a1 -> a0
9:  li    a3, 61                # the instruction we replaced
    lui   t1, %hi(0x55564)
    jalr  zero, %lo(0x55564)(t1)

# Switch modes without pairing again (modes.c). Three small patches in the stock mode change
# (0x1001642A-0x10016461, pairing state 5 just set, a2 = s0 = 0x11000):
#   0x1001644E  jal 0x1003B426  -> jal swap_hook: keep/restore the hosts, then the stock call
#   0x1001645A  (li a4,-1 / lui a5,0x12 / sb a4,212(a5))  -> j cap_changed ; j cap_same
#   0x10016446  beq a4,a5,0x10016462 (mode unchanged)    -> beq a4,a5,0x1001645E (j cap_same)
    .section .text.stub_swap_hook, "ax"
    .balign 4
    .globl swap_hook
swap_hook:                      # called (ra = 0x10016452) in place of 0x1003B426
    addi  sp, sp, -16
    sw    ra, 12(sp)
    call  swap_now
    lw    ra, 12(sp)
    addi  sp, sp, 16
    lui   t1, %hi(0x1003B426)
    jalr  zero, %lo(0x1003B426)(t1)    # the stock call, returning to 0x10016452

    .section .text.stub_cap, "ax"
    .balign 4
    .globl cap_changed
    .globl cap_same
cap_changed:                    # the mode changed: the instructions we replaced, then the check
    li    a4, -1
    lui   a5, 0x12
    sb    a4, 212(a5)           # 0x120D4 = 0xFF
cap_same:                       # Capture held: reconnect to this mode's last host, don't pair
    lui   t0, 0x11
    lbu   t1, 0x2ba(t0)         # remapped buttons, byte 2 (Capture = 0x20)
    andi  t1, t1, 0x20
    beqz  t1, 1f
    li    t1, 3
    sb    t1, 0x239(t0)         # pairing state 3: reconnect (5 = pair)
    lbu   t1, 0x2b4(t0)         # the mode just chosen ...
    sb    t1, 0x200(t0)         # ... saved by the main loop to settings 0x400 ...
    li    t1, 2
    sb    t1, -0x31(t0)         # ... now (0x10FCF = 2, as after a finished pairing)
1:  lui   t1, %hi(0x10016462)
    jalr  zero, %lo(0x10016462)(t1)
