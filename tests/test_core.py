"""Self-tests. The firmware itself is not in this repo: tests that need it run only when
NYXI_UPDATER points at the official ECHTPower 1.05 updater (.exe)."""
import hashlib
import os
import unittest
from pathlib import Path

from nyxitool import features as F, fw


class Basics(unittest.TestCase):
    def test_crc16(self):
        self.assertEqual(fw.crc16(b"123456789"), 0x29B1)          # CRC-16/CCITT-FALSE check value

    def test_cipher_roundtrip(self):
        data = bytes(range(256)) * 2
        self.assertEqual(fw.lfsr(fw.lfsr(data, 0x12345678), 0x12345678), data)

    def test_c_li(self):
        self.assertEqual(F.c_li_a4(6).hex(), "1947")
        self.assertEqual(F.c_li_a4(1).hex(), "0547")
        self.assertEqual(F.c_li_a4(2).hex(), "0947")

    def test_colors(self):
        self.assertEqual(F.color_bytes("8000ff", "rgb"), bytes([0x80, 0, 0xFF]))
        self.assertEqual(F.color_bytes("#8000ff", "grb"), bytes([0, 0x80, 0xFF]))
        with self.assertRaises(fw.FirmwareError):
            F.color_bytes("12345", "rgb")

    def test_version(self):
        self.assertEqual(F.parse_version("1.12"), (1, 12))
        for bad in ("1", "1.100", "0.50", "x.y"):
            with self.assertRaises(fw.FirmwareError):
                F.parse_version(bad)

    def test_refuses_unknown_code(self):
        with self.assertRaises(fw.FirmwareError):
            F.apply(bytes(325120), F.default_config())


class Battery(unittest.TestCase):
    def test_meter_levels(self):
        self.assertEqual(F.meter_code(F.METER_LEVELS_STOCK), F.METER_CODE[2])
        h = F.meter_code((66, 58, 48))
        self.assertIn(F.addi_t0(66), h)
        self.assertEqual(len(h), len(F.METER_CODE[2]))
        with self.assertRaises(fw.FirmwareError):
            F.meter_code((50, 60, 70))


UPDATER = os.environ.get("NYXI_UPDATER")


