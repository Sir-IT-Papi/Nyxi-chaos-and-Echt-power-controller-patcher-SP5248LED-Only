/* DualShock 4 (PC) mode for the NYXI Chaos / ECHTPower firmware, plus the shared ring hook (light
 * bar, ring effects from fx.c, low-battery pulse), gyro zeroing and the Switch SPI-read fix (stubs.S).
 *
 * Replaces Generic mode: the controller presents itself over Bluetooth as a "Wireless
 * Controller" (054C:05C4) and talks the DualShock 4 Bluetooth protocol that PCs, Steam and
 * Android understand: input report 0x11 with motion and CRC-32, calibration feature reports,
 * and output report 0x11 for rumble and the light bar (shown on the ring LEDs).
 * It does not and cannot work on a PlayStation console (those require Sony's authentication).
 *
 * Built with clang -Oz for rv32imc; pack.py puts every function and constant into its own section
 * and places them in checked zero gaps of the stock firmware. Firmware RAM is reached by fixed
 * addresses. RAM used: 0x56F00-0x56F7B (above everything the firmware uses, 0x56E42).
 */
#include <stdint.h>

#define R8(a)  (*(volatile uint8_t  *)(uintptr_t)(a))
#define R16(a) (*(volatile uint16_t *)(uintptr_t)(a))
#define S16(a) (*(volatile int16_t  *)(uintptr_t)(a))
#define R32(a) (*(volatile uint32_t *)(uintptr_t)(a))

/* firmware variables (see docs/FIRMWARE_MAP.md) */
#define SENDBUF   0x11084u      /* A1 + report, sent by the Bluetooth task */
#define SENDLEN   0x10FE2u      /* u16 length of SENDBUF to send */
#define SENDNOW   0x11008u      /* 1 = send this tick */
#define BTN0      0x112ECu      /* A B . X Y . L R  (A = bottom, B = right, X = left, Y = top) */
#define BTN1      0x112EDu      /* ZL ZR Minus Plus . L3 R3 */
#define BTN2      0x112EEu      /* D-pad (4 bits), Home, Capture */
#define HAT       0x11034u      /* 0..7 = N..NW, 0x0F = centred */
#define STICKS    0x1106Cu      /* LX LY RX RY, u16, centre 0x8000 */
#define IMU       0x11440u      /* newest sample: accel x y z, gyro x y z (s16, Switch axes) */
#define MS        0x114F0u      /* millisecond counter */
#define MV        0x120A2u      /* battery voltage, mV (averaged) */
#define CHARGE    0x1135Cu      /* 2 = charging, 4 = charged */
#define SYS6C     0x6Cu         /* bit 20: USB power present */
#define MODE      0x112B4u      /* 1 = generic (here: DualShock 4) */
#define LINK      0x1135Du      /* 3 = connected */
#define RXBUF     0x11244u      /* last output report from the host (after the A2 byte) */
#define RUMBLE_S  0x11354u      /* strong motor 0..255 */
#define RUMBLE_W  0x11355u      /* weak motor */
#define KICK_S    0x10FFCu      /* start-up kick counters used by the rumble driver */
#define KICK_W    0x10FFDu
#define RING      0x113E0u      /* 4 LEDs x 3 bytes, in LED order */
#define RING_BRIGHT 0x11392u    /* ring brightness 0..255 */

/* our variables (unused RAM) */
#define V_RGB     0x56F00u      /* light bar R G B */
#define V_ACTIVE  0x56F03u      /* host has set the light bar */
#define V_COUNT   0x56F04u      /* report counter */
#define V_FULL    0x56F05u      /* 1 = full report 0x11 (a driver asked for it), 0 = basic report 0x01 */
#define V_LOW     0x56F06u      /* low-battery warning latched */
#define V_DIV     0x56F07u      /* report-rate divider count */
#define V_SAVE    0x56F38u      /* ring colours saved while we override them (12 bytes) */
#define V_ZERO    0x56F08u      /* gyro zeroing state (struct zero, 48 bytes) */
#define ZMAGIC    0x5A44534Bu   /* marks the state as initialised since power-on */

