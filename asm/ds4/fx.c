/* Animated ring presets (NYXI Chaos tool). Built with ds4.c; see build.sh.
 *
 * The preset routine (asm/preset_leds.S) draws a custom preset k into the ring buffer and records
 * k, the brightness it used and the twelve bytes it wrote (V_PRESET, V_PBRIGHT, V_PSHOT). Every
 * 5 ms, before the ring is sent, ds4_led() calls fx_draw(): if the ring still holds exactly what the
 * preset routine wrote (so the firmware is showing that preset, not a pairing blink, mode colour or
 * battery display) and preset k has an effect, the animated colours are sent instead. The hook puts
 * the firmware's own bytes back right after sending, so the firmware never sees the animation.
 *
 * Colours are in LED byte order (as the app writes them); only the rainbow effects make colours
 * from a hue, and those go through CFG.order like the light bar does. All output is scaled by the
 * preset's brightness, so the ring's brightness steps and breathing still apply. */
#include <stdint.h>

#define R8(a)  (*(volatile uint8_t  *)(uintptr_t)(a))
#define R16(a) (*(volatile uint16_t *)(uintptr_t)(a))
#define R32(a) (*(volatile uint32_t *)(uintptr_t)(a))

#define MS         0x114F0u     /* millisecond counter */
#define RING       0x113E0u     /* 4 LEDs x 3 bytes */
#define TABLE      0x10010EA0u  /* per-LED preset colours: 8 presets x 4 LEDs x 3 bytes (colour 1) */
#define V_PRESET   0x56F44u     /* 0x80 | k after the preset routine drew custom preset k, else 0 */
#define V_PBRIGHT  0x56F45u     /* brightness it drew with */
#define V_PSHOT    0x56F48u     /* the 12 bytes it wrote */
#define V_FX       0x56F54u     /* struct fxs (40 bytes, to 0x56F7C) */

enum { FX_STATIC, FX_CYCLE, FX_PUKE, FX_RAINBOW, FX_SPIN_RAINBOW, FX_BREATHE, FX_STROBE, FX_SPIN,
       FX_TWINKLE, FX_FIRE, FX_HEARTBEAT, FX_COMET, FX_CONFETTI, FX_COUNT };

struct fxp {
    uint8_t effect;
    uint8_t flags;              /* bits 0-1: colours per LED - 1; bit 2: smooth (fade) */
    uint16_t period;            /* ms: one step, or one whole cycle (see the app) */
};
struct fxtab {
    struct fxp p[8];
    uint8_t extra[8][4][3][3];  /* colours 2-4 of each LED, LED byte order */
};
__attribute__((section(".cfg.fx"), used)) const volatile struct fxtab FX = {{{0}}};

struct fxs {
    uint32_t rng;               /* 0 until first use; every other field copes with any start value */
    uint32_t step;              /* confetti: last step number */
    uint16_t hue[4];            /* puke, confetti: current hue 0..1535 */
    uint16_t hue2[4];           /* confetti: previous hue */
    int16_t vel[4];             /* puke: hue change per tick */
    uint8_t lvl[4];             /* fire: level; twinkle: sparkle */
    uint8_t tgt[4];             /* fire: target level */
};

extern const volatile struct cfg_order { uint8_t order[3]; } CFG;     /* first bytes of ds4.c's CFG */
void ring_put(const uint8_t *out, int *saved);                       /* ds4.c */

__attribute__((noinline))
static uint32_t rnd(struct fxs *s)
{
    uint32_t x = s->rng;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    return s->rng = x;
}

/* colour c (0-3) of LED l of preset k, LED byte order */
__attribute__((noinline))
static const volatile uint8_t *col(int k, int l, int c)
{
    if (c == 0) return (const volatile uint8_t *)(uintptr_t)(TABLE + 12 * k + 3 * l);
    return FX.extra[k][l][c - 1];
}

/* full-saturation colour for hue 0..1535 (red, yellow, green, cyan, blue, magenta), LED byte order */
__attribute__((noinline))
static void hue_put(uint32_t h, uint8_t *o)
{
    uint8_t rgb[3];
    for (uint32_t j = 0; j < 3; j++) {          /* green and blue are red shifted by 1/3 and 2/3 */
        uint32_t x = (h + 1536 * 16 - 512 * j) % 1536;
        rgb[j] = (uint8_t)(x < 256 || x >= 1280 ? 255 : x < 512 ? 511 - x : x < 1024 ? 0 : x - 1024);
    }
    for (int j = 0; j < 3; j++) o[j] = rgb[CFG.order[j]];
}

