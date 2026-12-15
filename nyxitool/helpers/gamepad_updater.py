#!/usr/bin/env python3
"""
gamepad-updater.py - Linux replacement for the ZhiXu "Gamepad Updater" (UsbUpdateAppX.exe)
used by the NYXI / SP5248LED controller (Bluetrum chip).

Talks to the controller the same way the Windows tool does: in upgrade mode the
controller appears as a USB storage device ("Gamepad" / "Updater" / "1.00") and
accepts three vendor SCSI commands:
    0xF1  read device info  (20 bytes: 16-byte model ID + 2-byte version)
    0xF0  write one 512-byte block of the firmware package
    0xF2  read status       (20 bytes, first byte 0 = OK, otherwise error code)

The firmware package is taken from an updater .exe (stock or patched) or a raw
package .bin. Nothing is written unless every check passes and you confirm.

Usage:
    sudo python3 gamepad-updater.py info                      # read-only: show the controller
    sudo python3 gamepad-updater.py check  <updater.exe>      # all checks, writes nothing
    sudo python3 gamepad-updater.py flash  <updater.exe>      # checks, confirm, then flash

Standard library only. Needs root (or membership of the 'disk' group).
"""

import argparse, ctypes, errno, fcntl, glob, hashlib, os, struct, subprocess, sys, time

# --------------------------------------------------------------------------
# Constants from the Windows updater
# --------------------------------------------------------------------------
INQ_VENDOR, INQ_MODEL, INQ_REV = "Gamepad", "Updater", "1.00"   # "Gamepad Updater         1.00"
SYSFS = os.environ.get("SYSFS", "/sys")      # test hook: point at a fake sysfs tree
# USB IDs the controller uses after a normal start, by mode
GAMEPAD_IDS = {("045e", "028e"): "Xbox / XInput mode",
               ("057e", "2009"): "Switch Pro Controller mode",
               ("0079", "181c"): "generic (DInput) mode"}
REBOOT_WAIT = 30                              # seconds to watch USB after the last block
BLOCK = 0x200
CMD_WRITE, CMD_INFO, CMD_STATUS = 0xF0, 0xF1, 0xF2
REPLY_LEN = 0x14
SCSI_TIMEOUT_MS = 5000
RETRIES = 10                       # the Windows DLL retries 10 times, 20 ms apart

def vstr(v):                       # version as the Windows tool prints it: ver:%d.%2.2d
    return f"{v // 100}.{v % 100:02d}"

# --------------------------------------------------------------------------
# Output helpers
# --------------------------------------------------------------------------
def step(msg):  print(f"\n== {msg}")
def ok(msg):    print(f"   [ OK ] {msg}")
def info(msg):  print(f"   [info] {msg}")
def warn(msg):  print(f"   [WARN] {msg}")
def fail(msg, code=1):
    print(f"   [FAIL] {msg}")
    sys.exit(code)

# --------------------------------------------------------------------------
# Bluetrum CRC16 / LFSR cipher (used only to VERIFY the package before sending)
# --------------------------------------------------------------------------
def _crc16_table():
    t = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) if c & 0x8000 else (c << 1)
        t.append(c & 0xFFFF)
    return t
_CRC = _crc16_table()

def crc16(data, init=0xFFFF):
    c = init & 0xFFFF
    for b in data:
        c = ((c << 8) & 0xFFFF) ^ _CRC[((c >> 8) ^ b) & 0xFF]
    return c

_LFSR = []
for _i in range(256):
    _r = _i
    for _ in range(8):
        _r = (_r >> 1) ^ (0xA3000000 if _r & 1 else 0)
    _LFSR.append(_r)

def lfsr(data, key):
    out = bytearray(data)
    for i in range(len(out)):
        out[i] ^= key & 0xFF
        key = (key >> 8) ^ _LFSR[key & 0xFF]
    return bytes(out)

MAGIC_LVMG, MAGIC_XAPP = 0x474D564C, 0x50504158
TAG = lambda s: bytes(c | 0x80 for c in s)       # section names have bit 7 set

# --------------------------------------------------------------------------
# Firmware package loading + verification
# --------------------------------------------------------------------------
class Package:
    def __init__(self, data, model_id, version, source):
        self.data, self.model_id, self.version, self.source = data, model_id, version, source

