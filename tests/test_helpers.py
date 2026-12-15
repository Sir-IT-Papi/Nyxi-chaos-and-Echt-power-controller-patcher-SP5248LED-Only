"""Fault-injection tests for the USB helpers: no controller needed."""
import errno
import importlib.util
import io
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from unittest import mock

HELPERS = os.path.join(os.path.dirname(__file__), "..", "nyxitool", "helpers")


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HELPERS, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(sys.platform.startswith("linux"), "helpers are Linux-only")
class RecoveryLoader(unittest.TestCase):
    """bt_flash: retries, sector rewrite, stable reads, write order, safe saves."""

    def setUp(self):
        self.BT = load("bt_flash")
        self.BT.time.sleep = lambda s: None

    def fake_dev(self, fail_plan):
        """A Dev whose _cmd works on a 64 KB fake flash; fail_plan(op, n) may raise or corrupt."""
        BT = self.BT
        flash = bytearray(b"\xff" * 0x10000)
        calls = []

        class D(BT.Dev):
            def __init__(self):
                self.node = "/dev/null"

            def _cmd(self, op, arg1, arg2, arg3, recv, send, timeout_ms):
                calls.append(op)
                hook = fail_plan(op, calls.count(op))
                if isinstance(hook, Exception):
                    raise hook
                if op == 0x03:
                    flash[arg1:arg1 + 0x1000] = b"\xff" * 0x1000
                elif op == 0x02:
                    for i, b in enumerate(send if hook != "drop" else send[:100]):
                        flash[arg1 + i] &= b
                elif op == 0x01:
                    return bytes(flash[arg1:arg1 + arg3]) if hook != "noise" else bytes(arg3)
        return D(), flash, calls

    def test_read_retried_after_usb_hiccup(self):
        BT = self.BT
        dev, flash, calls = self.fake_dev(lambda op, n: BT.Failed("timed out") if op == 1 and n == 1 else None)
        flash[0:4] = b"abcd"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(dev.cmd(0x01, arg1=0, arg3=4, recv=4), b"abcd")
        self.assertEqual(calls, [1, 1])

    def test_unplug_is_not_retried(self):
        BT = self.BT
        dev, _, calls = self.fake_dev(lambda op, n: BT.Gone("gone"))
        with self.assertRaises(BT.Gone):
            dev.cmd(0x01, arg1=0, arg3=4, recv=4)
        self.assertEqual(calls, [1])

    def test_setup_commands_not_retried(self):
        BT = self.BT
        dev, _, calls = self.fake_dev(lambda op, n: BT.Failed("x"))
        with self.assertRaises(BT.Failed):
            dev.cmd(0x58, arg1=0)
        self.assertEqual(calls, [0x58])

    def test_sector_rewritten_when_verify_fails(self):
        dev, flash, calls = self.fake_dev(lambda op, n: "drop" if op == 2 and n == 1 else None)
        data = bytes(range(256)) * 16
        with redirect_stdout(io.StringIO()):
            self.assertTrue(self.BT.write_sector(dev, 0x2000, data))
        self.assertEqual(bytes(flash[0x2000:0x3000]), data)
        self.assertEqual(calls.count(3), 2)                       # erased and written again

    def test_sector_gives_up(self):
        dev, _, _ = self.fake_dev(lambda op, n: "drop" if op == 2 else None)
        with redirect_stdout(io.StringIO()):
            self.assertFalse(self.BT.write_sector(dev, 0x2000, bytes(0x1000)))

    def test_read_stable(self):
        dev, flash, _ = self.fake_dev(lambda op, n: "noise" if op == 1 and n == 1 else None)
        flash[:0x1000] = b"\x5a" * 0x1000
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.BT.read_stable(dev, 0, 0x1000), b"\x5a" * 0x1000)
        dev, _, _ = self.fake_dev(lambda op, n: "noise" if op == 1 and n % 2 else None)
        with redirect_stdout(io.StringIO()), self.assertRaises(self.BT.Failed):
            self.BT.read_stable(dev, 0, 0x1000)

    def test_startup_slots_written_last(self):
        self.assertEqual(self.BT.write_order([0x1000, 0x80000, 0, 0x3000]), [0x3000, 0x80000, 0, 0x1000])

    def test_save_file_keeps_old_copy_on_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "backup.bin")
            Path(p).write_bytes(b"old")
            with mock.patch.object(self.BT.os, "fsync", side_effect=OSError(errno.ENOSPC, "disk full")):
                with self.assertRaises(OSError):
                    self.BT.save_file(p, b"new")
            self.assertEqual(Path(p).read_bytes(), b"old")
            self.BT.save_file(p, b"new")
            self.assertEqual(Path(p).read_bytes(), b"new")
            self.assertEqual(os.listdir(d), ["backup.bin"])

    def test_crc_matches_reference(self):
        def slow(data, c=0xFFFF):
            for b in data:
                c ^= b << 8
                for _ in range(8):
                    c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
            return c
        data = os.urandom(3000)
        self.assertEqual(self.BT.crc16(data), slow(data))
        self.assertEqual(self.BT.crc16(data, 7), slow(data, 7))


@unittest.skipUnless(sys.platform.startswith("linux"), "helpers are Linux-only")
class Updater(unittest.TestCase):
    """gamepad_updater: a cut-off at the very end is the normal restart; earlier it is a clean stop."""

    def setUp(self):
        self.GU = load("gamepad_updater")
        self.pkg = self.GU.Package(bytes(0x200 * 5), b"", 100, "test")

    def dev(self, fail_at):
        GU = self.GU

        class D:
            n = 0

            def write_block(self, blk):
                D.n += 1
                if D.n == fail_at:
                    raise GU.ScsiError("ioctl failed: No such device or address")

            def status(self):
                return bytes(20)

            def close(self):
                pass
        return D()

    def run_flash(self, fail_at):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(self.GU.os.path, "exists", return_value=True):
            self.GU.flash(self.dev(fail_at), "/dev/sdz", self.pkg, True)
        return out.getvalue()

    def test_last_block_cut_off_is_normal(self):
        self.assertIn("restarted to apply the update", self.run_flash(5))

    def test_middle_block_failure_stops(self):
        with self.assertRaises(SystemExit):
            self.run_flash(3)

    def test_busy_drive_is_freed(self):
        GU = self.GU
        tries = []

        def opener(node, exclusive=False):
            tries.append(exclusive)
            if len(tries) < 2:
                raise OSError(errno.EBUSY, "busy")
            return "dev"
        with mock.patch.object(GU, "Device", side_effect=opener), mock.patch.object(GU, "unmount") as um, \
                mock.patch.object(GU.time, "sleep"), redirect_stdout(io.StringIO()):
            self.assertEqual(GU.open_exclusive("/dev/sdz"), "dev")
        self.assertEqual(tries, [True, True])
        um.assert_called_once_with("/dev/sdz")


class Runner(unittest.TestCase):
    def test_private_helper_folder(self):
        from nyxitool import runner
        d = runner.helper_dir()
        try:
            self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
            self.assertEqual(sorted(os.listdir(d)), sorted(runner.HELPERS.values()))
        finally:
            import shutil
            shutil.rmtree(d)
        self.assertNotEqual(runner.helper_dir.__doc__, None)


if __name__ == "__main__":
    unittest.main()