@unittest.skipUnless(UPDATER and os.path.exists(UPDATER), "set NYXI_UPDATER to the official updater .exe")
class WithFirmware(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = fw.load(UPDATER)
        cls.code = fw.code_of(cls.src)

    def test_identify(self):
        self.assertEqual(fw.identify(self.code), "ECHTPower 1.05")

    def test_stock_rebuild_is_identical(self):
        off = F.default_config("ech")
        off.update(battery_meter=False, charger_nyxi=False, xbox_rumble_fix=False,
                   _stock_switch=True, version="1.05")
        off["ring_profiles"]["enabled"] = False
        off["power_on"] = {"none": "switch", "buttons": {"x": "xbox", "y": "generic"}}
        code, ver, model, _ = F.apply(self.code, off)
        self.assertEqual(code, self.code)
        pkg = fw.rebuild(self.src, code, model, ver)
        self.assertEqual(bytes(pkg.data), bytes(self.src.data))

    def test_default_build(self):
        code, ver, model, changes = F.apply(self.code, F.default_config())
        pkg = fw.rebuild(self.src, code, model, ver)
        self.assertTrue(all(ok for ok, _ in fw.verify(pkg)))
        self.assertEqual(fw.code_of(pkg), code)
        self.assertEqual(len(changes), 42)
        at = lambda a, n: bytes(code[a - F.BASE:a - F.BASE + n])
        for addr, _old, new in (F.SWITCH_LAYOUT, F.SWITCH_FACTORY_CAL):        # stock in every build
            self.assertEqual(at(addr, len(new) // 2), bytes.fromhex(new))
        self.assertNotEqual(at(*F.SWITCH_SPI_HOOK[:1], 4), bytes.fromhex(F.SWITCH_SPI_HOOK[1]))
        self.assertEqual(at(0x100089A8, 4), bytes.fromhex("efb0cfbb"))      # no ring hook without a use

    def test_mode_table(self):
        cfg = F.default_config()
        cfg["power_on"] = {"none": "generic", "buttons": {"a": "switch", "y": "switch", "b": "xbox"}}
        code, *_ = F.apply(self.code, cfg)
        o = F.MODE_TABLE_ADDR - F.BASE
        # priority order follows BUTTONS (Y before A before B), mode bytes 6 / 6 / 2
        self.assertEqual(code[o:o + 12], bytes([0, 0x10, 6, 0, 0x01, 6, 0, 0x02, 2, 0, 0, 0]))
        o = F.MODE_NONE_SITE[0] - F.BASE
        self.assertEqual(code[o:o + 2], F.c_li_a4(1))

    def test_trampolines_fit(self):
        a, h = F.DS4_TRAMP
        self.assertLessEqual(a + len(h) // 2, 0x10007C00)      # RAM copy starts at 0x10007C00
        self.assertGreaterEqual(a, F.METER_CODE[0] + len(F.METER_CODE[2]) // 2)
        o = a - F.BASE
        self.assertEqual(self.code[o:o + len(h) // 2], bytes(len(h) // 2))

    def test_regions_free_in_stock(self):
        for addr, n in F.DS4_HOLES + [(F.PERLED_CODE_ADDR, F.PERLED_SPACE)]:
            o = addr - F.BASE
            self.assertEqual(self.code[o:o + n], bytes(n), hex(addr))
        spans = sorted(F.DS4_HOLES)
        for (a, n), (b, _) in zip(spans, spans[1:]):
            self.assertLessEqual(a + n, b, "regions overlap")
        for addr, n in F.DS4_HOLES:                             # clear of every other code the app writes
            for other, m in ((F.METER_CODE[0], 120), (F.IDLE_ADDR, 24), (F.PERLED_CODE_ADDR, F.PERLED_SPACE),
                             (F.RING_CODE_ADDR, len(F.RING_CODE) // 2), (F.MODE_CODE_ADDR, 0x90),
                             (F.DS4_TRAMP[0], len(F.DS4_TRAMP[1]) // 2)):
                self.assertTrue(addr + n <= other or other + m <= addr, (hex(addr), hex(other)))

    def test_own_startup(self):
        from nyxitool import startup
        self.assertEqual(hashlib.sha256(startup.CODE).hexdigest(), startup.SHA256)
        cfg = F.default_config()
        code, ver, model, _ = F.apply(self.code, cfg, log=lambda *a: None)
        a = fw.rebuild(self.src, code, model, ver)
        b = fw.rebuild(self.src, code, model, ver, own_startup=True)
        self.assertTrue(all(ok for ok, _ in fw.verify(b)))
        _, _, _, boot = fw.regions(b.data)
        self.assertTrue(startup.rom_accepts(bytes(b.data[boot:boot + 0x1000])))
        self.assertEqual(a.data[boot + 0x40:boot + 0x400], b.data[boot + 0x40:boot + 0x400])
        self.assertEqual(a.data[0x200:boot - 0x200], b.data[0x200:boot - 0x200])   # firmware itself unchanged

    def test_preset_leds_and_undo(self):
        cfg = F.default_config()
        cfg["preset_leds"]["enabled"][0] = cfg["preset_leds"]["enabled"][5] = True
        cfg["preset_leds"]["leds"][0] = ["ff0000", "0000ff", "ff0000", "0000ff"]
        cfg["turbo_recovery"] = True
        code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
        self.assertTrue(any("per-LED presets: 1, 6" in what for _, _, what in ch))
        back, undone = F.to_stock(code)
        self.assertTrue(undone)
        self.assertEqual(back, self.code)

    def test_turbo_off(self):
        cfg = F.default_config()
        cfg["turbo_off"] = True
        code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
        for a, old, new in F.TURBO_OFF:
            self.assertEqual(self.code[a - F.BASE:a - F.BASE + 4], bytes.fromhex(old))
            self.assertEqual(code[a - F.BASE:a - F.BASE + 4], bytes.fromhex(new))
        self.assertTrue(F.read_settings(code)[0]["turbo_off"])
        self.assertFalse(F.read_settings(F.apply(self.code, F.default_config(), log=lambda *a: None)[0])[0]["turbo_off"])
        back, undone = F.to_stock(code)
        self.assertTrue(undone)
        self.assertEqual(back, self.code)
        pkg = fw.rebuild(self.src, code, model, ver, own_startup=True)
        self.assertTrue(all(ok for ok, _ in fw.verify(pkg)))

    def test_new_options(self):
        for opts in ({"motion_fast": True, "idle_off": "30"},
                     {"motion_fast": False, "idle_off": "never"},
                     {"motion_fast": False, "idle_off": "stock"}):
            cfg = F.default_config()
            cfg.update(opts)
            code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
            got = F.read_settings(code)[0]
            for k, v in opts.items():
                self.assertEqual(got[k], v, k)
            back, undone = F.to_stock(code)
            self.assertEqual(back, self.code)
            pkg = fw.rebuild(self.src, code, model, ver, own_startup=True, stamp=2)
            self.assertTrue(all(ok for ok, _ in fw.verify(pkg)))
        bad = F.default_config()
        bad["idle_off"] = "7"
        with self.assertRaises(fw.FirmwareError):
            F.apply(self.code, bad, log=lambda *a: None)

    def test_ds4_mode(self):
        import struct
        for names, order in (({"enabled": False, "xbox": "", "generic": ""}, "rgb"),
                             ({"enabled": True, "xbox": "My Pad", "generic": "Chaos G"}, "grb")):
            cfg = F.default_config()
            cfg.update(ds4=True, names=names, color_order=order)
            code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
            got = F.read_settings(code)[0]
            self.assertTrue(got["ds4"])
            self.assertEqual(got["ds4_imu"], F.DS4_IMU_DEFAULT)
            at = lambda a, n: bytes(code[a - F.BASE:a - F.BASE + n])
            self.assertEqual(at(0x1004BC0A, 2) + at(0x1004BC10, 2), bytes.fromhex("054c05c4"))
            self.assertEqual(at(F.DS4_CFG_ADDR, 3), bytes([0, 1, 2] if order == "rgb" else [1, 0, 2]))
            self.assertEqual(at(F.GENERIC_NAME_ADDR, 20), b"Wireless Controller\0")
            if names["enabled"]:
                self.assertEqual(got["names"]["xbox"], "My Pad")
            rec = F.ds4_hid_record()
            self.assertEqual(rec[0], 0x36)
            n = struct.unpack(">H", rec[1:3])[0] + 3
            self.assertTrue(n <= len(rec) and not any(rec[n:]))
            self.assertIn(F.DS4_DESCRIPTOR, rec)
            back, undone = F.to_stock(code)
            if not names["enabled"]:
                self.assertEqual(back, self.code)
            pkg = fw.rebuild(self.src, code, model, ver, own_startup=True, stamp=2)
            self.assertTrue(all(ok for ok, _ in fw.verify(pkg)))
        bad = F.default_config()
        bad.update(ds4=True, ds4_imu=[0, 1, 2, 3, 4, 7])
        with self.assertRaises(fw.FirmwareError):
            F.apply(self.code, bad, log=lambda *a: None)

    def test_low_battery_and_lightbar(self):
        for opts in ({"low_battery": True}, {"low_battery": True, "ds4": True, "ps4_lightbar": "half"},
                     {"ds4": True, "ps4_lightbar": "off"}, {"xbox_rumble_fix": False}):
            cfg = F.default_config()
            cfg.update(opts)
            code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
            got = F.read_settings(code)[0]
            for k, v in opts.items():
                self.assertEqual(got[k], v, k)
            if not opts.get("ds4"):
                self.assertFalse(got["ds4"])       # warning alone leaves Generic mode alone
                self.assertEqual(bytes(code[0x1004BC0A - F.BASE:0x1004BC0C - F.BASE]), bytes.fromhex("1949"))
            back, undone = F.to_stock(code)
            self.assertEqual(back, self.code)
            pkg = fw.rebuild(self.src, code, model, ver, own_startup=True, stamp=2)
            self.assertTrue(all(ok for ok, _ in fw.verify(pkg)))
        bad = F.default_config()
        bad.update(ds4=True, ps4_lightbar="dim")
        with self.assertRaises(fw.FirmwareError):
            F.apply(self.code, bad, log=lambda *a: None)

    def test_retired_and_rate(self):
        old = F.default_config()
        old.update(xbox_battery=True, switch_layout=False, switch_cal_fix=False)   # a 1.7 settings file
        code, *_ = F.apply(self.code, old, log=lambda *a: None)
        at = lambda a, n: bytes(code[a - F.BASE:a - F.BASE + n])
        self.assertEqual(at(F.XBOX_BATTERY_HOOK[0], 4), bytes.fromhex(F.XBOX_BATTERY_HOOK[1]))   # retired
        self.assertEqual(at(F.SWITCH_LAYOUT[0], 8), bytes.fromhex(F.SWITCH_LAYOUT[2]))          # always on
        cfg = F.default_config()
        cfg.update(ds4=True, ps4_rate=100)
        code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
        self.assertEqual(F.read_settings(code)[0]["ps4_rate"], 100)
        self.assertEqual(F.to_stock(code)[0], self.code)
        bad = F.default_config()
        bad.update(ds4=True, ps4_rate=150)
        with self.assertRaises(fw.FirmwareError):
            F.apply(self.code, bad, log=lambda *a: None)

    def test_effects(self):
        import random
        rnd = random.Random(3)
        hexc = lambda: "%06x" % rnd.randrange(1 << 24)
        for order in ("rgb", "grb"):
            for round_ in range(4):
                cfg = F.default_config()
                cfg["color_order"] = order
                cfg["low_battery"] = round_ == 1
                cfg["ds4"] = round_ == 2
                pl = cfg["preset_leds"]
                for k in range(8):
                    pl["enabled"][k] = rnd.random() < 0.8
                    pl["effect"][k] = rnd.choice(F.FX_EFFECTS) if pl["enabled"][k] else "static"
                    pl["speed"][k] = rnd.choice(F.FX_SPEEDS)
                    pl["smooth"][k] = rnd.random() < 0.5
                    pl["count"][k] = rnd.randint(1, 4)
                    pl["leds"][k] = [hexc() for _ in range(4)]
                    pl["extra"][k] = [[hexc() for _ in range(3)] for _ in range(4)]
                pl["enabled"][0], pl["effect"][0] = True, "puke"            # at least one effect
                code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
                got = F.read_settings(code, order)[0]["preset_leds"]
                for k in range(8):
                    if pl["enabled"][k]:
                        for key in ("effect", "speed", "smooth", "count", "leds", "extra"):
                            if key == "speed" and pl["effect"][k] == "static":
                                continue                                    # static has no speed
                            self.assertEqual(got[key][k], pl[key][k], (order, k, key))
                    else:
                        self.assertEqual(got["effect"][k], "static")
                self.assertEqual(got["enabled"], pl["enabled"])
                at = lambda a, n: bytes(code[a - F.BASE:a - F.BASE + n])
                self.assertNotEqual(at(0x100089A8, 4), bytes.fromhex("efb0cfbb"))   # ring hook in
                self.assertEqual(F.to_stock(code)[0], self.code)
                pkg = fw.rebuild(self.src, code, model, ver, own_startup=True, stamp=2)
                self.assertTrue(all(ok for ok, _ in fw.verify(pkg)))
        # a 0.9-1.7 build (old preset routine, no effects block) still reads, without effects
        cfg = F.default_config()
        cfg["preset_leds"]["enabled"][3] = True
        cfg["preset_leds"]["effect"][3] = "fire"
        code = bytearray(F.apply(self.code, cfg, log=lambda *a: None)[0])
        o = F.PERLED_CODE_ADDR - F.BASE
        code[o:o + len(F.PERLED_CODE) // 2] = bytes.fromhex(F.PERLED_CODE_V1)
        got = F.read_settings(bytes(code))[0]["preset_leds"]
        self.assertTrue(got["enabled"][3])
        self.assertEqual(got["effect"], ["static"] * 8)
        # bad values are refused with a clear error
        for key, val in (("effect", "lava"), ("speed", "warp"), ("count", 5)):
            bad = F.default_config()
            bad["preset_leds"]["enabled"][0] = True
            bad["preset_leds"][key][0] = val
            with self.assertRaises(fw.FirmwareError):
                F.apply(self.code, bad, log=lambda *a: None)

    def test_mode_switch(self):
        cfg = F.default_config()
        cfg["mode_switch"] = True
        code, ver, model, ch = F.apply(self.code, cfg, log=lambda *a: None)
        at = lambda a, n: bytes(code[a - F.BASE:a - F.BASE + n])
        for addr, old, new, _why in F.mode_switch_patches():
            self.assertEqual(at(addr, len(new)), new)
        self.assertTrue(F.read_settings(code)[0]["mode_switch"])
        self.assertEqual(F.to_stock(code)[0], self.code)
        pkg = fw.rebuild(self.src, code, model, ver, own_startup=True, stamp=2)
        self.assertTrue(all(ok for ok, _ in fw.verify(pkg)))
        off = F.apply(self.code, F.default_config(), log=lambda *a: None)[0]
        self.assertFalse(F.read_settings(off)[0]["mode_switch"])
        self.assertEqual(F._beq(14, 15, 0x10016446, 0x10016462), bytes.fromhex("630ef700"))   # stock encoding

    def test_old_settings_file(self):
        old = {"preset_leds": {"enabled": [True] + [False] * 7, "leds": [["ff0000"] * 4] * 8},
               "xbox_battery": True, "switch_layout": True}
        cfg = F.merge(F.default_config(), old)
        F.normalize(cfg)
        self.assertNotIn("xbox_battery", cfg)
        self.assertEqual(cfg["preset_leds"]["effect"], ["static"] * 8)
        F.apply(self.code, cfg, log=lambda *a: None)

    def test_read_settings_back(self):
        cfg = F.default_config()
        cfg["power_on"] = {"none": "xbox", "buttons": {"y": "switch", "x": "xbox", "a": "generic"}}
        cfg["preset_leds"]["enabled"][2] = True
        cfg["preset_leds"]["leds"][2] = ["ff0000", "0000ff", "ff0000", "0000ff"]
        cfg["battery_levels"] = [66, 58, 48]
        cfg["names"] = {"enabled": True, "xbox": "My Pad", "generic": "Chaos G"}
        code, _, _, _ = F.apply(self.code, cfg, log=lambda *a: None)
        got, _ = F.read_settings(code)
        for k in ("palette", "ring_profiles", "power_on", "battery_levels", "names"):
            self.assertEqual(got[k], cfg[k], k)
        self.assertEqual(got["preset_leds"]["leds"][2], cfg["preset_leds"]["leds"][2])

    def test_build_stamp(self):
        code, ver, model, _ = F.apply(self.code, F.default_config(), log=lambda *a: None)
        a = fw.rebuild(self.src, code, model, ver, stamp=1)
        b = fw.rebuild(self.src, code, model, ver, stamp=2)
        self.assertTrue(all(ok for ok, _ in fw.verify(b)))
        _, _, _, boot = fw.regions(a.data)
        self.assertNotEqual(a.data[boot:boot + 0x200], b.data[boot:boot + 0x200])   # never "same firmware"
        self.assertEqual(fw.code_of(a), fw.code_of(b))

    def test_helper_has_same_startup(self):
        import importlib.util, os
        from nyxitool import startup
        path = os.path.join(os.path.dirname(__file__), "..", "nyxitool", "helpers", "recovery_mode.py")
        spec = importlib.util.spec_from_file_location("recovery_mode", path)
        rm = importlib.util.module_from_spec(spec); spec.loader.exec_module(rm)
        self.assertEqual(rm.STARTUP, startup.CODE)

    def test_no_double_patch(self):
        code, *_ = F.apply(self.code, F.default_config())
        with self.assertRaises(fw.FirmwareError):
            F.apply(code, F.default_config())


class Recovery(unittest.TestCase):
    def test_trigger_package(self):
        import importlib.util, os
        path = os.path.join(os.path.dirname(__file__), "..", "nyxitool", "helpers", "recovery_mode.py")
        spec = importlib.util.spec_from_file_location("recovery_mode", path)
        rm = importlib.util.module_from_spec(spec); spec.loader.exec_module(rm)
        for model, name in rm.MODELS.items():
            pkg = rm.trigger_package(model)
            self.assertEqual(hashlib.sha256(pkg).hexdigest(), rm.EXPECTED[name])
            self.assertTrue(rm.rom_accepts(pkg[-0x1000:]))
            self.assertEqual(len(pkg), 0x2400)

    def test_old_preset1_setting(self):
        cfg = F.default_config()
        cfg.pop("preset_leds")
        cfg["preset1_leds"] = {"enabled": True, "leds": ["ff0000", "0000ff", "ff0000", "0000ff"]}
        cfg = F.normalize(cfg)
        self.assertEqual(cfg["preset_leds"]["enabled"][0], True)
        self.assertEqual(cfg["preset_leds"]["leds"][0][1], "0000ff")

    def test_slot_templates_match_helper(self):
        import importlib.util, os
        from nyxitool import startup
        path = os.path.join(os.path.dirname(__file__), "..", "nyxitool", "helpers", "recovery_mode.py")
        spec = importlib.util.spec_from_file_location("recovery_mode", path)
        rm = importlib.util.module_from_spec(spec); spec.loader.exec_module(rm)
        self.assertEqual((rm.T_82, rm.T_DOWN, rm.T_INFO, rm.STUB), (startup.T_82, startup.T_DOWN, startup.T_INFO, startup.STUB))
        self.assertTrue(startup.is_stub(rm.make_slot(rm.STUB, bytes(0x3C0))))
        self.assertFalse(startup.is_stub(startup.make_slot(bytes(0x3C0))))

    def test_devices(self):
        import tempfile, os
        from nyxitool import devices
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(devices.mode(d)[0], devices.NONE)
            os.makedirs(d + "/block/sdb/device")
            Path(d + "/block/sdb/device/vendor").write_text("Generic \n")
            Path(d + "/block/sdb/device/model").write_text("Bootloader      \n")
            self.assertEqual(devices.mode(d)[0], devices.RECOVERY)


if __name__ == "__main__":
    unittest.main()
