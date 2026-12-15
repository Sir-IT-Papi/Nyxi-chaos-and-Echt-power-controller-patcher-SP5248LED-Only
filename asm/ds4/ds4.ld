ENTRY(ds4_report)
SECTIONS {
    .cfg    0x10011094 : { KEEP(*(.cfg)) KEEP(*(.cfg.fx)) }
    .cal    0x10017FF4 : { *(.text.cal) }
    .extra  0x1002A498 : { *(.text.extra) }
    .led    0x1003BCAC : { *(.text.led) }
    .low    0x10045EC0 : { *(.text.low) }
    .report 0x10029A34 : { *(.text.report) }
    .get    0x10029C48 : { *(.text.get) *(.text.crc) *(.rodata*) *(.srodata*) }
    .fx1    0x10017D68 : { *(.text.fx1) }
    .fx2    0x1001BD98 : { *(.text.fx2) }
    .fx3    0x1002A314 : { *(.text.fx3) }
    .fx4    0x1003BB14 : { *(.text.fx4) }
    .fx5    0x1002A124 : { *(.text.fx5) }
    .out    0x10029E50 : { *(.text.out) *(.text.stubs) }
    /DISCARD/ : { *(.comment) *(.riscv.attributes) *(.data*) *(.bss*) *(.sdata*) *(.sbss*) }
}
