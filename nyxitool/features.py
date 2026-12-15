"""Firmware options for the ECHTPower 1.05 build (also runs the NYXI Chaos).

Every change is a byte edit at a known address. Each edit checks the original bytes
first, so a different or already-modified firmware is refused instead of being damaged.
Addresses are app addresses (0x10000000 + offset in the decrypted code).
"""
import hashlib
import copy
import json

from .fw import FirmwareError

BASE = 0x10000000

# ---------------------------------------------------------------- code added by this tool
# Battery level on the 4 player lights while connected (not in Switch mode, not while pairing).
METER_HOOK = (0x10004454, "230fe400", "6f30c06c")
METER_CODE = (0x10007B20, "00" * 120, (
    "93029000630657009302600063125706b716010083c6d63593023000639a5604b716010083c6462b9302600063"
    "825604b716010083c6962393022000638a5602b716010083c6263b1307f0009302600463f05602130770009302"
    "c00363fa5600130730009302200363f4560013071000230fe4006fc05f8c"))

METER_LEVEL_SLOTS = ("93026004", "9302c003", "93022003")   # addi t0,zero,70 / 60 / 50 in METER_CODE
METER_LEVELS_STOCK = (70, 60, 50)


def addi_t0(value):
    return ((value << 20) | (5 << 7) | 0x13).to_bytes(4, "little").hex()


def meter_code(levels):
    """Meter routine with the 4 / 3 / 2 light thresholds set (battery reading units, see BATTERY_SCALE)."""
    a, b, c = (int(x) for x in levels)
    if not (0 < c < b < a <= 255):
        raise FirmwareError("battery light thresholds must go down: 4 lights > 3 lights > 2 lights, 1 to 255")
    h = METER_CODE[2]
    for slot, v in zip(METER_LEVEL_SLOTS, (a, b, c)):
        assert h.count(slot) == 1
        h = h.replace(slot, addi_t0(v))
    return h


# Battery read-out over Bluetooth: new KeyLinker command 0x93; source: asm/battery.S
BATTERY_HOOK = (0x1004AC1A, "13071009", "6fc0fbf7")
BATTERY_CODE = (0x10007B98, "13073009639ce7042382e400b716010003c7263ba382e40003c7b62d2383e40003c7762ea383e40013070000b726010083a6c6076386060003a70603135727002384e4000327c0061357370113773700a384e4009307b0006f304407130710096f306402")
# Stock battery code compares the reading (ADC >> 2) against 40 (low warning) and 68 (full,
# 60 with both rumble motors running). Readings are not calibrated to volts or percent yet.
BATTERY_SCALE = {"low_warning": 40, "full": 68}

# Ring shows the profile colour (per LED) while pairing / reconnecting; source: asm/pair2.S
RING_HOOK = (0x100136F8, "c56783c79704", "6fb09f940100")
RING_CODE_ADDR = 0x1000F040
RING_CODE = (
    "c56703c7970471eb37f30010130303148343630203c7d7358d466317d70013f7130045cf81453da003c7d70291"
    "466317d70013f7230055c3814529a88345530203c7972389466305d70095466314d700834543021a8503c7472b"
    "89466315d7001305c30031a099466314d70013058301e16683d626d19dcd03a6074f13f7050819e73356b60005"
    "8a15e6814625a0fd893356b6001376f61f130700106364e6001346f61f13573600198e13060602b386c602a182"
    "c5679387073e31469302f00f034705003307d702335757022380e700050585077d166df6828083c797046f4000"
    "5e")
RING_CFG_ADDR = 0x1000F140          # 3 x 12 colour bytes, pairing blink, reconnect blink, flags

# Generic-mode Bluetooth name taken from a string in this tool's free area instead of settings
NAME_CODE = (0x100118DA, "511122c2376405001306", "37f50010130505018280")
GENERIC_NAME_ADDR, GENERIC_NAME_MAX = 0x1000F010, 47
XBOX_NAME_ADDR, XBOX_NAME_MAX = 0x1004B6C8, 24
XBOX_NAME_STOCK = "Xbox Wireless Controller"

# Charger: limit config byte 0 to NYXI 1.00's value (0x4x instead of 0xFx)
CHARGER = (0x100102C6, "e19b93e71700", "93f787048507")

# Rapid-fire off. 1) In the turbo-assignment routine "andi t0,t0,0x10" (Turbo held?) becomes
# "li t0,0", so Turbo + a button never sets rapid-fire. 2) At power-on the two calls that restore
# saved rapid-fire buttons (settings 0x469 / 0x46C) become nops, so assignments saved before
# this firmware are dropped too. Turbo + L3/R3 (ring lights) and Turbo at power-on (recovery)
# read the button elsewhere and keep working.
# Battery level in Xbox mode (asm/xbox_battery.S), 1.4-1.7, retired in 1.8.0 (hosts did not show
# it). Kept so a build that has it can still be recognised and turned back into stock; its area is
# reused by the code in asm/ds4.
XBOX_BATTERY_ADDR = 0x1000CE60                   # free padding 0x1000CE53-0x1000CFFF in stock
XBOX_BATTERY_CODE = "13071001b7170100b712010003c362036310030603c3120393038008137e030863120e02137e0304631a0e00137e0302630c0e0093e313006f00000193e323006f00800093e3330003c3c235130e20006314c30193e3030113034000a3826208238372081307300013031000238462006f90d024"
XBOX_BATTERY_HOOK = (0x10016918, "4547c567", "6f608fd4")

# Motion sensor at 208 Hz instead of 52 Hz (ST LSM6 chips: CTRL1_XL and CTRL2_G = 0x5C,
# same 8 g / 2000 dps range). The firmware reads it every 5 ms, so at 52 Hz most readings repeat.
MOTION_FAST = [(0x10016E2C, "9305c003", "9305c005"), (0x10016E36, "9305c003", "9305c005")]

# Fixed idle power-off time (asm/idle_off.S): replaces the start-up read of settings key 0x444.
IDLE_ADDR = 0x1000CF00
IDLE_CODE = "b7120100170300000323030123aa620467800000"                # followed by the 4-byte limit in 5 ms ticks
IDLE_HOOK = (0x10013C7C, "ef60a007", "ef904fa8")
IDLE_CHOICES = {"stock": None, "10": 120000, "15": 180000, "30": 360000, "60": 720000,
                "never": 0xFFFFFFFF}                       # minutes -> ticks; stock = 5 min
NEW_AREA = (0x1000CE60, 0x1000CF20)

TURBO_OFF = [(0x10015BE8, "93f20201", "93020000"),
             (0x10013A1A, "ef609366", "13000000"),
             (0x10013A38, "ef60b364", "13000000")]

PALETTE_ADDR = 0x1004BD8C           # 8 preset colours, 3 bytes each, in sending order
PALETTE_STOCK = ["ff0000", "ff3c00", "ffc800", "00ff00", "00ff64", "0000ff", "ff0064", "ff2020"]
VREC_ADDR = 0x10003B18              # KeyLinker record: VID(2) PID(2) major minor
PID_CHAOS, PID_ECH = 0x2011, 0x200E

# Power-on mode window: table-driven routine replaces the stock Y/X check (source: asm/mode_buttons.S)
MODE_VALUES = {"xbox": 2, "switch": 6, "generic": 1}
MODE_HOOK = (0x10016410, "93758701", "6f801fd6")       # stock: andi a1,a4,0x18 (X or Y held?)
MODE_CODE_ADDR = 0x1000F170
MODE_CODE = ("37f300101303431bb71301009383832b834213006384020283450300b385750083c50500b3f5550013033300"
             "e38205fe0347f3ffb71701006f702034930500006f700034")
MODE_TABLE_ADDR, MODE_TABLE_MAX = 0x1000F1B4, 76
MODE_NONE_SITE = (0x100164F8, "1947")                  # stock: c.li a4,6 (no button -> Switch)
# Buttons the power-on check can use, in priority order: (key, label, byte, bit, tested on a Chaos)
# Byte 0/1/2 of the remapped button data at RAM 0x112B8 (same layout as the XInput report source).
BUTTONS = [
    ("y", "Y", 0, 0x10, True), ("x", "X", 0, 0x08, True),     # checked on a NYXI Chaos
    ("a", "A", 0, 0x01, True), ("b", "B", 0, 0x02, True),     # checked on a NYXI Chaos
    ("l", "L", 0, 0x40, False), ("r", "R", 0, 0x80, False),
    ("up", "D-pad up", 2, 0x02, False), ("down", "D-pad down", 2, 0x01, False),
    ("left", "D-pad left", 2, 0x08, False), ("right", "D-pad right", 2, 0x04, False),
    ("minus", "Minus (-)", 1, 0x04, False),
]
STOCK_POWER_ON = {"none": "switch", "buttons": {"x": "xbox", "y": "generic"}}
FREE_AREA = (0x1000F006, 0x1000F200)