def load_package(path):
    raw = open(path, "rb").read()
    fot = raw.find(b"FOT\x00")
    if fot < 0:
        fail(f"{path}: no firmware package (FOT) found in this file")
    total = struct.unpack_from("<I", raw, fot + 4)[0] + 8
    if fot >= 0x20 and struct.unpack_from("<I", raw, fot - 0x0C)[0] == total:
        # Updater .exe: 16-byte model ID, u16 version, pad, u32 length precede the package
        model_id = raw[fot - 0x20: fot - 0x10]
        version = struct.unpack_from("<H", raw, fot - 0x10)[0]
        src = "updater .exe"
    else:
        # Raw package: take model ID / version from the package's own header (INFO section)
        model_id = raw[fot + 0x24: fot + 0x34]
        version = struct.unpack_from("<H", raw, fot + 0x34)[0]
        src = "raw package"
    data = raw[fot: fot + total]
    if len(data) != total:
        fail(f"{path}: package is truncated ({len(data)} of {total} bytes)")
    return Package(data, model_id, version, src)

def verify_package(pkg):
    """Check every checksum the controller relies on. Returns list of problems."""
    p, bad = pkg.data, []
    def chk(cond, msg):
        (ok if cond else lambda m: (print(f"   [FAIL] {m}"), bad.append(m)))(msg)

    chk(p[:4] == b"FOT\x00", "package signature 'FOT'")
    chk(crc16(p[:0xFE]) == struct.unpack_from("<H", p, 0xFE)[0],
        "header self-checksum at 0xFE (controller error 3 if wrong)")
    chk(len(p) % BLOCK == 0, f"package size {len(p)} bytes = {len(p)//BLOCK} blocks of 512")
    chk(p[8:12] == TAG(b"INFO") and p[0x10:0x14] == b"EPIC", "INFO section, vendor tag 'EPIC'")
    chk(p[0x24:0x34] == pkg.model_id, "model ID inside package matches the updater's model ID")
    chk(struct.unpack_from("<H", p, 0x34)[0] == pkg.version, f"version inside package = {vstr(pkg.version)}")

    # code (XCOD) and resources (XRES) regions: header CRC + every block CRC
    regions = {}
    off = 0x200
    for name in (b"XCOD", b"XRES"):
        if p[off:off+4] != TAG(name):
            chk(False, f"{name.decode()} region at {off:#x}")
            return bad
        t, hs, ds, _w, hc = struct.unpack_from("<4sIIHH", p, off)
        chk(crc16(p[off:off+14]) == hc, f"{name.decode()} region header ({ds} bytes)")
        regions[name] = (off, hs, ds)
        off += hs + ds
    # resources use no secret key -> fully verifiable (decrypt + block CRCs)
    roff, hs, ds = regions[b"XRES"]
    nb = (ds + BLOCK - 1) // BLOCK
    crcs = struct.unpack_from(f"<{nb}H", p, roff + 16)
    res = bytearray()
    good = True
    for i in range(nb):
        blk = lfsr(p[roff+hs+i*BLOCK: roff+hs+(i+1)*BLOCK], crcs[i])
        if crc16(blk, i + 1) != crcs[i]:
            good = False; break
        res += blk
    chk(good, f"all {nb} resource blocks decrypt with valid CRCs")

    # flash boot header + region table (at 0x63400 in this package layout)
    hb = off + 0x200
    hdr = lfsr(p[hb:hb+0x40], MAGIC_LVMG)
    chk(crc16(hdr[:62]) == struct.unpack_from("<H", hdr, 62)[0] and hdr[0] == 0x5A and sum(hdr[:4]) & 0xFF == 0,
        "flash boot header")
    rtc = struct.unpack_from("<H", p, hb + 0x80)[0]
    rt = lfsr(p[hb+0x40:hb+0x80], MAGIC_XAPP ^ (0x10001 * rtc))
    chk(crc16(rt) == rtc, "region table")
    chk(struct.unpack_from("<H", rt, 0x1C)[0] == crc16(bytes(res)), "region table: resources CRC matches")

    # package header checksums (header + its copy)
    want = (crc16(p[hb:hb+0x200]), crc16(p[hb+0x200:hb+0x400]), crc16(p[0x200:off]), crc16(p[hb:]))
    for base, nm in ((0, "package header checksums"), (off, "package header copy checksums")):
        chk(struct.unpack_from("<4H", p, base + 0x38) == want, nm)
    chk(p[off:off+0x200] == p[:0x200], "header copy identical to header")
    down = p[hb + 0xC0: hb + 0x100]
    chk(down[:4] == bytes([0xC4, 0xCF, 0xD7, 0xCE]) and sum(down) % 256 == 0,
        "DOWN block byte-sum is 0 (startup code refuses to boot otherwise)")
    return bad

