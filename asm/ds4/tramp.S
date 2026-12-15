# Trampolines in RAM code (stored at flash 0x10007B98, run at RAM 0x53F98): RAM code cannot
# reach flash with a single jal, so these bridge the four RAM hook sites to flash.
    .option norvc
    .text
    .globl _start
_start:
t_report:                       # from 0x54A62 (jump): build the DS4 report, then continue
    auipc t1, %pcrel_hi(DS4_REPORT)
    jalr  ra, %pcrel_lo(t_report)(t1)
    j     SEND_LOGIC            # = 0x54934, stock send logic
t_out:                          # from 0x14B00 (jump)
    auipc t1, %pcrel_hi(OUT_HOOK)
    jalr  zero, %pcrel_lo(t_out)(t1)
t_led:                          # from 0x54DA8 (call)
    auipc t1, %pcrel_hi(LED_HOOK)
    jalr  zero, %pcrel_lo(t_led)(t1)
t_spi:                          # from 0x55560 (jump): Switch-mode SPI read dispatch
    auipc t1, %pcrel_hi(SPI_HOOK)
    jalr  zero, %pcrel_lo(t_spi)(t1)