PROFILES = ("generic", "xbox", "switch")

DEFAULTS = {
    "target": "chaos",                       # chaos | ech
    "version": "1.12",
    "power_on": {"none": "xbox", "buttons": {"y": "switch", "x": "generic"}},
    "battery_meter": True,
    "battery_levels": list(METER_LEVELS_STOCK),   # reading needed for 4 / 3 / 2 player lights
    "turbo_recovery": False,                      # our startup routine: hold Turbo at power-on = recovery
    "names": {"enabled": True, "xbox": "NYXI Chaos (Xbox)", "generic": "NYXI Chaos (DInput)"},
    "charger_nyxi": True,
    "turbo_off": False,                           # Turbo + button no longer sets rapid-fire
    "motion_fast": False,                         # motion sensor at 208 Hz
    "ds4": False,                                 # Generic mode becomes a DualShock 4 (PC)
    "ps4_lightbar": "follow",                     # PS4 light bar: follow / full / half / quarter / off
    "low_battery": False,                         # red ring pulse below about 10 %
    "xbox_rumble_fix": True,                      # Xbox mode: accept the standard motor-enable bits
    "ps4_rate": 200,
    "mode_switch": False,                         # each mode keeps its last host; sync + Capture + button reconnects                              # PS4 report rate: 200 or 100 Hz
    "idle_off": "stock",                          # idle power-off: stock (5 min), 10/15/30/60, never
    "color_order": "rgb",                    # rgb | grb (how the LEDs read the 3 bytes)
    "palette": list(PALETTE_STOCK),
    "preset_leds": None,                          # filled in by default_config (see preset_defaults)
    "ring_profiles": {
        "enabled": True,
        "generic": ["0000ff"] * 4,
        "xbox": ["00ff00"] * 4,
        "switch": ["ff0000"] * 4,
        "pairing_blink": "pulse",           # fast | slow | pulse | slow_pulse | solid
        "reconnect_blink": "slow",
        "while_connected": False,
        "on_usb": False,
    },
}
BLINK_SHIFT = {"fast": 8, "slow": 10, "solid": 0,   # on/off toggle every 2^n ms
               "pulse": 0x81, "slow_pulse": 0x82}  # soft fade up and down every 512 * 2^n ms


# Ring effects for custom presets (asm/ds4/fx.c). Order = the firmware's effect numbers.
FX_EFFECTS = ["static", "cycle", "puke", "rainbow", "rainbow_spin", "breathe", "strobe", "spin",
              "twinkle", "fire", "heartbeat", "comet", "confetti"]
FX_SPEEDS = ["very_slow", "slow", "medium", "fast", "very_fast"]
FX_PERIODS = {                      # ms per step (cycle, spin, confetti, strobe) or per cycle (the rest)
    "static": [1000] * 5,
    "cycle": [2000, 1000, 500, 250, 120], "spin": [2000, 1000, 500, 250, 120],
    "confetti": [2000, 1000, 500, 250, 120], "strobe": [2000, 1000, 500, 250, 120],
    "puke": [12000, 6000, 3000, 1500, 800], "rainbow": [20000, 10000, 5000, 2500, 1200],
    "rainbow_spin": [12000, 6000, 3000, 1500, 800], "breathe": [6000, 4000, 2500, 1500, 800],
    "heartbeat": [2000, 1500, 1100, 800, 600], "comet": [4000, 2000, 1200, 700, 400],
    "twinkle": [4000, 2000, 1000, 500, 250], "fire": [4000, 2000, 1000, 500, 250],
}
FX_SMOOTH = {"cycle", "spin", "confetti"}       # effects where "smooth" (fade between steps) applies


def preset_defaults():
    return {"enabled": [False] * 8, "leds": [[c] * 4 for c in PALETTE_STOCK],
            "effect": ["static"] * 8, "speed": ["medium"] * 8, "smooth": [False] * 8, "count": [2] * 8,
            "extra": [[["000000"] * 3 for _ in range(4)] for _ in range(8)]}


def default_config(target="chaos"):
    c = copy.deepcopy(DEFAULTS)
    c["preset_leds"] = preset_defaults()
    c["target"] = target
    if target == "ech":
        c["charger_nyxi"] = False
        c["names"]["xbox"] = XBOX_NAME_STOCK
        c["names"]["enabled"] = False
    return c


def merge(base, over):
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge(base[k], v)
        else:
            base[k] = v
    return base


def normalize(cfg):
    """Accept settings files from older versions (0.1.0 power_on keys, 0.8.0 preset1_leds)."""
    old = cfg.pop("preset1_leds", None)
    for gone in ("xbox_battery", "switch_layout", "switch_cal_fix", "battery_readout"):   # retired / always on
        cfg.pop(gone, None)
    pl = cfg.get("preset_leds") or {}
    for k, v in preset_defaults().items():                  # settings files from before 1.8.0
        pl.setdefault(k, v)
    cfg["preset_leds"] = pl
    if old and old.get("enabled"):
        pl["enabled"][0] = True
        pl["leds"][0] = list(old["leds"])
    po = cfg["power_on"]
    po.setdefault("buttons", {})
    for k in ("y", "x"):
        if k in po:
            po["buttons"][k] = po.pop(k)
    po["buttons"] = {k: v for k, v in po["buttons"].items() if v}
    return cfg


def load_config(path):
    with open(path) as f:
        over = json.load(f)
    base = default_config()
    if "power_on" in over:
        base["power_on"] = {"none": "xbox", "buttons": {}}
    return normalize(merge(base, over))


def parse_version(s):
    try:
        major, minor = s.strip().split(".")
        major, minor = int(major), int(minor)
    except ValueError:
        raise FirmwareError(f"version '{s}' should look like 1.12")
    if not (1 <= major <= 9 and 0 <= minor <= 99):
        raise FirmwareError("version must be between 1.00 and 9.99")
    return major, minor


def color_bytes(hexstr, order):
    h = hexstr.strip().lstrip("#")
    if len(h) != 6:
        raise FirmwareError(f"colour '{hexstr}' should be 6 hex digits, like 8000ff")
    r, g, b = bytes.fromhex(h)
    return bytes((g, r, b)) if order == "grb" else bytes((r, g, b))


# ---------------------------------------------------------------- patcher
class Patcher:
    def __init__(self, code, log=print):
        self.code = bytearray(code)
        self.log = log
        self.changes = []

    def _off(self, addr, n):
        o = addr - BASE
        if o < 0 or o + n > len(self.code):
            raise FirmwareError(f"address {addr:#x} is outside the firmware")
        return o

    def put(self, addr, old_hex, new, what):
        new = bytes.fromhex(new) if isinstance(new, str) else bytes(new)
        o = self._off(addr, len(new))
        if old_hex is not None:
            old = bytes.fromhex(old_hex)
            if bytes(self.code[o:o + len(old)]) != old:
                raise FirmwareError(f"{what}: firmware at {addr:#x} is not what this tool expects "
                                    "(different or already modified firmware)")
        self.code[o:o + len(new)] = new
        self.changes.append((addr, len(new), what))

# Per-LED colours for any ring preset; source: asm/preset_leds.S (in padding after a small function)
PERLED_HOOK = (0x10012DB6, "4568b7c80410", "6fe0af850100")   # set_leds start -> our routine
PERLED_CODE_ADDR = 0x10010E10
PERLED_CODE = "8342050003431500639c6206034325006398620603433500639462061303800063f06206371301100343c3e93353530013731300630603041303c00033836202b7130110938303ea33037300b71301009383033e130ec000930ef00f83420300b382b202b3d2d203238053001303130093831300130efeffe3120efe6f00400737180100b7c804106f00800a"
PERLED_CODE_V1 = "8342050003431500639c6206034325006398620603433500639462061303800063f06206371301100343c3e93353530013731300630603041303c00033836202b7130110938303ea33037300b71301009383033e130ec000930ef00f83420300b382b202b3d2d203238053001303130093831300130efeffe3120efe6780000037180100b7c804106f105072"  # 0.9-1.7
# 1.8.0: after the table, record which preset was drawn (for the ring effects); same source file
PERLED_SNAP = (0x10010F00, "8342050093e2020837730500130343f423005300a300b300b71301009383033e130ec00083c20300230253001303130093831300130efeffe3160efe6780000037730500230203f46f105067")
PERLED_MASK_ADDR = 0x10010E9C
PERLED_TABLE_ADDR = 0x10010EA0                               # 8 presets x 4 LEDs x 3 bytes
PERLED_SPACE = 0x1F0                                         # zero padding up to 0x10011000 in stock


