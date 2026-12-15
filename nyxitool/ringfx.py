"""Python copy of the ring effects in asm/ds4/fx.c, integer for integer.

Used for the live preview in the app and by the tests, which run the real firmware code in an
emulator and check that every byte matches this model. Keep the two in step."""
from . import features as F

M32 = 0xFFFFFFFF
WHITE = (255, 255, 255)


class FxState:
    """struct fxs: what the firmware keeps between 5 ms ticks (starts as zeros, like the tests)."""

    def __init__(self):
        self.rng = 0
        self.step = 0
        self.hue = [0] * 4
        self.hue2 = [0] * 4
        self.vel = [0] * 4
        self.lvl = [0] * 4
        self.tgt = [0] * 4

    def rnd(self):
        x = self.rng
        x ^= (x << 13) & M32
        x ^= x >> 17
        x ^= (x << 5) & M32
        self.rng = x
        return x


def _s16(v):
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


def hue_put(h, order):
    rgb = []
    for j in range(3):
        x = ((h + 1536 * 16 - 512 * j) & M32) % 1536
        rgb.append(255 if x < 256 or x >= 1280 else 511 - x if x < 512 else 0 if x < 1024 else x - 1024)
    return [rgb[order[j]] for j in range(3)]


def mix(a, b, f):
    return [(a[j] * (256 - f) + b[j] * f) >> 8 for j in range(3)]


def dim(a, lvl):
    return [(a[j] * lvl // 255) & 0xFF for j in range(3)]


class Preset:
    """One preset in firmware form: colours in LED byte order (see features.fx_table)."""

    def __init__(self, base, extra, effect, flags, period):
        self.base, self.extra = base, extra          # base[l] = 3 bytes; extra[l][i] = 3 bytes
        self.effect, self.flags, self.period = effect, flags, period

    def col(self, l, c):
        return list(self.base[l]) if c == 0 else list(self.extra[l][c - 1])

    @classmethod
    def from_config(cls, pl, k, order_name="rgb"):
        cb = lambda c: list(F.color_bytes(c, order_name))
        fx = pl["effect"][k] if pl["enabled"][k] else "static"
        return cls([cb(c) for c in pl["leds"][k]], [[cb(c) for c in led] for led in pl["extra"][k]],
                   F.FX_EFFECTS.index(fx), (pl["count"][k] - 1) | (4 if pl["smooth"][k] else 0),
                   F.FX_PERIODS[fx][F.FX_SPEEDS.index(pl["speed"][k])])


def frame(st, p, t, order, brightness=255):
    """The 12 bytes the firmware sends at millisecond t (one 5 ms tick), or None for static."""
    e = p.effect
    if e == 0 or e >= len(F.FX_EFFECTS):
        return None
    t &= M32
    if st.rng == 0:
        st.rng = t | 1
    P = max(p.period, 20)
    fl = p.flags
    name = F.FX_EFFECTS[e]
    out = []
    if name == "puke":
        base = 1536 * 5 // P + 1
        for l in range(4):
            v = st.vel[l]
            if (st.rnd() & 255) < 2 or v == 0 or v > 3 * base or v < -3 * base:
                v = base // 2 + 1 + st.rnd() % (base + 1)
                if st.rnd() & 1:
                    v = -v
                st.vel[l] = _s16(v)
            st.hue[l] = (st.hue[l] + v + 1536 * 8) % 1536
            out += hue_put(st.hue[l], order)
    elif name in ("twinkle", "fire"):
        for l in range(4):
            if name == "twinkle":
                if st.lvl[l] == 0 and (st.rnd() & 0xFFFF) < 5 * 65536 // P:
                    st.lvl[l] = 255
                else:
                    st.lvl[l] = st.lvl[l] - 12 if st.lvl[l] > 12 else 0
                out += mix(p.col(l, 0), WHITE, st.lvl[l])
            else:
                if st.lvl[l] == st.tgt[l]:
                    st.tgt[l] = 70 + st.rnd() % 186
                d = 1 + 2000 // P
                diff = max(-d, min(d, st.tgt[l] - st.lvl[l]))
                st.lvl[l] = (st.lvl[l] + diff) & 0xFF
                out += dim(p.col(l, 0), st.lvl[l])
    elif name == "confetti":
        if t // P != st.step:
            st.step = t // P
            for l in range(4):
                st.hue2[l] = st.hue[l]
                st.hue[l] = (st.hue[l] + 256 + st.rnd() % 1024) % 1536
        f = (t % P) * 256 // P
        f = 256 if not fl & 4 else 0 if f < 128 else (f - 128) * 2
        for l in range(4):
            out += mix(hue_put(st.hue2[l], order), hue_put(st.hue[l], order), f)
    elif name in ("cycle", "spin"):
        s, f, n = t // P, (t % P) * 256 // P, (fl & 3) + 1
        f = (f - 128) * 2 if fl & 4 and f >= 128 else 0
        for l in range(4):
            if name == "spin":
                a = (l + s) & 3
                out += mix(p.col(a, 0), p.col((a + 1) & 3, 0), f)
            else:
                a = s % n
                out += mix(p.col(l, a), p.col(l, (a + 1) % n), f)
    elif name in ("rainbow", "rainbow_spin"):
        h = (t % P) * 1536 // P
        for l in range(4):
            out += hue_put(h + (384 * l if name == "rainbow_spin" else 0), order)
    else:                                       # breathe, strobe, heartbeat, comet
        ph = t % P
        f = ph * 256 // P
        for l in range(4):
            if name == "breathe":
                tri = f * 2 if f < 128 else (255 - f) * 2
                lvl = tri * tri // 254
            elif name == "strobe":
                lvl = 255 if ph < P // 5 else 0
            elif name == "heartbeat":
                d = f & 63
                peak = ((d if d < 24 else 48 - d) * 8) if f < 128 and d < 48 else 0
                lvl = 40 + (peak if f < 64 else peak * 3 // 4)
            else:
                behind = (f * 4 - 256 * l) & 1023
                lvl = 255 - behind // 3 if behind < 768 else behind - 768
            out += dim(p.col(l, 0), lvl)
    return [v * brightness // 255 for v in out]