# --------------------------------------------------------------------------
# SCSI pass-through (SG_IO)
# --------------------------------------------------------------------------
SG_IO = 0x2285
SG_DXFER_TO_DEV, SG_DXFER_FROM_DEV = -2, -3

class SgIoHdr(ctypes.Structure):
    _fields_ = [("interface_id", ctypes.c_int), ("dxfer_direction", ctypes.c_int),
                ("cmd_len", ctypes.c_ubyte), ("mx_sb_len", ctypes.c_ubyte),
                ("iovec_count", ctypes.c_ushort), ("dxfer_len", ctypes.c_uint),
                ("dxferp", ctypes.c_void_p), ("cmdp", ctypes.c_void_p), ("sbp", ctypes.c_void_p),
                ("timeout", ctypes.c_uint), ("flags", ctypes.c_uint), ("pack_id", ctypes.c_int),
                ("usr_ptr", ctypes.c_void_p), ("status", ctypes.c_ubyte),
                ("masked_status", ctypes.c_ubyte), ("msg_status", ctypes.c_ubyte),
                ("sb_len_wr", ctypes.c_ubyte), ("host_status", ctypes.c_ushort),
                ("driver_status", ctypes.c_ushort), ("resid", ctypes.c_int),
                ("duration", ctypes.c_uint), ("info", ctypes.c_uint)]

class ScsiError(Exception):
    pass

class Device:
    def __init__(self, node, exclusive=False):
        """exclusive: O_EXCL on a block device makes the kernel refuse mounts and other exclusive
        users (desktop automounters, another copy of this tool) while we send the update."""
        self.node = node
        self.fd = os.open(node, os.O_RDWR | os.O_NONBLOCK | (os.O_EXCL if exclusive else 0))

    def close(self):
        os.close(self.fd)

    def _cmd(self, opcode, direction, data_len, data=b""):
        # 10-byte CDB like the Windows tool. It leaves bytes 6..9 as leftover stack
        # contents (drive letter, etc.), so the controller cannot depend on them; we send 0.
        cdb = (ctypes.c_ubyte * 10)(opcode, *([0] * 9))
        buf = ctypes.create_string_buffer(data, data_len) if data else ctypes.create_string_buffer(data_len)
        sense = ctypes.create_string_buffer(32)
        last = None
        for attempt in range(RETRIES):
            h = SgIoHdr(interface_id=ord("S"), dxfer_direction=direction, cmd_len=10,
                        mx_sb_len=32, dxfer_len=data_len, dxferp=ctypes.addressof(buf),
                        cmdp=ctypes.addressof(cdb), sbp=ctypes.addressof(sense),
                        timeout=SCSI_TIMEOUT_MS)
            try:
                fcntl.ioctl(self.fd, SG_IO, h)
            except OSError as e:
                last = f"ioctl failed: {e.strerror}"
                if e.errno in (19, 6):           # ENODEV / ENXIO: device is gone
                    break
            else:
                if h.status == 0 and h.host_status == 0 and h.driver_status == 0:
                    return buf.raw[:data_len]
                last = (f"SCSI status {h.status:#x}, host {h.host_status:#x}, "
                        f"driver {h.driver_status:#x}")
            time.sleep(0.02)
        raise ScsiError(f"command {opcode:#04x} failed: {last}")

    def info(self):
        return self._cmd(CMD_INFO, SG_DXFER_FROM_DEV, REPLY_LEN)

    def status(self):
        return self._cmd(CMD_STATUS, SG_DXFER_FROM_DEV, REPLY_LEN)

    def write_block(self, block):
        self._cmd(CMD_WRITE, SG_DXFER_TO_DEV, len(block), block)

# --------------------------------------------------------------------------
# Device discovery
# --------------------------------------------------------------------------
def sysread(path):
    try:
        return open(path).read().strip()
    except OSError:
        return ""

def usb_ids(sysblock):
    p = os.path.realpath(os.path.join(sysblock, "device"))
    while p != "/":
        v, d = sysread(os.path.join(p, "idVendor")), sysread(os.path.join(p, "idProduct"))
        if v:
            return v, d, sysread(os.path.join(p, "manufacturer")), sysread(os.path.join(p, "product"))
        p = os.path.dirname(p)
    return None

