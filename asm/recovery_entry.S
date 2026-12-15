# Recovery-entry startup routine (NYXI Chaos tool), loaded by the chip's ROM to 0x10800.
# Hold Turbo (PB5, active low) while the controller powers on -> the ROM's own USB recovery
# loader (0x80CA2, the routine the ROM runs when no startup slot works).
# Turbo not held -> return to the ROM, which goes on to the next startup slot and boots the
# firmware normally. Uses only t0-t3; the ROM's saved registers and stack are left alone.
    .option norvc
    .text
    .globl _start
_start:
    lw    t0, 0x650(zero)       # GPIOB digital enable
    lw    t1, 0x64c(zero)       # GPIOB direction
    lw    t2, 0x65c(zero)       # GPIOB pull-up
    ori   t3, t0, 0x20
    sw    t3, 0x650(zero)
    ori   t3, t1, 0x20          # PB5 = input
    sw    t3, 0x64c(zero)
    ori   t3, t2, 0x20          # PB5 pull-up on (as the firmware sets it)
    sw    t3, 0x65c(zero)
    li    t3, 0x4000            # let the pull-up settle
1:  addi  t3, t3, -1
    bnez  t3, 1b
    lw    t3, 0x648(zero)       # GPIOB input
    sw    t0, 0x650(zero)       # put the three registers back as the ROM left them
    sw    t1, 0x64c(zero)
    sw    t2, 0x65c(zero)
    andi  t3, t3, 0x20
    bnez  t3, 2f                # high = Turbo not pressed
    li    t0, 0x80CA2
    jr    t0
2:  ret
