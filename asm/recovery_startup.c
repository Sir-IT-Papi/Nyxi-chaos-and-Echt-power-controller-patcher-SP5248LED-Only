/*
 * Startup routine for SP5248LED controllers (NYXI Chaos tool). Written for this project.
 *
 * The chip's ROM loads this from a startup slot to 0x10800 and calls it. It finds the firmware
 * the slot describes, checks it, sets up the chip's flash window and jumps into the firmware.
 * Any failed check returns to the ROM, which then tries the next slot or starts recovery mode.
 * Holding Turbo while the controller powers on skips all of this and starts the ROM's USB
 * recovery loader instead, so recovery mode stays reachable whatever the firmware does.
 *
 * Slot layout used (offsets from the slot start, all written by the app):
 *   0x040  region table, 64 bytes, scrambled with key 0x50504158 ^ (tcrc * 0x10001)
 *   0x080  tcrc: CRC16 of the plain region table
 *   0x0C0  "DOWN" block, 64 bytes, byte sum 0; u16 at +0x14 = bank number (flash offset / 32 KB)
 * Region table entry (16 bytes): u32 address, u32 size, ..., u8 +0xE "check", u8 +0xF "keyed".
 * Region header (16 bytes at the region address): u32 magic, u32 data offset, u32 data size,
 *   u16 header size (0x10), u16 CRC16 of the first 14 bytes; then one CRC16 per 512-byte block.
 */
#include <stdint.h>

#define REG(a)  (*(volatile uint32_t *)(a))
#define R8(a)   (*(volatile uint8_t *)(a))
#define R16(a)  (*(volatile uint16_t *)(a))

/* ROM boot context (0x12040), filled in by the ROM before it calls us */
#define CTX_BASE    0x12040      /* u32: flash address of this slot            */
#define CTX_SOURCE  0x1204A      /* u8 : boot source                             */
#define CTX_STAGE   0x1204B      /* u8 : furthest boot stage reached             */
#define CTX_READ    0x1204C      /* fn : flash read (dst, addr, len, key, crcinit) -> ok, CRC in 0x344 */

/* Working memory, the same RAM area the ROM's boot code uses */
#define REGIONS     0x120A0
#define DOWN        0x12060
#define RHDR        0x120E0
#define XIP         0x120F0      /* flash window description handed to the ROM */
#define BLOCK       0x12118
#define TRIM        0x54000      /* calibration bytes the firmware reads at start */
#define BANKINFO    0x54010      /* which bank / slot we started from, for the firmware's updater */

#define XAPP        0x50504158u
#define XIP_KEY     0xC4816401u  /* flash window key: the firmware regions are scrambled with it */
#define MAGIC_DOWN  0xCED7CFC4u
#define MAGIC_CODE  0xC4CFC3D8u
#define MAGIC_RES   0xD3C5D2D8u

typedef int (*read_fn)(void *dst, uint32_t addr, uint32_t len, uint32_t key, uint32_t crcinit);
typedef void (*v_fn)(void);
typedef void (*p_fn)(uint32_t);
typedef uint32_t (*u_fn)(void);
typedef void *(*memset_fn)(void *, int, uint32_t);

#define ROM_CLOCKS     ((v_fn)0x8007C)
#define ROM_CHIPKEY    ((u_fn)0x80064)
#define ROM_PUTC_HOOK  ((p_fn)0x8401C)
#define ROM_XIP_OFF    ((v_fn)0x84000)
#define ROM_XIP_ON     ((p_fn)0x8402C)
#define ROM_MEMSET     ((memset_fn)0x84040)

static void wait(uint32_t n) { for (volatile uint32_t i = 0; i < n; i++) { } }

static void stage(uint8_t s) { if (R8(CTX_STAGE) < s) R8(CTX_STAGE) = s; }

/* debug UART: the ROM prints through this */
static void putc_uart(uint32_t c) { REG(0x4C) = c; while (!(REG(0x40) & 0x100)) { } }

static uint16_t crc_hw(const uint8_t *p, uint32_t n, uint16_t init)
{
    REG(0x344) = init;
    while (n--) REG(0x340) = *p++;
    return (uint16_t)REG(0x344);
}