/* o = a + (b - a) * f / 256, per byte; a or b may be flash or RAM */
__attribute__((noinline))
static void mix(uint8_t *o, const volatile uint8_t *a, const volatile uint8_t *b, uint32_t f)
{
    for (int j = 0; j < 3; j++) o[j] = (uint8_t)(((int32_t)a[j] * (int32_t)(256 - f) + (int32_t)b[j] * (int32_t)f) >> 8);
}

__attribute__((noinline))
static void dim(uint8_t *o, const volatile uint8_t *a, uint32_t lvl)
{
    for (int j = 0; j < 3; j++) o[j] = (uint8_t)(a[j] * lvl / 255);
}

static const uint8_t WHITE[3] = {255, 255, 255};

/* each LED wanders through the spectrum on its own, at its own speed and direction */
__attribute__((noinline))
static void fx_puke(struct fxs *s, int a, uint32_t P, uint32_t t, int fl, uint8_t *out, int k)
{
    int32_t base = 1536 * 5 / (int32_t)P + 1;       /* hue steps per 5 ms for one lap per period */
    for (int l = 0; l < 4; l++) {
        int32_t v = s->vel[l];
        if ((rnd(s) & 255) < 2 || v == 0 || v > 3 * base || v < -3 * base) {
            v = base / 2 + 1 + (int32_t)(rnd(s) % (uint32_t)(base + 1));
            if (rnd(s) & 1) v = -v;
            s->vel[l] = (int16_t)v;
        }
        s->hue[l] = (uint16_t)(((int32_t)s->hue[l] + v + 1536 * 8) % 1536);
        hue_put(s->hue[l], out + 3 * l);
    }
}

/* twinkle: white sparkles over each LED's colour; fire: each LED flickers like a candle */
__attribute__((noinline))
static void fx_sparkle(struct fxs *s, int fire, uint32_t P, uint32_t t, int fl, uint8_t *out, int k)
{
    for (int l = 0; l < 4; l++) {
        uint8_t *o = out + 3 * l;
        if (!fire) {
            if (s->lvl[l] == 0 && (rnd(s) & 0xFFFF) < 5 * 65536 / P) s->lvl[l] = 255;
            else s->lvl[l] = s->lvl[l] > 12 ? s->lvl[l] - 12 : 0;
            mix(o, col(k, l, 0), WHITE, s->lvl[l]);
        } else {
            if (s->lvl[l] == s->tgt[l]) s->tgt[l] = (uint8_t)(70 + rnd(s) % 186);
            int32_t d = 1 + 2000 / (int32_t)P, diff = (int32_t)s->tgt[l] - s->lvl[l];
            if (diff > d) diff = d;
            if (diff < -d) diff = -d;
            s->lvl[l] = (uint8_t)(s->lvl[l] + diff);
            dim(o, col(k, l, 0), s->lvl[l]);
        }
    }
}

/* confetti: every step each LED jumps (or fades) to a new random colour */
__attribute__((noinline))
static void fx_confetti(struct fxs *s, int a, uint32_t P, uint32_t t, int fl, uint8_t *out, int k)
{
    if (t / P != s->step) {
        s->step = t / P;
        for (int l = 0; l < 4; l++) {
            s->hue2[l] = s->hue[l];
            s->hue[l] = (uint16_t)((s->hue[l] + 256 + rnd(s) % 1024) % 1536);   /* clearly different */
        }
    }
    uint32_t f = (t % P) * 256 / P;
    f = !(fl & 4) ? 256 : f < 128 ? 0 : (f - 128) * 2;  /* jump; or smooth: hold, then fade */
    for (int l = 0; l < 4; l++) {
        uint8_t c0[3], c1[3];
        hue_put(s->hue2[l], c0);
        hue_put(s->hue[l], c1);
        mix(out + 3 * l, c0, c1, f);
    }
}