def find_devices():
    found = []
    for sb in sorted(glob.glob(SYSFS + "/block/sd*")):
        d = os.path.join(sb, "device")
        v, m, r = sysread(d + "/vendor"), sysread(d + "/model"), sysread(d + "/rev")
        if (v, m, r) == (INQ_VENDOR, INQ_MODEL, INQ_REV):
            found.append((sb, "/dev/" + os.path.basename(sb)))
    return found

def mounted_parts(node):
    out = []
    try:
        lines = open("/proc/mounts").read().splitlines()
    except OSError:
        return out
    for line in lines:
        dev, mnt = line.split()[:2]
        if dev == node or (dev.startswith(node) and dev[len(node):].isdigit()):
            out.append((dev, mnt))
    return out

def unmount(node):
    """Unmount anything a desktop automounter mounted from the updater drive. True if none is left."""
    for dev, mnt in mounted_parts(node):
        info(f"unmounting {dev} from {mnt}")
        for cmd in (["umount", dev], ["udisksctl", "unmount", "-b", dev]):
            try:
                if subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15).returncode == 0:
                    break
            except (OSError, subprocess.TimeoutExpired):
                continue
    return not mounted_parts(node)

def open_exclusive(node, tries=5):
    """Open the drive for flashing with nobody else using it."""
    for attempt in range(tries):
        try:
            return Device(node, exclusive=True)
        except OSError as e:
            if e.errno == errno.EACCES or e.errno == errno.EPERM:
                fail(f"permission denied opening {node}; run with sudo")
            if e.errno != errno.EBUSY:
                fail(f"could not open {node}: {e.strerror}")
            if attempt == 0:
                warn(f"{node} is in use (probably mounted by the desktop); freeing it")
            unmount(node)
            time.sleep(1)
    fail(f"{node} stays in use by another program (a file manager window, or another updater?). "
         "Close it, replug the controller in update mode and try again. Nothing was written.")


def usb_devices():
    """Set of (bus path, vid, pid, product) for every USB device currently attached."""
    out = set()
    for d in glob.glob(SYSFS + "/bus/usb/devices/*"):
        v = sysread(d + "/idVendor").lower()
        if v:
            out.add((os.path.basename(d), v, sysread(d + "/idProduct").lower(), sysread(d + "/product")))
    return out

def rom_loader_present():
    """True if the chip's built-in recovery loader ('Generic Bootloader') is attached."""
    for sb in glob.glob(SYSFS + "/block/sd*"):
        d = os.path.join(sb, "device")
        if sysread(d + "/vendor") == "Generic" and sysread(d + "/model").startswith("Bootloader"):
            return True
    return False

# --------------------------------------------------------------------------
# Main steps
# --------------------------------------------------------------------------
def locate(wait):
    step("Looking for the controller in upgrade mode")
    if os.geteuid() != 0:
        warn("not running as root; if opening the device fails, re-run with sudo")
    deadline = time.time() + wait
    while True:
        devs = find_devices()
        if devs or time.time() >= deadline:
            break
        time.sleep(1)
    if not devs:
        fail("no 'Gamepad Updater 1.00' device found. Put the controller in upgrade mode "
             "and connect it by USB (check 'lsblk' / 'dmesg' after plugging in).")
    if len(devs) > 1:
        fail(f"{len(devs)} updater devices connected ({', '.join(n for _, n in devs)}); connect only one")
    sb, node = devs[0]
    ok(f"found {node}: vendor '{INQ_VENDOR}', model '{INQ_MODEL}', revision '{INQ_REV}'")
    ids = usb_ids(sb)
    if ids:
        info(f"USB ID {ids[0]}:{ids[1]}  manufacturer '{ids[2]}'  product '{ids[3]}'")
    if sysread(sb + "/removable") == "1":
        ok("reported as a removable device (as the Windows tool requires)")
    else:
        warn("device is not reported as removable (the Windows tool only accepts removable drives)")
    m = mounted_parts(node)
    if m:
        info("mounted by the desktop: " + "; ".join(f"{d} on {p}" for d, p in m) + " (freed before writing)")
    else:
        ok("not mounted")
    return node

def read_device(node, exclusive=False):
    step("Reading controller information (command 0xF1)")
    if exclusive:
        dev = open_exclusive(node)
    else:
        try:
            dev = Device(node)
        except PermissionError:
            fail(f"permission denied opening {node}; run with sudo")
        except OSError as e:
            fail(f"could not open {node}: {e.strerror}")
    try:
        r = dev.info()
    except ScsiError as e:
        dev.close()
        fail(f"controller did not answer: {e}")
    model_id, ver = r[:16], struct.unpack_from("<H", r, 16)[0]
    ok(f"controller answered: model ID {model_id.hex()}, firmware {vstr(ver)}")
    return dev, model_id, ver