/* settings filled in by nyxi-tool (see DS4_CFG in features.py) */
struct cfg {
    uint8_t order[3];           /* which of R,G,B goes to LED byte 0,1,2 */
    uint8_t imu[6];             /* DS4 axis i <- Switch axis (bits 0-2), bit 7 = negate */
    uint8_t still_gyro;         /* gyro zeroing: max gyro spread (counts) that counts as still, 0 = off */
    uint8_t still_accel;        /* max accelerometer spread, in units of 4 counts */
    uint8_t max_bias;           /* largest offset accepted, in units of 2 counts */
    uint8_t flags;              /* bit 0: PS4 mode on; bit 1: keep ring colours (ignore light bar) */
    uint8_t lb_scale;           /* light bar brightness 1-255, 0 = follow ring brightness */
    uint8_t low_batt;           /* low-battery warning below 3000 + 4 * this mV, 0 = off */
    uint8_t rate_div;           /* send a report every N ticks of 5 ms (0/1 = 200 Hz, 2 = 100 Hz) */
};
__attribute__((section(".cfg"), used)) const volatile struct cfg CFG = {   /* volatile: the app rewrites these bytes; never fold them */
    {0, 1, 2},
    {0x84, 0x05, 0x83, 0x81, 0x02, 0x80},  /* gyro x,y,z ; accel x,y,z (see docs) */
    20, 60, 100,                           /* 20 counts (~1.4 deg/s), 240 counts (~30 mg), 200 */
    1, 0, 125, 1,                          /* PS4 on, follow ring brightness, warn below 3.50 V, 200 Hz */
};

/* Automatic gyro zeroing. The gyro reads slightly off zero at rest, and the offset drifts with
 * temperature; a Switch host removes it with the controller's factory data, PC drivers do not.
 * Every 128 samples (0.64 s) we look at the spread of each axis. If the controller was still
 * (gyro and accelerometer both steady), the average gyro reading is the offset:
 *  - lying still on a table (spread under half the limit): take it directly;
 *  - held still in the hand: move toward it by at most 2 counts, so a slow steady turn is
 *    never mistaken for an offset. */
struct zero {
    uint32_t magic;
    int16_t bias[3];
    int16_t mn[6], mx[6];
    int32_t sum[3];
    uint8_t n;
};

/* calibration reply data (feature 0x02 / 0x05, bytes 1..36): no bias, gyro 2000 dps over
 * +-16384, speed 1000 -> raw counts pass through; accelerometer 8192 counts per g. */
static const int16_t CAL[18] = {
    0, 0, 0,                         /* gyro pitch/yaw/roll bias */
    16384, 16384, 16384,             /* plus (BT order: pitch, yaw, roll) */
    -16384, -16384, -16384,          /* minus */
    1000, 1000,                      /* gyro speed plus / minus */
    8192, -8192, 8192, -8192, 8192, -8192,  /* accel x+ x- y+ y- z+ z- */
};

__attribute__((noinline))
static uint32_t crc32(volatile uint8_t *p, uint32_t n)
{
    uint32_t c = 0xFFFFFFFFu;
    while (n--) {
        c ^= *p++;
        for (int k = 0; k < 8; k++)
            c = (c >> 1) ^ (0xEDB88320u & -(c & 1));
    }
    return ~c;
}

__attribute__((noinline))
static void put32(volatile uint8_t *p, uint32_t v)
{
    p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24;
}

__attribute__((noinline))
static int16_t imu_axis(int i)
{
    uint8_t m = CFG.imu[i];
    int32_t v = S16(IMU + 2 * (m & 7));
    if (m & 0x80) v = -v;
    if (i >= 3) {                     /* accelerometer: 4096 -> 8192 counts per g */
        v *= 2;
        if (v > 32767) v = 32767;
        if (v < -32768) v = -32768;
    }
    return (int16_t)v;
}

__attribute__((noinline))
static void imu_fill(volatile uint8_t *c)
{
    struct zero *z = (struct zero *)V_ZERO;
    int16_t v[6];
    for (int i = 0; i < 6; i++) v[i] = imu_axis(i);
    for (int i = 0; i < 6; i++) {
        if (z->n == 0 || v[i] < z->mn[i]) z->mn[i] = v[i];
        if (z->n == 0 || v[i] > z->mx[i]) z->mx[i] = v[i];
    }
    for (int i = 0; i < 3; i++) z->sum[i] = (z->n ? z->sum[i] : 0) + v[i];
    if (++z->n == 128) {
        z->n = 0;
        int gs = 0, as = 0;
        for (int i = 0; i < 3; i++) {
            int d = z->mx[i] - z->mn[i];
            int e = z->mx[i + 3] - z->mn[i + 3];
            if (d > gs) gs = d;
            if (e > as) as = e;
        }
        if (CFG.still_gyro && gs <= CFG.still_gyro && as <= 4 * CFG.still_accel) {
            for (int i = 0; i < 3; i++) {
                int32_t avg = z->sum[i] / 128;
                if (avg > 2 * CFG.max_bias || avg < -2 * CFG.max_bias) continue;
                int32_t d = avg - z->bias[i];
                if (2 * gs > CFG.still_gyro) {           /* in the hand: small steps only */
                    if (d > 2) d = 2;
                    if (d < -2) d = -2;
                }
                z->bias[i] += d;
            }
        }
    }
    for (int i = 0; i < 6; i++) {
        int32_t o = v[i];
        if (i < 3) {
            o -= z->bias[i];
            if (o > 32767) o = 32767;
            if (o < -32768) o = -32768;
        }
        c[12 + 2 * i] = o; c[13 + 2 * i] = o >> 8;
    }
}