static uint8_t sum8(const uint8_t *p, uint32_t n)
{
    uint8_t s = 0;
    while (n--) s += *p++;
    return s;
}

static int rd(void *dst, uint32_t addr, uint32_t len, uint32_t key, uint32_t init)
{
    return ((read_fn)REG(CTX_READ))(dst, addr, len, key, init);
}

/* region header at addr: magic, header size 0x10, header CRC */
static int region_header(uint32_t addr, uint32_t magic)
{
    if (!rd((void *)RHDR, addr, 16, 0, 0)) return 0;
    if (REG(RHDR) != magic || R16(RHDR + 12) != 0x10) return 0;
    return crc_hw((const uint8_t *)RHDR, 14, 0xFFFF) == R16(RHDR + 14);
}

/* last 512-byte block of a region decrypts and matches its CRC from the CRC list */
static int last_block(uint32_t data, uint32_t crclist, uint32_t keybase, int keyed)
{
    uint32_t size = REG(RHDR + 8), last = size - 0x200;
    uint16_t crc;
    if (!rd(&crc, crclist + (last >> 8), 2, 0, 0)) return 0;
    uint32_t key = keyed ? (keybase ^ crc) : 0;
    if (!rd((void *)BLOCK, data + last, 0x200, key, (size >> 9) & 0xFFFF)) return 0;
    return (uint16_t)REG(0x344) == crc;
}

/* 0x880: key check register, from the chip key */
static void set_key_register(uint32_t k)
{
    uint8_t b[8] = { k, k >> 8, k >> 16, k >> 24, k >> 24, k >> 16, k >> 8, k };
    uint32_t hi = crc_hw(b, 6, 0x5555);
    REG(0x880) = (hi << 16) | crc_hw(b + 2, 6, 0xAAAA);
}

/* e-fuse bytes 4..15 (12 bytes) */
static void efuse12(uint8_t *out)
{
    REG(0x5F4) = 0xA02;
    wait(2);
    for (uint32_t a = 0x04000000; a != 0x10000000; a += 0x01000000) {
        REG(0x5F8) = a;
        wait(2);
        REG(0x5F4) = 3;
        wait(10);
        *out++ = (uint8_t)REG(0x5FC);
        REG(0x5F4) = 2;
    }
    wait(2);
    REG(0x5F4) = 0;
}

/* PB7 strap, read with its pull resistor on, registers restored afterwards */
static uint32_t pb7(void)
{
    uint32_t de = REG(0x650), dir = REG(0x64C), pd = REG(0x660);
    REG(0x650) = de | 0x80; REG(0x64C) = dir | 0x80; REG(0x660) = pd | 0x80;
    wait(10);
    uint32_t v = (REG(0x648) >> 7) & 1;
    REG(0x650) = de; REG(0x64C) = dir; REG(0x660) = pd;
    return v;
}

static void trim(void)
{
    uint32_t strap = pb7();
    uint8_t f[12];
    efuse12(f);
    ROM_MEMSET((void *)TRIM, 0, 16);
    REG(TRIM) = f[0] | (f[1] << 8) | (f[2] << 16) | ((uint32_t)f[3] << 24);
    REG(0x884) = (strap << 17) + (f[5] << 8) + f[4];
    if (f[10] == 0x3C && f[11] == 0x92) R8(TRIM + 4) = 1;
}

/* Turbo (PB5) pulled low = held. Pull-up on while reading, registers restored afterwards. */
static int turbo_held(void)
{
    uint32_t de = REG(0x650), dir = REG(0x64C), pu = REG(0x65C);
    REG(0x650) = de | 0x20; REG(0x64C) = dir | 0x20; REG(0x65C) = pu | 0x20;
    wait(0x1000);
    uint32_t v = REG(0x648);
    REG(0x650) = de; REG(0x64C) = dir; REG(0x65C) = pu;
    return !(v & 0x20);
}