/* colour cycle: each LED steps through its own colours; spin: the four colours move round */
__attribute__((noinline))
static void fx_steps(struct fxs *z, int spin, uint32_t P, uint32_t t, int fl, uint8_t *out, int k)
{
    uint32_t s = t / P, f = (t % P) * 256 / P, n = (uint32_t)(fl & 3) + 1;
    f = (fl & 4) && f >= 128 ? (f - 128) * 2 : 0;   /* smooth: hold, then fade to the next */
    for (int l = 0; l < 4; l++) {
        if (spin) {
            int a = (int)((l + s) & 3);
            mix(out + 3 * l, col(k, a, 0), col(k, (a + 1) & 3, 0), f);
        } else {
            int a = (int)(s % n);
            mix(out + 3 * l, col(k, l, a), col(k, l, (int)((a + 1) % n)), f);
        }
    }
}

/* the whole ring through the spectrum, or a rainbow turning round the ring */
__attribute__((noinline))
static void fx_rainbow(struct fxs *z, int spin, uint32_t P, uint32_t t, int fl, uint8_t *out, int k)
{
    uint32_t h = (t % P) * 1536 / P;
    for (int l = 0; l < 4; l++) hue_put(h + (spin ? 384 * (uint32_t)l : 0), out + 3 * l);
}

/* the LEDs' own colours at a level that changes over the period */
__attribute__((noinline))
static void fx_level(struct fxs *z, int e, uint32_t P, uint32_t t, int fl, uint8_t *out, int k)
{
    uint32_t ph = t % P, f = ph * 256 / P;          /* 0..255 through the period */
    for (int l = 0; l < 4; l++) {
        uint32_t lvl;
        if (e == FX_BREATHE) {
            uint32_t tri = f < 128 ? f * 2 : (255 - f) * 2;
            lvl = tri * tri / 254;
        } else if (e == FX_STROBE) {
            lvl = ph < P / 5 ? 255 : 0;
        } else if (e == FX_HEARTBEAT) {             /* two beats in the first half, then rest */
            uint32_t d = f & 63, peak = f < 128 && d < 48 ? (d < 24 ? d : 48 - d) * 8 : 0;  /* <= 192 */
            lvl = 40 + (f < 64 ? peak : peak * 3 / 4);
        } else {                                    /* comet: a bright head with a fading tail */
            uint32_t behind = (f * 4 - 256 * (uint32_t)l) & 1023;
            lvl = behind < 768 ? 255 - behind / 3 : behind - 768;
        }
        dim(out + 3 * l, col(k, l, 0), lvl);
    }
}

typedef void (*fx_fn)(struct fxs *, int, uint32_t, uint32_t, int, uint8_t *, int);
static const struct { fx_fn fn; int arg; } RUN[FX_COUNT] = {
    [FX_STATIC] = {fx_level, FX_STATIC},            /* not reached: static presets return early */
    [FX_CYCLE] = {fx_steps, 0},          [FX_SPIN] = {fx_steps, 1},
    [FX_PUKE] = {fx_puke, 0},            [FX_CONFETTI] = {fx_confetti, 0},
    [FX_RAINBOW] = {fx_rainbow, 0},      [FX_SPIN_RAINBOW] = {fx_rainbow, 1},
    [FX_TWINKLE] = {fx_sparkle, 0},      [FX_FIRE] = {fx_sparkle, 1},
    [FX_BREATHE] = {fx_level, FX_BREATHE}, [FX_STROBE] = {fx_level, FX_STROBE},
    [FX_HEARTBEAT] = {fx_level, FX_HEARTBEAT}, [FX_COMET] = {fx_level, FX_COMET},
};

/* Called by ds4_led() every 5 ms. */
__attribute__((noinline))
void fx_draw(int *saved)
{
    uint32_t pk = R8(V_PRESET);
    if (!(pk & 0x80)) return;
    int k = (int)(pk & 7);
    uint32_t e = FX.p[k].effect;
    if (e == FX_STATIC || e >= FX_COUNT) return;
    for (int i = 0; i < 12; i++)                    /* still showing that preset? */
        if (R8(RING + i) != R8(V_PSHOT + i)) return;
    struct fxs *s = (struct fxs *)V_FX;
    uint32_t t = R32(MS);
    if (!s->rng) s->rng = t | 1;                    /* first use since power-on */
    uint32_t P = FX.p[k].period;
    if (P < 20) P = 20;
    uint8_t out[12];
    RUN[e].fn(s, RUN[e].arg, P, t, FX.p[k].flags, out, k);
    uint32_t br = R8(V_PBRIGHT);
    for (int i = 0; i < 12; i++) out[i] = (uint8_t)(out[i] * br / 255);
    ring_put(out, saved);
}