/* Full report 0x11 once a driver has asked for it (as a real DS4 does), otherwise the basic
 * report 0x01 that Windows and browsers read: sticks, buttons and triggers (bytes 0-8). */
__attribute__((noinline))
static void finish(volatile uint8_t *b)
{
    if (R8(V_FULL)) {
        b[36] = 1;                                           /* one touch report ... */
        b[38] = 0x80; b[42] = 0x80;                          /* ... with no finger down */
        put32(b + 75, crc32(b, 75));
        R16(SENDLEN) = 79;
    } else {
        b[1] = 0x01;
        for (int i = 0; i < 9; i++) b[2 + i] = b[4 + i];
        R16(SENDLEN) = 11;
    }
    R8(SENDNOW) = 1;
}

/* Called every 5 ms tick in place of the generic-mode report builder. */
void ds4_report(void)
{
    if (CFG.rate_div > 1) {                                 /* slower links: skip ticks */
        if (++R8(V_DIV) < CFG.rate_div) return;             /* nothing flagged: nothing sent */
        R8(V_DIV) = 0;
    }
    volatile uint8_t *b = (volatile uint8_t *)SENDBUF;     /* b[0] = 0xA1 */
    if (R32(V_ZERO) != ZMAGIC) {                            /* first report since power-on */
        for (int i = 0; i < 0x38; i++)                      /* V_FULL / V_LOW belong to ds4_led */
            if (V_RGB + i != V_FULL && V_RGB + i != V_LOW) R8(V_RGB + i) = 0;
        R32(V_ZERO) = ZMAGIC;
    }
    for (int i = 1; i < 79; i++) b[i] = 0;
    b[1] = 0x11; b[2] = 0xC0; b[3] = 0x00;
    volatile uint8_t *c = b + 4;                            /* common part, 32 bytes */
    for (int i = 0; i < 4; i++) c[i] = R16(STICKS + 2 * i) >> 8;

    uint8_t b0 = R8(BTN0), b1 = R8(BTN1), b2 = R8(BTN2);
    uint8_t hat = R8(HAT);
    if (hat > 7) hat = 8;
    c[4] = hat | ((b0 >> 3 & 1) << 4)         /* square   = left   (X) */
               | ((b0 & 1) << 5)              /* cross    = bottom (A) */
               | ((b0 >> 1 & 1) << 6)         /* circle   = right  (B) */
               | ((b0 >> 4 & 1) << 7);        /* triangle = top    (Y) */
    c[5] = (b0 >> 6 & 1) | ((b0 >> 7 & 1) << 1)              /* L1 R1 */
         | ((b1 & 1) << 2) | ((b1 >> 1 & 1) << 3)            /* L2 R2 */
         | ((b1 >> 2 & 1) << 4) | ((b1 >> 3 & 1) << 5)       /* Share = Minus, Options = Plus */
         | ((b1 >> 5 & 1) << 6) | ((b1 >> 6 & 1) << 7);     /* L3 R3 */
    uint8_t n = R8(V_COUNT) + 1;
    R8(V_COUNT) = n;
    c[6] = (b2 >> 4 & 1) | ((b2 >> 5 & 1) << 1) | (n << 2);  /* PS = Home, touchpad = Capture */
    c[7] = (b1 & 1) ? 0xFF : 0;
    c[8] = (b1 & 2) ? 0xFF : 0;
    uint16_t ts = R32(MS) * 188u;                            /* 5.33 us units */
    c[9] = ts; c[10] = ts >> 8;
    imu_fill(c);
    int32_t lvl = ((int32_t)R16(MV) - 3400) / 75;            /* 3.40 V .. 4.15 V -> 0..10 */
    if (lvl < 0) lvl = 0;
    if (lvl > 10) lvl = 10;
    if (R32(SYS6C) & (1u << 20)) {                           /* on USB power */
        if (R8(CHARGE) == 4) lvl = 11;
        lvl |= 0x10;
    }
    c[29] = lvl;
    finish(b);
}

/* HID GET_REPORT on the control channel. slot+0x0F = reply buffer, slot+0x0D = length.
 * Returns 1 if it answered. */