int startup(void)
{
    if (turbo_held())
        ((v_fn)0x80CA2)();                  /* ROM USB recovery loader; does not return */
    stage(0x20);
    REG(0x508) = 0;                         /* timer 0: 1 ms period for the ROM's waits */
    REG(0x50) = 0; REG(0x54) = 0x200; REG(0x58) = 0; REG(0x5C) = 0x249F00; REG(0x50) = 1;
    while (!(REG(0x40) & 0x100)) { }        /* clock switch */
    REG(0x64) = (REG(0x64) & ~0xCu) | 8;
    REG(0xB0) = 3;
    ROM_CLOCKS();
    REG(0x540) = 0x10007;
    ROM_PUTC_HOOK((uint32_t)putc_uart);
    stage(0x22);

    uint32_t base = REG(CTX_BASE);
    uint16_t tcrc;
    if (!rd(&tcrc, base + 0x80, 2, 0, 0)) return 0;
    if (!rd((void *)REGIONS, base + 0x40, 0x40, (tcrc | ((uint32_t)tcrc << 16)) ^ XAPP, 0xFFFF)) return 0;
    if ((uint16_t)REG(0x344) != tcrc) return 0;

    ROM_MEMSET((void *)XIP, 0, 0x28);
    REG(BANKINFO) = 0; REG(BANKINFO + 4) = 0;
    if (!rd((void *)DOWN, base + 0xC0, 0x40, 0, 0)) return 0;
    if (REG(DOWN) != MAGIC_DOWN || sum8((const uint8_t *)DOWN, 0x40)) return 0;
    uint32_t bank = R16(DOWN + 0x14);
    uint32_t offset = (bank << 15) - 0x2000;
    REG(BANKINFO + 4) = offset;             /* the other bank, for the next update */
    if (base && bank) { REG(BANKINFO) = offset; REG(BANKINFO + 4) = 0; }
    for (int i = 0; i < 4; i++) REG(REGIONS + 16 * i) += REG(BANKINFO);

    stage(0x23);
    uint32_t code = REG(REGIONS);
    if (!region_header(code, MAGIC_CODE)) return 0;
    uint32_t chip = ROM_CHIPKEY();
    REG(XIP + 0x18) = chip;
    set_key_register(chip);
    REG(XIP + 0x18) = XIP_KEY;
    REG(XIP + 0x14) = code + 0x10;
    REG(XIP + 0x10) = code + REG(RHDR + 4);
    stage(0x24);
    if (!last_block(REG(XIP + 0x10), REG(XIP + 0x14), REG(XIP + 0x18), 1)) return 0;

    if (REG(REGIONS + 0x14) && R8(REGIONS + 0x1E) == 1) {      /* resources region */
        stage(0x25);
        uint32_t res = REG(REGIONS + 0x10);
        if (!region_header(res, MAGIC_RES)) return 0;
        REG(XIP + 0x20) = res + 0x10;
        REG(XIP + 0x1C) = res + REG(RHDR + 4);
        R8(XIP + 0x24) = R8(REGIONS + 0x1F);
        stage(0x26);
        if (!last_block(REG(XIP + 0x1C), REG(XIP + 0x20), 0, R8(REGIONS + 0x1F))) return 0;
    }

    REG(0x68) = 10;
    while (!(REG(0x50) & 0x200)) { }
    if (R8(CTX_SOURCE) > 2) REG(XIP + 0x0C) = REG(CTX_READ);
    REG(XIP + 0x04) = 0x10800;
    ROM_MEMSET((void *)0x10600, 0x23, 0x200);
    stage(0x27);
    REG(0x50) = 0; REG(0x54) = 0x200; REG(0xD4) = 0; REG(0xD8) = 0x200;
    REG(0x7C) = 0x5AA;
    ROM_XIP_OFF();
    ROM_XIP_ON(XIP);
    REG(0x540) = 0; REG(0x578) = 0; REG(0x544) = 0; REG(0x548) = 0;
    REG(0x300) = 0x20; REG(0x304) = 0; REG(0x308) = 0; REG(0x30C) = 0;
    REG(0x508) = 1;
    trim();
    REG(0x5F4) |= 0xC;
    REG(0x3B8) |= 0x10000;
    REG(0x880) = 0; REG(0x884) = 0;
    ((v_fn)0x10000000)();
    for (;;) { }
}