# Every place this tool (any version) has ever changed, with the stock ECHTPower 1.05 bytes.
# Used to turn a backup of firmware built by this tool back into stock 1.05 before a new build.
OLD_XINPUT_SITE = (0x1001641E, "238ad72a")          # 1.06-1.11: no-button mode set inline


def stock_sites():
    sites = [(VREC_ADDR, "1017200e0105"), OLD_XINPUT_SITE, (MODE_NONE_SITE[0], MODE_NONE_SITE[1]),
             (FREE_AREA[0], "00" * (FREE_AREA[1] - FREE_AREA[0])), (0x10007B1C, "00" * 0xE4),
             (XBOX_NAME_ADDR, (XBOX_NAME_STOCK.encode() + b"\0").hex()),
             (PALETTE_ADDR, b"".join(color_bytes(c, "rgb") for c in PALETTE_STOCK).hex())]
    sites += [(h[0], h[1]) for h in (MODE_HOOK, METER_HOOK, BATTERY_HOOK, RING_HOOK, CHARGER, NAME_CODE,
                                     PERLED_HOOK)]
    sites += [(PERLED_CODE_ADDR, "00" * PERLED_SPACE)] + [(t[0], t[1]) for t in TURBO_OFF]
    sites += [(NEW_AREA[0], "00" * (NEW_AREA[1] - NEW_AREA[0])), XBOX_BATTERY_HOOK[:2], IDLE_HOOK[:2]]
    sites += [(t[0], t[1]) for t in MOTION_FAST]
    sites += [(a, "00" * n) for a, n in DS4_HOLES] + [(DS4_TRAMP[0], "00" * (len(DS4_TRAMP[1]) // 2))]
    sites += [t[:2] for t in XBOX_RUMBLE_FIX]
    sites += [SWITCH_LAYOUT[:2], SWITCH_FACTORY_CAL[:2], SWITCH_SPI_HOOK]
    sites += [MODE_SWITCH_SWAP, MODE_SWITCH_CAP, MODE_SWITCH_BEQ]
    sites += [(0x10008662, "456493074408"), (0x10000900, "0947639de706"), (0x100089A8, "efb0cfbb"),
              (0x1000A0F8, "29494a86"), (DS4_HID_RECORD[0], DS4_HID_STOCK), DS4_COD[:2]]
    sites += [(a, o) for a, o, _ in DS4_DEVID]
    return sites


def to_stock(code):
    """(stock ECHTPower 1.05 code, True) for code this tool built; (code, False) if already stock.
    Raises FirmwareError for anything else."""
    from . import fw
    if fw.identify(code):
        return code, False
    c = bytearray(code)
    for addr, orig in stock_sites():
        b = bytes.fromhex(orig)
        c[addr - BASE:addr - BASE + len(b)] = b
    if fw.identify(bytes(c)):
        return bytes(c), True
    if hashlib.sha256(code).hexdigest() == NYXI_100_SHA:
        raise FirmwareError("this is NYXI's original firmware 1.00; building from it is not supported yet "
                            "(the tool patches ECHTPower 1.05). Your backup is still valid.")
    raise FirmwareError("this firmware is not ECHTPower 1.05 or a build made by this tool")


def c_li_a4(v):
    return (0x4000 | (14 << 7) | ((v & 0x1F) << 2) | (((v >> 5) & 1) << 12) | 1).to_bytes(2, "little")


NYXI_100_SHA = "7024f83ed001af65bd8cda71280cc3455595eadba3f57e90d371d18f0385c326"


def apply(code, cfg, log=print):
    """Return (patched code, version number, model ID, list of changes)."""
    from . import fw
    p = Patcher(code, log)
    major, minor = parse_version(cfg["version"])
    version = major * 100 + minor
    order = cfg.get("color_order", "rgb")

    # version record KeyLinker reads, plus product ID of the target
    pid = PID_CHAOS if cfg["target"] == "chaos" else PID_ECH
    rec = bytes([0x10, 0x17, pid >> 8, pid & 0xFF, major, minor])
    p.put(VREC_ADDR, "1017200e0105", rec, "KeyLinker version and product ID")

    # power-on mode window
    po = normalize(cfg)["power_on"]
    keys = {b[0]: b for b in BUTTONS}
    for k, m in list(po["buttons"].items()) + [("none", po["none"])]:
        if k != "none" and k not in keys:
            raise FirmwareError(f"unknown button '{k}'")
        if m not in MODE_VALUES:
            raise FirmwareError(f"unknown mode '{m}' for {k}")
    if po["none"] != STOCK_POWER_ON["none"] or po["buttons"] != STOCK_POWER_ON["buttons"]:
        table = b""
        for key, label, byte, bit, _tested in BUTTONS:          # priority order
            if key in po["buttons"]:
                table += bytes([byte, bit, MODE_VALUES[po["buttons"][key]]])
        table += b"\0\0\0"
        if len(table) > MODE_TABLE_MAX:
            raise FirmwareError("too many buttons assigned")
        code_bytes = bytes.fromhex(MODE_CODE)
        p.put(MODE_CODE_ADDR, "00" * len(code_bytes), code_bytes, "power-on buttons: routine")
        p.put(MODE_TABLE_ADDR, "00" * len(table), table,
              "power-on buttons: " + ", ".join(f"{keys[k][1]}->{m}" for k, m in po["buttons"].items()))
        p.put(MODE_HOOK[0], MODE_HOOK[1], MODE_HOOK[2], "power-on buttons: hook")
        p.put(MODE_NONE_SITE[0], MODE_NONE_SITE[1], c_li_a4(MODE_VALUES[po["none"]]),
              f"no button at power-on -> {po['none']}")

    if cfg["battery_meter"]:
        p.put(METER_HOOK[0], METER_HOOK[1], METER_HOOK[2], "battery meter: hook in the player-light code")
        lv = cfg.get("battery_levels", METER_LEVELS_STOCK)
        p.put(METER_CODE[0], METER_CODE[1], meter_code(lv),
              "battery meter: routine" + ("" if tuple(lv) == METER_LEVELS_STOCK
                                          else f" (4/3/2 lights from {lv[0]}/{lv[1]}/{lv[2]})"))

    # battery read-out (Bluetooth command 0x93, 0.x-1.7) is retired: its routine sat where the RAM
    # trampolines now live in every build. stock_sites() still undoes it in old builds.

    n = cfg["names"]
    if n["enabled"]:
        x = n["xbox"].encode("ascii", "replace")
        g = n["generic"].encode("ascii", "replace")
        if not 1 <= len(x) <= XBOX_NAME_MAX:
            raise FirmwareError(f"Xbox name must be 1 to {XBOX_NAME_MAX} characters")
        if not 1 <= len(g) <= GENERIC_NAME_MAX:
            raise FirmwareError(f"generic name must be 1 to {GENERIC_NAME_MAX} characters")
        p.put(XBOX_NAME_ADDR, XBOX_NAME_STOCK.encode().hex() + "00", x.ljust(XBOX_NAME_MAX + 1, b"\0"),
              "Bluetooth name in Xbox mode")
        p.put(GENERIC_NAME_ADDR, "00" * (len(g) + 1), g + b"\0", "Bluetooth name in generic mode")
        p.put(NAME_CODE[0], NAME_CODE[1], NAME_CODE[2], "generic mode uses the new name")

    if cfg["charger_nyxi"]:
        p.put(CHARGER[0], CHARGER[1], CHARGER[2], "charger setting from NYXI 1.00")

    if cfg.get("turbo_off"):
        for t, why in zip(TURBO_OFF, ("Turbo + button no longer sets rapid-fire",
                                      "saved rapid-fire buttons not restored (1/2)",
                                      "saved rapid-fire buttons not restored (2/2)")):
            p.put(t[0], t[1], t[2], why)

    if cfg.get("xbox_rumble_fix", True):
        for addr, old, new in XBOX_RUMBLE_FIX:
            p.put(addr, old, bytes.fromhex(new), "Xbox mode: rumble accepts the standard motor bits")

    # Switch mode as on a real Pro Controller (always since 1.8.0; "_stock_switch" is for tests)
    if not cfg.get("_stock_switch"):
        p.put(SWITCH_LAYOUT[0], SWITCH_LAYOUT[1], bytes.fromhex(SWITCH_LAYOUT[2]),
              "Switch mode: Nintendo button positions (A right, B bottom)")
        p.put(SWITCH_FACTORY_CAL[0], SWITCH_FACTORY_CAL[1], bytes.fromhex(SWITCH_FACTORY_CAL[2]),
              "Switch mode: full-range factory stick calibration")
    if not cfg.get("_stock_switch") or cfg.get("ds4") or cfg.get("low_battery") or fx_used(cfg) \
            or cfg.get("mode_switch"):
        for addr, old, new, why in ds4_patches(cfg, code):
            p.put(addr, old, new, why)
    if cfg.get("mode_switch"):
        for addr, old, new, why in mode_switch_patches():
            p.put(addr, old, new, why)
    if cfg.get("ds4"):
        g = DS4_NAME.encode()
        if not n["enabled"]:
            p.put(NAME_CODE[0], NAME_CODE[1], NAME_CODE[2], "PS4 mode: generic-mode name from firmware")
            p.put(GENERIC_NAME_ADDR, "00" * (len(g) + 1), g + b"\0", "PS4 mode: name \"Wireless Controller\"")
        else:
            p.code[GENERIC_NAME_ADDR - BASE:GENERIC_NAME_ADDR - BASE + GENERIC_NAME_MAX + 1] = \
                g.ljust(GENERIC_NAME_MAX + 1, b"\0")
            log("   PS4 mode: Generic-mode name replaced by \"Wireless Controller\"")

    if cfg.get("motion_fast"):
        for t in MOTION_FAST:
            p.put(t[0], t[1], t[2], "motion sensor at 208 Hz")

    idle = str(cfg.get("idle_off", "stock"))
    if idle not in IDLE_CHOICES:
        raise FirmwareError(f"idle power-off must be one of {', '.join(IDLE_CHOICES)}")
    if IDLE_CHOICES[idle] is not None:
        code_bytes = bytes.fromhex(IDLE_CODE) + IDLE_CHOICES[idle].to_bytes(4, "little")
        p.put(IDLE_ADDR, "00" * len(code_bytes), code_bytes,
              "idle power-off: " + ("never" if idle == "never" else f"{idle} minutes"))
        p.put(IDLE_HOOK[0], IDLE_HOOK[1], IDLE_HOOK[2], "idle power-off: start-up hook")

    pal = cfg["palette"]
    if len(pal) != 8:
        raise FirmwareError("there must be 8 preset colours")
    newpal = b"".join(color_bytes(c, order) for c in pal)
    stockpal = b"".join(color_bytes(c, "rgb") for c in PALETTE_STOCK)
    if newpal != stockpal:
        p.put(PALETTE_ADDR, stockpal.hex(), newpal, "ring preset colours")

    pl = cfg.get("preset_leds")
    if pl and any(pl["enabled"]):
        check_presets(pl)
        mask = sum(1 << k for k in range(8) if pl["enabled"][k])
        table = b"".join(color_bytes(c, order) for leds in pl["leds"] for c in leds)
        p.put(PERLED_CODE_ADDR, "00" * (len(PERLED_CODE) // 2), PERLED_CODE, "per-LED presets: routine")
        p.put(PERLED_SNAP[0], "00" * (len(PERLED_SNAP[1]) // 2), PERLED_SNAP[1],
              "per-LED presets: tell the ring effects which preset is shown")
        p.put(PERLED_MASK_ADDR, "00", bytes([mask]),
              "per-LED presets: " + ", ".join(str(k + 1) for k in range(8) if pl["enabled"][k]))
        p.put(PERLED_TABLE_ADDR, "00" * 96, table, "per-LED presets: colour table")
        p.put(PERLED_HOOK[0], PERLED_HOOK[1], PERLED_HOOK[2], "per-LED presets: hook in the ring code")

    rp = cfg["ring_profiles"]
    if rp["enabled"]:
        blob = b""
        for prof in PROFILES:
            leds = rp[prof]
            if len(leds) != 4:
                raise FirmwareError(f"{prof} profile needs 4 LED colours")
            blob += b"".join(color_bytes(c, order) for c in leds)
        flags = (1 if rp["while_connected"] else 0) | (2 if rp["on_usb"] else 0)
        blob += bytes([BLINK_SHIFT[rp["pairing_blink"]], BLINK_SHIFT[rp["reconnect_blink"]], flags])
        code_bytes = bytes.fromhex(RING_CODE)
        p.put(RING_CODE_ADDR, "00" * len(code_bytes), code_bytes, "ring profile colours: routine")
        p.put(RING_CFG_ADDR, "00" * len(blob), blob, "ring profile colours: colour table")
        p.put(RING_HOOK[0], RING_HOOK[1], RING_HOOK[2], "ring profile colours: hook in the ring code")

    model = fw.MODEL_CHAOS if cfg["target"] == "chaos" else fw.MODEL_ECH
    return bytes(p.code), version, model, p.changes


# ---------------------------------------------------------------- DualShock 4 (PC) mode
# PS4 controller mode: replaces Generic mode with a DualShock 4 Bluetooth identity and protocol for PCs,
# Steam and Android (not PlayStation consoles, which need Sony's authentication). Source:
# asm/ds4 (ds4.c, stubs.S, tramp.S; build.sh prints the bytes below).
# >>> ds4 build (asm/ds4/update_app.py writes this block; do not edit by hand)
DS4_CODE = [
    (0x10011094, "000102840583810280143c6401007d0100000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000002300b50013d68500a300c50013d605012301c500e181a301b5008280"),
    (0x10017FF4, "011106ce22cc26ca4ac8014444001949630d2001228597400000e780e0d82390a40005048904e31724ff37770500034587f399455000930627f11307e7f185c98317060001cd8394060063d497002390f6008314070063c5f40029a02390f6002310f700fd15890609060907f1f98d455000b77605009386c6f289cd19c1984211a00147831706003e9798c2fd1591060906edf505059375f50fb7780500938505f8238ca8f2b5e101480146238c08f28d451387e8f1938728f185c90315070083960700b306d5406343d800c2860315670083946700058d6343a6003285fd150907890736882a86f1f91795ffff930565fb03c5950011c903c595006347050103c5a5000a056354c506814550004565930655091385c8f019470948a167fd1729c3035406006362b8028314050042044184058c6343f4003e84e17463c38400617493140401e18019a093548400a38f86fe238096008505890609050906e392e5fcf2406244d24442490561828006088d46377505001307c5f29307c5f0930200080943d9d2084303c6b500334455020606634c860203c5b50006053305a0406345a4020396070083c39500118ca284634364008944795563439500f95463e30301a28426962390c700fd1611078907ddfa25bfffffff"),
    (0x10029A34, "011106ce22cc26ca4ac84ec6b7750500838545f463d5050c2a8913f87500131528009775feff9385e5642e9583450500138635ff1376f60f9306400f6361d60a8144b14645671307073e3774050091ce33e6e40003460600b387840083c787f48504fd16e305f6fe9da845668326064f37760500032746f509e713e71600232ae6f40356250051476363c70051468e0517170000130787acba958041cc4103471500b7790500138549f58a878a84029403c559f4b1451306f00f81cd83c60400b386a602b3d6c6022380d400fd158504f5f50a85ca8597000000e780207af2406244d2444249b24905618280411106c622c402c2480097000000e780a0f045658345452b05469776feff1384a6556399c5020345d5358d456314b5020345c4000d8985456314b50237750500034535f011cd0345d40005e945651305253935a037750500a30105f0a30205f00345e40011c548009730feffe780802d1245b2402244410182801305d40003450500b335a00037760500834606f0fd154d8d1377f50f3305d702834516f09306f00f034626f03355d502b385e502b3d5d5023306e6023356d602540097600100e780805c71bf0c411396d500b18d13d61501b18d13965500b18d0cc12e858280"),
    (0x10029C48, "9775feff03c5b54509466362c50237750500034675f00506a303c5f083c5b5451376f60f6373b6008280a30305f0411106c637760500032586f0b755445a9385b534630bb502014593058003130606f0894699c91307b5ff6364d700230006000505fd150506fdf53755445a1305b534b775050023a4a5f01305e004c5659385550811c5238005007d15850565fd45664545a302a6081305000c2303a608a303060811459305c6061306860811c983960500a1822300d6007d158905050665f945658345c52e8348d52e0348e52e03474503a1476363f700214793971500c18b9396e501e5821396350013760608dd8e598e558e2306c50899811396c8016982d18d139618001376060cd18da306b508b775050003c645f005062382c5f06a089355e8010a06d18d2307b5089395f801fd85a307b508fa0893d5f8412308b5088325054f1306c00bb385c502a308b508a1812309b50897e0feffe780602549650355250a13050580130585ab9305b0043345b502b325a000b305b0406d8da9456363b50029458325c006ae0563dc0500c56583c5c53511466394c5006d4519a013650501c565a382a50ab240410117c3010067002332"),
    (0x10029E50, "397106de22dc26da4ad84ed652d456d25ad05ece62cc66ca2a894841368ab289b3dac602be8b3a8b6394aa0813754b00130b001005c133853a033305aa40220533553503933505080605130505f0fd1533fba500410991449dcc03550900930511019760feffe780204a035589ff9305e1009760feffe7802049930511011306e1005e85da8697100000e78020affd1409098d0bf9f0f2506254d2544259b259225a925a025bf24b624cd24c216182802322590193048900914c130c0060e3870cf603d40400239484004a8597000000e780a0cc1375f53f229513050510337585032390a400fd1c8904e39c0cfc3dbf97220100e78242c5be8b2a8b3d452605b34ac50213851a00131915002a99b30920414205418589453345b50205054205135a0541890a93048b01114d0d6c930c0060630a0d0603d404005a8597000000e780a0c51375e50f01c919c44204418463448900635534035a8597000000e780c0c33374550352945a8597000000e780c0c2058919c1330480402390840003d504ff62952295336595032398a4fe42054181de859760feffe78000377d1d89048d0be31a0df897220100e782a2bb8280"),
    (0x1002A498, "757106c722c526c34ac145640345b4fc97100100e780e06a8345442b2a842e8597100100e780e069630fa40a9305e0033305b5029365056013052104014697e0feffe7800091930500109384e5031385a4dc05c14800014697e0feffe780608f0345a100a68575f11305a005a305a10031a048009720ffffe780608d1305e0033305a402936505604800054697e0feffe780208c0345910403498104a3040104130400109344a505130584e005c948009720ffffe780a08913450410458db36525011305210491c148000546a28597e0feffe78000881304e403f9b737a501101305e5ca0295ba402a449a440a49496182800000acbc03100000000024a1021000000000409f021000000000a4bd031000000000a4bd031001000000acbc031005000000acbc03100600000024a1021001000000c05e041000000000c05e041001000000acbc03100a000000acbc03100b000000509e021000000000"),
    (0x1003BCAC, "97020000e782a2e83e8aae89b3f6c602139586003355c5029375f5031337050893b70503e1447d8f63e6950093070003b385b7408e053307e04093070004f98d6366f50013971500ba958981954a3356560333b6c6003306c04013070008931615006366e5001307e01fb306d7400144138b8502937bf60fb385d6021306e00f33dcc502931c2500114da94d6301a007e284638c5903da846389b903de8419456385a902131584003385ac401375c53f9305f02f63e9a5008d453355b5029304f00f898c19a0930405d04a85a285014697a00000e7808041aa855285268697000000e780a0d805040d0ae313a4fb97a20000e78202448280011106ce22cc26ca4ac84ec63e84814433f5c602930600603305d5023359c50293b91500fd19138504a009cd33f599004a95a2859740fdffe780c057938404180d04d5b7f2406244d2444249b24905618280"),
    (0x10045EC0, "9762ffffe78262c73e8b2e8aaa89814b93040502914c370505003355c5022ac41725fdff930a852e1305007d3345c502130d1500934df5ff63840c0c83c5040063020a0603c544006391a5024e859740feffe78080cd83c504001306a00b3375c502130565042382a4001375f50f0d8d6343a5016a8563c3ad006e853384a500238084004a85de85014697000000e780a024aa851376f40f5a859760ffffe780a0bb89a899ed4e859740feffe780e0c742054181130cf00fa245636bb50083c50400138545ffb3b5a500fd1533fca500238084014a85de85014697000000e780a01faa859376fc0f5a8556869750feffe780c0a1850bfd1c85040d0be3900cf497020000e782a22182807d56b786b8ed938606328dc103470500fd15398e214709cb935716007e067d86758e3d8e7d176dfb0505edf11345f6ff8280"),
    (0x10017D68, "4565834545244546639ac506b77505000546a382c5f003457524937515009dc9c56683c5b62403c6a62481c983c6463589e6c5663d47238ee6fe01cac56603c7563501e73d47a38ee6fec566238ab634a38ac63409891dc145658345c524377605002300b6f08345d524a300b6f00345e5242301a6f00545a301a6f08280b726011001c69387a63919a09387e6391306e0038287"),
    (0x1001BD98, "9755ffff9385c52faa950386350093151600b989c56693860644d58d8395050063540600b305b0400d46634cc500860521657d1563c3a500aa8561756343b500e17513950501418582809305e0031306f00f91c52300c500fd150505e5fd8280"),
    (0x1001BF80, "0347f9008342c90013036004639c670013030006639c6204b7f50410938595206f00000313030008639262041303200163986700b7f504109385e5226f0040011303d00163946702b7f504109385952313060700130390006374c300130603001305540137530500670043599306d0033753050067004356"),
    (0x1002A124, "97220100e78202a7c289be8b2e89814433dcc6023305cc02898ea20633d5c6029375370009831336050813461600798e938615000605130505f03306c040337aa600b37adc0213851a00b3c5ba0093b51500fd1533fba500914c63079007630a090233848401937534004e85014697c00100e78020002a8d930514008d894e85014697c00100e780e0fe2a865e85ea851da04e85a685568697c00100e78080fd2a844e85a6855a8697c00100e78080fc2a865e85a285d28697000000e780c07e85048d0be39d94f997220100e782429c8280"),
    (0x1002A2AC, "944145669308063e9de2814731473778050001cf33e6170103460600b3860701238cc6f285077d1775f7854694c18145b14699ca0346050033e715012300c7008505fd160505fdf68280"),
    (0x1002A314, "411106c622c426c283c515002a8409463d056382c5041546638fc5029385d5f5dde99305200391c523000500fd150505e5fd1305300aa307a4002308a400a30904020545230aa402a30ca402230d040213062003ada8377605008546a302d6f01306e002aa8611c6238006007d16850665fe1306300aa307c4002308b40013062401c9461737feff130707c181ce83170700a30ff6fea1832300f600fd1609060907f5f69546130660026392d502930454039305600297c00100e78000c0aa8526859770feffe780e0e01306a002a306c400054511a00145b2402244924441018280"),
    (0x1003BB14, "8d461307f00f89ce83c70500b387c702b3d7e7022300f500fd1685050505edf68280397106de22dc26da4ad84ed652d456d25ad05ece62cc66ca6ac86ec642898282c56503c6950499466308d50011e67915133515000605828003c555c50d8982800000130101ff23261100efe09e918320c1001301010137b3031067006342797106d622d426d24ad04ece52cc56ca5ac85ec662c466c26ac08282b250225492540259f249624ad24a424bb24b224c924c024d45618282"),
    (0x100401A4, "011106ce368801432ac82eca32cc4c0091481715fdff9302e5ed1c08630510038d462e85168681ce034706000a073e9718432300e500fd1605060505f5f605038d05e31f13fd4800c28597a0feffe780e00bf24005618280"),
    (0x10046118, "411106c622c437750500034555f00dcd456405452304a40a130500082305a40a2307a40a130544089305b00497000000e78060e8aa851305f40c97b0fcffe78020091305f0040da0c5650545a382a50825459385850801c903c60500238fc5fe7d15850575f92d45c5652391a5fe05452384a500b24022444101828015c67d1693963500b695930640023305d50297b6fcff9386e6ef36952e9593151600b2952e9513050502828031463305c50213961500b2952e95b7150110938505ea2e958280f2506254d2544259b259225a925a025bf24b624cd24c424db24d21618282"),
    (0x1002A6C4, "130101ff23261100eff04fc52324a10037030500e70043160325810063040500ef20de898320c1001301010167800000"),
    (0x1002A9C8, "130700103308d7408d486384080203c70500834706003307e802b387d7023e9721832300e500fd18850505060505e39008fe8280"),
    (0x1000CE60, "c96583d5250a174600000346c6238326c0061397b600aa860145634f07000567130787bb0a063a96130746066366b70081c9054563f6c500b77505002383a5f037750500034565f08545631eb50045650325054f8965938505713375b5029305b05d63f3a50082809305e02e6366b5001306c05d3305a640456603462639130700066364c700130600063305c5023355b50281450146173303006700e32a"),
    (0x1000CF18, "1307f0ffb7270100238ae70cb712010003c3a22b13730302630e030013033000a38c622203c3422b2380622013032000a38762fc37630110670023469302100063985700efa0d060375301006700c3b7130720006386e700375301006700c3b737530100670063b00145b14537760500c5669386063e81cd3307c500034787f3b367d5002380e7000505fd15f5f5828000000000000000400040004000c000c000c0e803e803002000e0002000e0002000e000001305040093850400efd00134631805001309a000130609006fd08f916fd00f8c"),
    (0x10010354, "411199663306d500138306b02a938d43130ed10093020060130800c09308f01f33555602b3065502b307d640130700403e8563e4e70013050040638903023307d3409306f00f636a070163e5f80093c6f71f21a0b306a040be962300de00fd13130606e0130303e0050e5dbf0d4517160000130626cd9306d10001cd034706003697034707002380e5007d150506850575f541018280"),
]
DS4_TRAMP = (0x10007B98, "1763fd0fe70003cb6f0050191793fb0f670003fb1763fd0f670083711783fc0f6700c3fc")         # runs in RAM at 0x53F98
DS4_SYMS = {"get_hook": 0x1000CFCC, "out_hook": 0x1000CF54, "led_hook": 0x1002A6C4, "spi_hook": 0x1001BF80, "ds4_report": 0x10029C48, "swap_hook": 0x1003BB78, "cap_changed": 0x1000CF18, "cap_same": 0x1000CF24, "swap_now": 0x1002A498, "CFG": 0x10011094, "FX": 0x100110A4}
DS4_HOLES = [(0x10011094, 0x16C), (0x10017FF4, 0x1D8), (0x10029A34, 0x1CC), (0x10029C48, 0x1B8), (0x10029E50, 0x1B0), (0x1002A498, 0x168), (0x1003BCAC, 0x14C), (0x10045EC0, 0x140), (0x10017D68, 0x94), (0x1001BD98, 0x64), (0x1001BF80, 0x78), (0x1002A124, 0xD8), (0x1002A2AC, 0x4C), (0x1002A314, 0xE8), (0x1003BB14, 0xE8), (0x100401A4, 0x58), (0x10046118, 0xE0), (0x1002A6C4, 0x38), (0x1002A9C8, 0x34), (0x1000CE60, 0xA0), (0x1000CF18, 0xE0), (0x10010354, 0xA8)]
# <<< ds4 build
DS4_CFG_ADDR = 0x10011094                   # CFG (ds4.c, 16 bytes), then FX (fx.c, 320 bytes)
FX_ADDR = DS4_CFG_ADDR + 16

LIGHTBAR_SCALE = {"follow": 0, "full": 255, "half": 128, "quarter": 64, "off": 0}
LOW_BATTERY_MV = 3500                       # about 10 % for this battery
# Stock bug: Xbox-mode rumble turns the motors on only for the trigger-motor bits (0x04, 0x08) of
# report 3. Steam sets all four bits; the Linux kernel driver sets the motor bits 0x02/0x01 only.
XBOX_RUMBLE_FIX = [(0x1000091A, "93774700", "93776700"),    # strong: andi a5,a4,4 -> 6 (0x02|0x04)
                   (0x1000094A, "218b", "258b")]            # weak: c.andi a4,8 -> 9 (0x01|0x08)
# Stock: in Switch mode every button report first swaps A<->B and X<->Y (0x10014FBA), so the
# bottom button is sent as A. Removing the call gives Nintendo's positions (bottom B, right A).
SWITCH_LAYOUT = (0x100046C8, "1743fc0fe700234f", "1300000013000000")
# Stock: the factory stick calibration (0x603D) claims the sticks reach only ~75 % of their range,
# and the reply knows only whole-block reads, so drivers reading the parts (0x8012, 0x801D,
# 0x6046) got zeros. Full-range data plus a handler for those reads (stubs.S, spi_hook).
SWITCH_FACTORY_CAL = (0x1004F200, "c88561e4d77d69665c4a08784166586ab562",
                      "fff77f000880000880" "000880000880fff77f")
SWITCH_SPI_HOOK = 0x10009160, "9306d003"    # RAM 0x55560: li a3,61 -> j t_spi (0x53FBC)
PS4_RATES = {200: 1, 100: 2}
# Switch modes without pairing again (asm/ds4/modes.c, stubs.S): three patches in the stock mode
# change of the power-key handler (0x1001638E), all reached only right after a mode was chosen.
MODE_SWITCH_SWAP = (0x1001644E, "ef40927d")              # jal 0x1003B426 -> jal swap_hook
MODE_SWITCH_CAP = (0x1001645A, "7d57c967238ae70c")       # -> j cap_changed ; j cap_same
MODE_SWITCH_BEQ = (0x10016446, "630ef700")               # beq a4,a5,+0x1C -> +0x18 (j cap_same)
DS4_HID_RECORD = 0x1004BC24, 359            # generic HID service record (replaced in place)
DS4_HID_STOCK = ("3601640900000a000100000900013503191124090004350d350619010009001135031900110900053503191002090006350909656e09006a0901000900093508350619112409010009000d350f350d35061901000900133503190011090100250747616d65506164090101250747616d65506164090102250b5a6869587520546563682e0902000901000902010901110902020840090203082109020428010902052801090206358c358a08222586050c0901a1018502150025017501950809cd09b609b509ea09e909b80a24020a23028102c005010905a10185070901a1000930093109320935150026ff00750895048102c00939150025073500463b016514750495018142750495018101050919012910150025017501951081020502150026ff0009c409c5950275088102750895018101c0090207350835060904090901000902082800090209280109020a280109020b09010009020c090c8009020d280009020e2801")
DS4_DEVID = [(0x1004BC0A, "1949", "054c"), (0x1004BC10, "0402", "05c4"), (0x1004BC16, "011b", "0100")]
DS4_COD = (0x10012D88, "13054550", "13058550")   # generic class of device 0x2504 -> 0x2508
DS4_NAME = "Wireless Controller"
DS4_DESCRIPTOR = bytes.fromhex(
    "05010905a101"                      # Game Pad application
    "8501" "0930093109320935" "150026ff0075089504" "8102"   # report 0x01 (basic): LX LY RX RY
    "0939150025077504950181" "42"       # hat
    "05091901290e15002501750195" "0e8102"   # 14 buttons
    "0600ff0920253f7506950181" "02"     # counter (vendor)
    "050109330934150026ff00750895028102"    # L2 R2 (Rx Ry)
    "851106" "00ff0920150026ff00750895" "4d8102"   # report 0x11 input, 77 bytes (vendor)
    "0921954d9102"                      # report 0x11 output, 77 bytes
    "850209249524b102"                  # feature 0x02, 36 bytes (calibration)
    "850509339528b102"                  # feature 0x05, 40 bytes (calibration, Bluetooth)
    "85a309259530b102"                  # feature 0xA3, 48 bytes (firmware info)
    "c0")
DS4_IMU_DEFAULT = [0x84, 0x05, 0x83, 0x81, 0x02, 0x80]   # gyro x y z, accel x y z <- Switch axes


def _jal(rd, frm, to):
    off = to - frm
    if off % 2 or not -(1 << 20) <= off < (1 << 20):
        raise FirmwareError(f"jump from {frm:#x} to {to:#x} out of range")
    o = off & 0x1FFFFF
    w = ((o >> 20 & 1) << 31) | ((o >> 1 & 0x3FF) << 21) | ((o >> 11 & 1) << 20) | ((o >> 12 & 0xFF) << 12) \
        | (rd << 7) | 0x6F
    return w.to_bytes(4, "little")


def _beq(rs1, rs2, frm, to):
    off = to - frm
    if off % 2 or not -4096 <= off < 4096:
        raise FirmwareError(f"branch from {frm:#x} to {to:#x} out of range")
    o = off & 0x1FFF
    w = ((o >> 12 & 1) << 31) | ((o >> 5 & 0x3F) << 25) | (rs2 << 20) | (rs1 << 15) | (0 << 12) \
        | ((o >> 1 & 0xF) << 8) | ((o >> 11 & 1) << 7) | 0x63
    return w.to_bytes(4, "little")


def mode_switch_patches():
    a, c = MODE_SWITCH_SWAP[0], MODE_SWITCH_CAP[0]
    return [(a, MODE_SWITCH_SWAP[1], _jal(1, a, DS4_SYMS["swap_hook"]),
             "mode switch: keep each mode's last host"),
            (c, MODE_SWITCH_CAP[1], _jal(0, c, DS4_SYMS["cap_changed"]) + _jal(0, c + 4, DS4_SYMS["cap_same"]),
             "mode switch: sync + Capture + mode button reconnects instead of pairing"),
            (MODE_SWITCH_BEQ[0], MODE_SWITCH_BEQ[1], _beq(14, 15, MODE_SWITCH_BEQ[0], c + 4),
             "mode switch: same check when the mode did not change")]


def _de(t, body):
    """SDP data element: t = type<<3."""
    n = len(body)
    if t >> 3 in (6, 4) and n > 255:
        return bytes([t | 6]) + n.to_bytes(2, "big") + body
    if t >> 3 in (6, 4):
        return bytes([t | 5, n]) + body
    return bytes([t | {1: 0, 2: 1, 4: 2}[n]]) + body


def ds4_hid_record():
    u8 = lambda v: _de(1 << 3, bytes([v]))
    u16 = lambda v: _de(1 << 3, v.to_bytes(2, "big"))
    u32 = lambda v: _de(1 << 3, v.to_bytes(4, "big"))
    uuid = lambda v: _de(3 << 3, v.to_bytes(2, "big"))
    text = lambda v: _de(4 << 3, v.encode())
    boolean = lambda v: _de(5 << 3, bytes([v]))
    seq = lambda *x: _de(6 << 3, b"".join(x))
    attrs = [
        (0x0000, u32(0x00010000)),
        (0x0001, seq(uuid(0x1124))),
        (0x0004, seq(seq(uuid(0x0100), u16(0x0011)), seq(uuid(0x0011)))),
        (0x0005, seq(uuid(0x1002))),
        (0x0006, seq(u16(0x656E), u16(0x006A), u16(0x0100))),
        (0x0009, seq(seq(uuid(0x1124), u16(0x0100)))),
        (0x000D, seq(seq(seq(uuid(0x0100), u16(0x0013)), seq(uuid(0x0011))))),
        (0x0100, text(DS4_NAME)),
        # 0x0101 description and 0x0102 provider are optional; left out to make room for the
        # basic report 0x01 in the descriptor (the record must fit the stock 359 bytes)
        (0x0200, u16(0x0100)), (0x0201, u16(0x0111)), (0x0202, u8(0x08)), (0x0203, u8(0x00)),
        (0x0204, boolean(1)), (0x0205, boolean(1)),
        (0x0206, seq(seq(u8(0x22), _de(4 << 3, DS4_DESCRIPTOR)))),
        (0x0207, seq(seq(u16(0x0409), u16(0x0100)))),
        (0x0208, boolean(0)), (0x0209, boolean(1)), (0x020A, boolean(1)), (0x020B, u16(0x0100)),
        (0x020C, u16(0x0C80)), (0x020D, boolean(0)), (0x020E, boolean(0)),
    ]
    body = b"".join(u16(a) + v for a, v in attrs)
    rec = bytes([0x36]) + len(body).to_bytes(2, "big") + body
    if len(rec) > DS4_HID_RECORD[1]:
        raise FirmwareError("DS4 service record too long")
    return rec.ljust(DS4_HID_RECORD[1], b"\0")


def fx_used(cfg):
    pl = cfg.get("preset_leds") or {}
    return any(on and fx != "static" for on, fx in zip(pl.get("enabled", []), pl.get("effect", [])))


def check_presets(pl):
    n8 = lambda key: len(pl.get(key, ())) == 8
    if not all(n8(k) for k in ("enabled", "leds", "effect", "speed", "smooth", "count", "extra")) \
            or any(len(x) != 4 for x in pl["leds"]) or any(len(x) != 4 or any(len(y) != 3 for y in x)
                                                          for x in pl["extra"]):
        raise FirmwareError("custom presets need 8 presets of 4 LEDs (colour 1 plus 3 more each)")
    for k in range(8):
        if pl["effect"][k] not in FX_EFFECTS:
            raise FirmwareError(f"preset {k + 1}: unknown effect '{pl['effect'][k]}'")
        if pl["speed"][k] not in FX_SPEEDS:
            raise FirmwareError(f"preset {k + 1}: unknown speed '{pl['speed'][k]}'")
        if pl["count"][k] not in (1, 2, 3, 4):
            raise FirmwareError(f"preset {k + 1}: colours per LED must be 1 to 4")


def fx_table(pl, order):
    """The 320-byte FX block of fx.c: 8 x (effect, flags, period ms) then the extra colours."""
    head, extra = b"", b""
    for k in range(8):
        fx = pl["effect"][k] if pl["enabled"][k] else "static"
        flags = (pl["count"][k] - 1) | (4 if pl["smooth"][k] else 0)
        period = FX_PERIODS[fx][FX_SPEEDS.index(pl["speed"][k])]
        head += bytes([FX_EFFECTS.index(fx), flags]) + period.to_bytes(2, "little")
        extra += b"".join(color_bytes(c, order) for led in pl["extra"][k] for c in led)
    return head + extra


def ds4_patches(cfg, code):
    """(address, stock hex, new bytes, description) for the code shared by PS4 mode, the ring
    effects, the low-battery warning and the Switch calibration fix: the code and the RAM
    trampolines always; the ring LED hook for PS4 mode, effects or the warning; the PS4 identity
    and protocol hooks only with PS4 mode."""
    ps4, low, fx = bool(cfg.get("ds4")), bool(cfg.get("low_battery")), fx_used(cfg)
    spi = not cfg.get("_stock_switch")
    rate = cfg.get("ps4_rate", 200)
    if rate not in PS4_RATES:
        raise FirmwareError("ps4_rate must be 200 or 100")
    order = cfg.get("color_order", "rgb")
    omap = [0, 1, 2] if order == "rgb" else [1, 0, 2]
    imu = cfg.get("ds4_imu", DS4_IMU_DEFAULT)
    if len(imu) != 6 or any(not 0 <= (v & 0x7F) <= 5 for v in imu):
        raise FirmwareError("ds4_imu needs 6 entries: Switch axis 0-5, +0x80 to negate")
    lb = cfg.get("ps4_lightbar", "follow")
    if lb not in LIGHTBAR_SCALE:
        raise FirmwareError(f"ps4_lightbar must be one of {', '.join(LIGHTBAR_SCALE)}")
    what = "shared code (PS4 mode, ring effects, warnings, Switch fixes)"
    out = []
    for addr, hx in DS4_CODE:
        b = bytearray.fromhex(hx)
        if addr == DS4_CFG_ADDR:
            b[0:3] = bytes(omap)
            b[3:9] = bytes(imu)
            b[12] = (1 if ps4 else 0) | (2 if lb == "off" else 0)
            b[13] = LIGHTBAR_SCALE[lb]
            b[14] = (LOW_BATTERY_MV - 3000) // 4 if low else 0
            b[15] = PS4_RATES[rate]
            if fx:
                pl = cfg["preset_leds"]
                check_presets(pl)
                b[16:16 + 320] = fx_table(pl, order)
        out.append((addr, "00" * len(b), bytes(b), f"{what}: code"))
    out.append((DS4_TRAMP[0], "00" * (len(DS4_TRAMP[1]) // 2), bytes.fromhex(DS4_TRAMP[1]),
                f"{what}: RAM trampolines"))
    t = 0x53F98
    if spi:
        out.append((SWITCH_SPI_HOOK[0], SWITCH_SPI_HOOK[1], _jal(0, 0x55560, t + 28),
                    "Switch mode: answer split stick-calibration reads"))
    if ps4 or low or fx:
        out.append((0x100089A8, "efb0cfbb", _jal(1, 0x54DA8, t + 20),
                    "ring LED hook (" + ", ".join(n for n, on in (("PS4 light bar", ps4), ("effects", fx),
                                                                   ("low-battery warning", low)) if on) + ")"))
    if not ps4:
        return out
    out += [
        (0x10008662, "456493074408", _jal(0, 0x54A62, t) + b"\x01\x00", "PS4 mode: report builder hook"),
        (0x10000900, "0947639de706", _jal(0, 0x14B00, t + 12) + b"\x01\x00", "PS4 mode: rumble/light-bar hook"),
        (0x1000A0F8, "29494a86", _jal(0, 0x1000A0F8, DS4_SYMS["get_hook"]), "PS4 mode: calibration replies"),
    ]
    out.append((DS4_HID_RECORD[0], DS4_HID_STOCK, ds4_hid_record(), "PS4 mode: Bluetooth HID record"))
    out += [(a, o, bytes.fromhex(n), "PS4 mode: device ID 054C:05C4") for a, o, n in DS4_DEVID]
    out.append((DS4_COD[0], DS4_COD[1], bytes.fromhex(DS4_COD[2]), "PS4 mode: class of device 0x002508"))
    return out

# ---------------------------------------------------------------- reading settings back
OLD_PRESET1_CODE_LEN, OLD_PRESET1_TABLE = 0x50, 0x10010E60      # 0.8.x: preset 1 only


def _imm_addi_t0(word):
    return (word >> 20) & 0xFFF


def read_settings(code, order="rgb"):
    """Settings found in firmware built by this tool (or stock). Returns (partial config, notes)."""
    c, notes = {}, []
    at = lambda a, n: bytes(code[a - BASE:a - BASE + n])
    is_ = lambda site: at(site[0], len(site[2]) // 2) == bytes.fromhex(site[2])

    def colour(b):
        if order == "grb":
            b = bytes([b[1], b[0], b[2]])
        return b.hex()

    c["palette"] = [colour(at(PALETTE_ADDR + 3 * i, 3)) for i in range(8)]
    notes.append("preset colours")

    pl = preset_defaults()
    pl["leds"] = [[p] * 4 for p in c["palette"]]
    if is_(PERLED_HOOK):
        code_now = at(PERLED_CODE_ADDR, len(PERLED_CODE) // 2)
        if code_now in (bytes.fromhex(PERLED_CODE), bytes.fromhex(PERLED_CODE_V1)):
            mask = at(PERLED_MASK_ADDR, 1)[0]
            for k in range(8):
                if mask >> k & 1:
                    pl["enabled"][k] = True
                    pl["leds"][k] = [colour(at(PERLED_TABLE_ADDR + 12 * k + 3 * l, 3)) for l in range(4)]
        else:                                                    # 0.8.x layout: preset 1 only
            pl["enabled"][0] = True
            pl["leds"][0] = [colour(at(OLD_PRESET1_TABLE + 3 * l, 3)) for l in range(4)]
        notes.append("preset LEDs (" + ", ".join(str(k + 1) for k in range(8) if pl["enabled"][k]) + ")")
        if code_now == bytes.fromhex(PERLED_CODE):            # 1.8.0+: effects in the FX block
            fxb = at(FX_ADDR, 320)
            for k in range(8):
                e, fl, per = fxb[4 * k], fxb[4 * k + 1], int.from_bytes(fxb[4 * k + 2:4 * k + 4], "little")
                ex = fxb[32 + 36 * k:32 + 36 * (k + 1)]
                pl["extra"][k] = [[colour(ex[9 * l + 3 * i:9 * l + 3 * i + 3]) for i in range(3)] for l in range(4)]
                pl["count"][k] = (fl & 3) + 1
                pl["smooth"][k] = bool(fl & 4)
                if e < len(FX_EFFECTS) and pl["enabled"][k]:
                    name = FX_EFFECTS[e]
                    pl["effect"][k] = name
                    periods = FX_PERIODS[name]
                    pl["speed"][k] = FX_SPEEDS[min(range(5), key=lambda i: abs(periods[i] - per))]
            if any(e != "static" for e in pl["effect"]):
                notes.append("ring effects")
    c["preset_leds"] = pl

    if is_(RING_HOOK) and at(RING_CODE_ADDR, len(RING_CODE) // 2) == bytes.fromhex(RING_CODE):
        cfg = at(RING_CFG_ADDR, 39)
        shifts = {v: k for k, v in BLINK_SHIFT.items()}
        rp = {"enabled": True}
        for i, prof in enumerate(PROFILES):
            rp[prof] = [colour(cfg[12 * i + 3 * l:12 * i + 3 * l + 3]) for l in range(4)]
        rp["pairing_blink"] = shifts.get(cfg[36], "fast")
        rp["reconnect_blink"] = shifts.get(cfg[37], "slow")
        rp["while_connected"], rp["on_usb"] = bool(cfg[38] & 1), bool(cfg[38] & 2)
        c["ring_profiles"] = rp
        notes.append("profile colours")
    elif is_(RING_HOOK):
        notes.append("profile colours from an older build not read (set them again)")

    if is_(MODE_HOOK):
        by_bits = {(b[2], b[3]): b[0] for b in BUTTONS}
        values = {v: k for k, v in MODE_VALUES.items()}
        buttons, a = {}, MODE_TABLE_ADDR
        while True:
            byte, bit, mode = at(a, 3)
            if not bit:
                break
            if (byte, bit) in by_bits and mode in values:
                buttons[by_bits[(byte, bit)]] = values[mode]
            a += 3
        w = int.from_bytes(at(MODE_NONE_SITE[0], 2), "little")
        none = ((w >> 2) & 0x1F) | ((w >> 7) & 0x20)
        c["power_on"] = {"none": values.get(none, "switch"), "buttons": buttons}
        notes.append("power-on buttons")
    elif at(OLD_XINPUT_SITE[0], 4) != bytes.fromhex(OLD_XINPUT_SITE[1]):
        c["power_on"] = {"none": "xbox", "buttons": dict(STOCK_POWER_ON["buttons"])}
        notes.append("power-on buttons (older build: no button = Xbox)")
    else:
        c["power_on"] = json.loads(json.dumps(STOCK_POWER_ON))

    c["battery_meter"] = is_(METER_HOOK)
    if c["battery_meter"]:
        h = at(METER_CODE[0], len(METER_CODE[2]) // 2).hex()
        levels = []
        for slot in METER_LEVEL_SLOTS:
            i = METER_CODE[2].index(slot)
            levels.append(_imm_addi_t0(int.from_bytes(bytes.fromhex(h[i:i + 8]), "little")))
        c["battery_levels"] = levels
        notes.append("battery meter")

    if is_(NAME_CODE):
        g = at(GENERIC_NAME_ADDR, GENERIC_NAME_MAX + 1).split(b"\0")[0].decode("ascii", "replace")
        x = at(XBOX_NAME_ADDR, XBOX_NAME_MAX + 1).split(b"\0")[0].decode("ascii", "replace")
        c["names"] = {"enabled": True, "xbox": x, "generic": g}
        notes.append("Bluetooth names")
    c["charger_nyxi"] = is_(CHARGER)
    c["turbo_off"] = all(is_(t) for t in TURBO_OFF)
    c["motion_fast"] = all(is_(t) for t in MOTION_FAST)
    c["xbox_rumble_fix"] = all(is_(t) for t in XBOX_RUMBLE_FIX)
    c["mode_switch"] = at(MODE_SWITCH_SWAP[0], 4) != bytes.fromhex(MODE_SWITCH_SWAP[1])
    if c["mode_switch"]:
        notes.append("mode switch without pairing")
    c["ds4"] = at(0x1000A0F8, 4) != bytes.fromhex("29494a86")
    shared = at(0x100089A8, 4) != bytes.fromhex("efb0cfbb")
    c["low_battery"] = shared and at(DS4_CFG_ADDR + 14, 1)[0] != 0
    if c["ds4"]:
        c["ds4_imu"] = list(at(DS4_CFG_ADDR + 3, 6))
        fl, sc = at(DS4_CFG_ADDR + 12, 2)
        c["ps4_rate"] = 100 if at(DS4_CFG_ADDR + 15, 1)[0] == 2 else 200
        c["ps4_lightbar"] = "off" if fl & 2 else {255: "full", 128: "half", 64: "quarter"}.get(sc, "follow")
        notes.append("PS4 mode")
    if c["low_battery"]:
        notes.append("low-battery warning")
    c["idle_off"] = "stock"
    if is_(IDLE_HOOK):
        v = int.from_bytes(at(IDLE_ADDR + len(IDLE_CODE) // 2, 4), "little")
        c["idle_off"] = next((k for k, t in IDLE_CHOICES.items() if t == v), "stock")
        notes.append("idle power-off")
    if c["turbo_off"]:
        notes.append("rapid-fire off")
    return c, notes