int ds4_get_report(volatile uint8_t *slot, volatile uint8_t *req)
{
    uint8_t id = req[1];
    volatile uint8_t *o = slot + 0x0F;
    uint32_t len;
    if (id == 0x02 || id == 0x05) {
        R8(V_FULL) = 1;                                      /* a DS4 driver: full reports */
        for (int i = 0; i < 46; i++) o[i] = 0;
        o[0] = 0xA3; o[1] = id;
        for (int i = 0; i < 18; i++) {
            o[2 + 2 * i] = (uint16_t)CAL[i]; o[3 + 2 * i] = (uint16_t)CAL[i] >> 8;
        }
        len = 38;
        if (id == 0x05) {                                    /* Bluetooth version: + CRC-32 */
            put32(o + 38, crc32(o, 38));
            len = 42;
        }
    } else if (id == 0xA3) {                                 /* firmware info */
        for (int i = 0; i < 50; i++) o[i] = 0;
        o[0] = 0xA3; o[1] = 0xA3;
        o[36] = 0x00; o[37] = 0x01;                          /* hardware 0x0100 */
        o[42] = 0x01; o[43] = 0x00;                          /* firmware 0x0001 */
        len = 50;
    } else {
        return 0;
    }
    slot[0x0D] = len;
    return 1;
}

/* Output report from the host (already copied to RXBUF): rumble and light bar. */
void ds4_output(void)
{
    if (R8(RXBUF) != 0x11) return;
    R8(V_FULL) = 1;
    uint8_t flags = R8(RXBUF + 3);
    if (flags & 1) {
        uint8_t strong = R8(RXBUF + 7), weak = R8(RXBUF + 6);
        if (strong && !R8(RUMBLE_S)) R8(KICK_S) = 0x0F;
        if (weak && !R8(RUMBLE_W)) R8(KICK_W) = 0x0F;
        R8(RUMBLE_S) = strong;
        R8(RUMBLE_W) = weak;
    }
    if (flags & 2) {
        R8(V_RGB) = R8(RXBUF + 8); R8(V_RGB + 1) = R8(RXBUF + 9); R8(V_RGB + 2) = R8(RXBUF + 10);
        R8(V_ACTIVE) = 1;
    }
}

/* Override the ring for this send: save the firmware's bytes first (put back after sending). */
__attribute__((noinline))
void ring_put(const uint8_t *out, int *saved)
{
    if (!*saved) {
        for (int i = 0; i < 12; i++) R8(V_SAVE + i) = R8(RING + i);
        *saved = 1;
    }
    for (int i = 0; i < 12; i++) R8(RING + i) = out[i];
}

__attribute__((noinline))
static void ring_set(uint32_t r, uint32_t g, uint32_t b, int *saved)
{
    uint32_t rgb[3] = {r, g, b};
    uint8_t out[12];
    for (int led = 0; led < 4; led++)
        for (int j = 0; j < 3; j++)
            out[3 * led + j] = (uint8_t)rgb[CFG.order[j]];
    ring_put(out, saved);
}

void fx_draw(int *saved);                                           /* fx.c */

/* Low-battery warning: red pulse, 1.5 s every 10 s, while below the threshold and not on USB
 * power; clears 0.1 V above it so it does not flicker. */
__attribute__((noinline))
static void low_pulse(int *saved)
{
    uint32_t mv = R16(MV), thr = 3000 + 4u * CFG.low_batt;
    if ((R32(SYS6C) & (1u << 20)) || mv > thr + 100) R8(V_LOW) = 0;
    else if (mv && mv < thr) R8(V_LOW) = 1;
    if (R8(V_LOW) != 1) return;
    uint32_t ph = R32(MS) % 10000u;
    if (ph >= 1500) return;
    uint32_t t = ph < 750 ? ph : 1500 - ph;
    uint32_t br = R8(RING_BRIGHT);
    if (br < 96) br = 96;
    ring_set(t * br / 750, 0, 0, saved);
}

/* Before the ring LEDs are sent out (every 5 ms, all modes): the PS4 light bar while a game
 * sets it, and the low-battery pulse. Returns 1 if it changed the ring; the hook then puts the
 * firmware's own colours back right after they are sent, so its ring state is never touched. */
int ds4_led(void)
{
    int saved = 0;
    fx_draw(&saved);                     /* animated preset (fx.c); the light bar and the
                                            low-battery pulse below take priority over it */
    if (R8(MODE) == 1 && R8(LINK) == 3) {
        if ((CFG.flags & 3) == 1 && R8(V_ACTIVE)) {
            uint32_t br = CFG.lb_scale ? CFG.lb_scale : R8(RING_BRIGHT);
            if (!br) br = 255;
            ring_set(R8(V_RGB) * br / 255, R8(V_RGB + 1) * br / 255, R8(V_RGB + 2) * br / 255, &saved);
        }
    } else {
        R8(V_ACTIVE) = 0;
        R8(V_FULL) = 0;                  /* next connection starts with basic reports again */
    }
    if (CFG.low_batt) low_pulse(&saved);
    return saved;
}

void ds4_led_restore(void)
{
    for (int i = 0; i < 12; i++) R8(RING + i) = R8(V_SAVE + i);
}