def show_package(path):
    step(f"Checking firmware package: {path}")
    pkg = load_package(path)
    info(f"source: {pkg.source}, {len(pkg.data)} bytes, sha256 {hashlib.sha256(pkg.data).hexdigest()[:16]}...")
    info(f"model ID {pkg.model_id.hex()}, firmware version {vstr(pkg.version)}")
    bad = verify_package(pkg)
    if bad:
        fail(f"package failed {len(bad)} check(s); it will NOT be sent")
    ok("package passed every integrity check")
    return pkg

def compare(pkg, model_id, ver, allow_same=False):
    step("Compatibility checks")
    if model_id != pkg.model_id:
        fail(f"model mismatch: controller {model_id.hex()} vs package {pkg.model_id.hex()} "
             "(Windows tool: 'Upgrade code and hardware mismatch!')")
    ok("controller model matches the package")
    if ver == pkg.version and not allow_same:
        fail(f"controller already has {vstr(ver)} (Windows tool: 'up to date'); nothing to do "
             "(use --same-version to flash anyway)", 0)
    if ver == pkg.version:
        ok(f"same version number ({vstr(ver)}); flashing anyway as asked")
    else:
        ok(f"version change: {vstr(ver)} -> {vstr(pkg.version)}")

def flash(dev, node, pkg, assume_yes):
    blocks = [pkg.data[i:i + BLOCK] for i in range(0, len(pkg.data), BLOCK)]
    step("Ready to flash")
    print(f"   {len(blocks)} blocks x 512 bytes to {node}.")
    print("   Do NOT unplug the cable or let the controller lose power until it finishes.")
    if not assume_yes:
        if input("   Type 'flash' to start: ").strip() != "flash":
            dev.close(); fail("cancelled, nothing was written", 0)

    step("Flashing")
    t0 = time.time()
    for i, blk in enumerate(blocks):
        if not os.path.exists(node):
            print()
            fail(f"controller disconnected at block {i}/{len(blocks)} "
                 "(Windows tool: 'The USB is disconnected!')")
        try:
            dev.write_block(blk)
            if i == 0:                                   # Windows tool checks status after block 0
                st = dev.status()
                if st[0]:
                    hints = {3: "package header or its checksum is wrong",
                             6: "second part of the header block was rejected",
                             7: "the controller is still holding data from an earlier attempt"}
                    print(f"   [FAIL] controller rejected the package header: error [{st[0]}]"
                          + (f" ({hints[st[0]]})" if st[0] in hints else ""))
                    fail("nothing was flashed. Start a FRESH upgrade session before retrying: unplug, "
                         "make sure the controller is off, hold L3 and plug it back in")
                print("   [ OK ] controller accepted the package header")
        except ScsiError as e:
            print()
            if i == len(blocks) - 1:
                # The controller applies the update and restarts as soon as it has the final
                # block, so the USB device often disappears before the last write is acknowledged.
                # Whether it worked is decided by what comes back on USB (watch_reboot).
                ok("final block sent; the controller restarted to apply the update (normal)")
                dev.close()
                return
            dev.close()
            fail(f"write failed at block {i + 1}/{len(blocks)}: {e}. Your current firmware is untouched: "
                 "the controller only switches over after the last block checks out. Unplug, then put it "
                 "in update mode again and retry.")
        done = i + 1
        if done % 16 == 0 or done == len(blocks):
            pct = done * 100 // len(blocks)
            bar = "#" * (pct // 4) + "-" * (25 - pct // 4)
            print(f"\r   [{bar}] {pct:3d}%  block {done}/{len(blocks)}", end="", flush=True)
    print()
    try:
        st = dev.status()
    except ScsiError:
        ok("the controller restarted before reporting a status (normal); checking what comes back")
        dev.close()
        return
    dev.close()
    if st[0]:
        fail(f"controller reported upgrade error [{st[0]}] (Windows tool: 'Upgrade error[{st[0]}], please try again!')")
    ok(f"upgrade success in {time.time() - t0:.1f} s")

def report(result):
    """Leave the outcome for update.sh (it asks whether to confirm the version)."""
    path = os.environ.get("GU_RESULT_FILE")
    if path:
        with open(path, "w") as f:
            f.write(result + "\n")

def watch_reboot(pkg, before, node, wait=None):
    """After the last block, watch USB to see how the controller came back."""
    wait = REBOOT_WAIT if wait is None else wait
    step("Checking that the controller restarted")
    info(f"leave the cable plugged in; watching USB for up to {wait} s")
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(0.5)
        if rom_loader_present():
            print("   [FAIL] the controller restarted into the chip's recovery loader ('Generic Bootloader').")
            print("          The new firmware did not start. The controller is NOT damaged: the recovery")
            print("          loader is built into the chip and can always reflash it.")
            print("          Recover with:  sudo python3 bt-flash.py restore chaos_full_backup_working_v106.bin")
            print("          or flash an older package once it starts again.")
            report("recovery"); sys.exit(3)
        devs = [] if os.path.exists(node) else find_devices()   # ignore the old session until it is gone
        if devs:                                   # back in update mode (L3 still held): read the version
            time.sleep(1)
            try:
                dev = Device(devs[0][1]); r = dev.info(); dev.close()
            except (OSError, ScsiError):
                continue
            ver = struct.unpack_from("<H", r, 16)[0]
            if ver == pkg.version:
                ok(f"controller is back in update mode and reports {vstr(ver)}: update confirmed")
                report("confirmed"); return
            print(f"   [FAIL] controller reports {vstr(ver)}, expected {vstr(pkg.version)}")
            report("mismatch"); sys.exit(4)
        for path, v, p, prod in usb_devices() - before:
            if (v, p) in GAMEPAD_IDS:
                ok(f"controller started normally as {v}:{p} '{prod}' ({GAMEPAD_IDS[(v, p)]})")
                ok("the new firmware is running (a failed update would show the recovery loader instead)")
                info(f"to confirm the exact version ({vstr(pkg.version)}), run the 'confirm' step")
                report("started"); return
    warn(f"the controller did not show up on USB within {wait} s.")
    info("That is not an error by itself: it may have powered off after restarting.")
    info("Turn it on: if it connects, the update worked. For the exact version, run the 'confirm' step.")
    report("unseen")

def confirm(pkg, model_id, ver):
    step("Confirming the installed firmware")
    if model_id != pkg.model_id:
        fail(f"model ID {model_id.hex()} does not match the package ({pkg.model_id.hex()})")
    if ver != pkg.version:
        fail(f"controller reports {vstr(ver)}, but the package is {vstr(pkg.version)}: "
             "the update did not go through", 4)
    ok(f"controller reports {vstr(ver)}, matching the package: update confirmed")
    print("\n   Unplug the controller and turn it on normally; leaving update mode changes nothing.")

def main():
    ap = argparse.ArgumentParser(description="Linux updater for the SP5248LED (NYXI) controller")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="read-only: find the controller and show its model ID and version")
    sub.add_parser("verify", help="check a package file only (no controller needed)").add_argument(
        "package", help="updater .exe (stock or patched) or raw package .bin")
    for name, hlp in (("check", "run every check against a package, write nothing"),
                      ("flash", "run every check, then flash after confirmation"),
                      ("confirm", "after an update: read the controller's version and compare it to the package")):
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument("package", help="updater .exe (stock or patched) or raw package .bin")
        if name == "flash":
            sp.add_argument("--yes", action="store_true", help="do not ask for confirmation")
        if name in ("flash", "check"):
            sp.add_argument("--same-version", action="store_true",
                            help="allow a package with the version the controller already has")
    for sp in sub.choices.values():
        sp.add_argument("--wait", type=int, default=0, metavar="SEC",
                        help="wait up to SEC seconds for the controller to appear")
    a = ap.parse_args()

    if a.cmd != "info":
        pkg = show_package(a.package)
    if a.cmd == "verify":
        return
    node = locate(a.wait)
    dev, model_id, ver = read_device(node, exclusive=(a.cmd == "flash"))
    if a.cmd == "info":
        dev.close(); return
    if a.cmd == "confirm":
        dev.close(); confirm(pkg, model_id, ver); return
    compare(pkg, model_id, ver, getattr(a, "same_version", False))
    if a.cmd == "check":
        dev.close()
        step("All checks passed. Nothing was written (run 'flash' to update).")
        return
    before = usb_devices()
    flash(dev, node, pkg, a.yes)
    watch_reboot(pkg, before, node)

if __name__ == "__main__":
    try:
        main()
    except ScsiError as e:
        print(f"\n   [FAIL] USB transfer error: {e}. Unplug, put the controller in update mode again and retry.")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n   interrupted")
        sys.exit(130)
