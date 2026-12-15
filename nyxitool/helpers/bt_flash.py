#!/usr/bin/env python3
"""
bt-flash.py - talk to a Bluetrum "EPIC" (AB532x) chip through its built-in ROM USB
bootloader (shows up as a USB drive "Generic Bootloader").

    sudo python3 bt-flash.py info                    # read-only: flash chip ID and size
    sudo python3 bt-flash.py dump flash_dump.bin     # read-only: read the whole flash
    sudo python3 bt-flash.py write-boot boot.bin     # write the 4 KB startup area (checked first)

Replug the controller before each run (that resets the bootloader).

Protocol and helper program: kagaimiq/bluetrum-tools (MIT License, (c) 2024 Andrey Grigoryev).
The helper below is that project's dl_blob, patched for EPIC chips: USB transfer calls moved to
this ROM's routines (0x82816 / 0x8268A), flash chip-select via ROM 0x84084 / 0x84088, pin
remapping disabled, code-key query removed.
"""
import argparse, base64, ctypes, errno, fcntl, glob, os, struct, sys, time

HELPER = base64.b64decode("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")

# ---------------- CRC / cipher ----------------
def _crc_table():
    t = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) if c & 0x8000 else (c << 1)
        t.append(c & 0xFFFF)
    return t
_CRC = _crc_table()

def crc16(data, init=0xFFFF):
    c = init & 0xFFFF
    for b in data:
        c = ((c << 8) & 0xFFFF) ^ _CRC[((c >> 8) ^ b) & 0xFF]
    return c

def ab_calckey(key):
    key ^= 0x5555AAAA
    c1 = crc16(key.to_bytes(4, "little")); key ^= 0xFFFFFFFF
    return (c1 << 16) | crc16(key.to_bytes(4, "little"))

_T = []
for _i in range(256):
    _r = _i
    for _ in range(8):
        _r = (_r >> 1) ^ (0xA3000000 if _r & 1 else 0)
    _T.append(_r)
def lfsr(data, key):
    out = bytearray(data)
    for i in range(len(out)):
        out[i] ^= key & 0xFF; key = (key >> 8) ^ _T[key & 0xFF]
    return bytes(out)

LVMG = 0x474D564C
def check_boot_area(b):
    """Validate a 4 KB startup area exactly like the chip will: header CRC, boot code CRC."""
    if len(b) != 0x1000:
        return f"must be exactly 4096 bytes, got {len(b)}"
    h = lfsr(b[:0x40], LVMG)
    if crc16(h[:62]) != struct.unpack_from("<H", h, 62)[0]:
        return "boot header checksum is wrong"
    magic, chip, load, entry, off, size, bcrc = struct.unpack_from("<4s8sIIIIH", h, 0)
    if magic[0] != 0x5A or chip[:4] != b"EPIC":
        return f"not an EPIC boot header (magic {magic.hex()}, chip {chip})"
    code = b"".join(lfsr(b[o:o + 512], LVMG ^ (0x10001 * bcrc) ^ ((o >> 9) - 1)) for o in range(off, off + size, 512))
    if crc16(code) != bcrc:
        return "boot code checksum is wrong"
    down = b[0xC0:0x100]
    if down[:4] != bytes([0xC4, 0xCF, 0xD7, 0xCE]):
        return "DOWN block missing"
    if sum(down) % 256:
        return f"DOWN block byte-sum is {sum(down) % 256:#04x}, must be 0 (startup code refuses to boot)"
    return None

# ---------------- SG_IO ----------------
SG_IO, TO_DEV, FROM_DEV, NONE = 0x2285, -2, -3, -1
class Hdr(ctypes.Structure):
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

class Failed(Exception):
    pass

class Gone(Failed):
    """The USB device disappeared (unplugged, or the controller restarted)."""

GONE = (errno.ENODEV, errno.ENXIO, errno.EIO, errno.ENOENT)
# Read, write and erase of one address can safely be repeated (a sector rewrite with the same data
# gives the same result), so a USB hiccup is retried. Set-up commands are not.
RETRY_OPS, RETRIES = (0x01, 0x02, 0x03), 3

class Dev:
    def __init__(self, node):
        self.node = node
        try:
            self.fd = os.open(node, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError:
            raise Failed(f"permission denied opening {node}; run with sudo") from None
        except OSError as e:
            raise Gone(f"could not open {node}: {e.strerror}") from None
    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass
    def cmd(self, op, arg1=0, arg2=0, arg3=0, recv=0, send=None, timeout_ms=5000):
        tries = RETRIES if op in RETRY_OPS else 1
        for attempt in range(tries):
            try:
                return self._cmd(op, arg1, arg2, arg3, recv, send, timeout_ms)
            except Gone:
                raise
            except Failed as e:
                if attempt == tries - 1:
                    raise
                print(f"\n   [retry] {e}; trying again ({attempt + 2}/{tries})", flush=True)
                time.sleep(0.2 * (attempt + 1))
    def _cmd(self, op, arg1, arg2, arg3, recv, send, timeout_ms):
        cdb = b"\xfc" + struct.pack(">BIBH", op, arg1, arg2, arg3)
        cbuf = ctypes.create_string_buffer(cdb, len(cdb))
        n = len(send) if send is not None else recv
        buf = ctypes.create_string_buffer(send, n) if send is not None else ctypes.create_string_buffer(max(n, 1))
        sense = ctypes.create_string_buffer(32)
        d = TO_DEV if send is not None else (FROM_DEV if recv else NONE)
        h = Hdr(interface_id=ord("S"), dxfer_direction=d, cmd_len=len(cdb), mx_sb_len=32,
                dxfer_len=n, dxferp=ctypes.addressof(buf) if n else None,
                cmdp=ctypes.addressof(cbuf), sbp=ctypes.addressof(sense), timeout=timeout_ms)
        try:
            fcntl.ioctl(self.fd, SG_IO, h)
        except OSError as e:
            if e.errno in GONE and not os.path.exists(self.node):
                raise Gone(f"command {op:#04x}: the controller disconnected ({e.strerror})") from None
            raise Failed(f"command {op:#04x}: {e.strerror}") from None
        if h.info & 1:
            raise Failed(f"command {op:#04x}: host status {h.host_status:#x}, driver {h.driver_status:#x}"
                         + (" (timed out)" if h.host_status == 3 else ""))
        return buf.raw[:recv] if recv else None

SYSFS = os.environ.get("SYSFS", "/sys")      # test hook: point at a fake sysfs tree

def find():
    for sb in sorted(glob.glob(SYSFS + "/block/sd*")):
        try:
            v = open(sb + "/device/vendor").read().strip(); m = open(sb + "/device/model").read().strip()
        except OSError:
            continue
        if (v, m) == ("Generic", "Bootloader"):
            return "/dev/" + os.path.basename(sb)
    return None

def connect(node):
    try:
        dev = Dev(node)
    except Failed as e:
        sys.exit(str(e))
    try:
        r = dev.cmd(0x5A, arg1=0x5259414E, arg3=0x67CA, recv=24)          # GET_INFO
    except Failed as e:
        sys.exit(f"Bootloader did not answer ({e}). Unplug and replug the controller, then retry.")
    chipid, load, commkey, _ = struct.unpack(">12sIII", r)
    print(f"Chip ID: {chipid}  helper load address: {load:#x}")
    if chipid[:8] != b"BLUEEPIC":
        sys.exit("This helper is only for EPIC chips; stopping.")
    blob = bytearray(HELPER) + bytes(-len(HELPER) % 512)
    struct.pack_into("<12s4sI", blob, 4, chipid, b"usb", 512)
    try:
        dev.cmd(0x55, arg1=ab_calckey(commkey), recv=4)                    # AUTHORIZE
        dev.cmd(0x57, arg1=load, arg3=len(blob) // 512, send=bytes(blob)) # MEM_WRITE helper to RAM
        dev.cmd(0x58, arg1=load)                                           # SET_CMD_HANDLER
    except Failed as e:
        sys.exit(f"Loading the helper failed ({e}). Unplug and replug the controller. Nothing was written.")
    try:
        r = dev.cmd(0x00, recv=24)                                         # helper INIT
    except Failed as e:
        sys.exit(f"Helper did not answer ({e}). Unplug and replug the controller. Nothing was written.")
    _, flashid, uid = struct.unpack("<II16s", r)
    dens = flashid & 0xFF
    size = (1 << dens) if 0x10 <= dens <= 0x18 else None
    print(f"Flash ID: {flashid:06x}  size: {size if size else 'unknown'} bytes  unique ID: {uid.hex()}")
    if flashid in (0, 0xFFFFFF):
        sys.exit("Flash ID looks wrong (chip-select or pins not working). Nothing was written.")
    return dev, size

def read(dev, addr, size, chunk=0x1000):
    out = bytearray()
    while len(out) < size:
        n = min(chunk, size - len(out))
        out += dev.cmd(0x01, arg1=addr + len(out), arg3=n, recv=n)
        if len(out) % 0x10000 == 0 or len(out) == size:
            print(f"\r   read {len(out)//1024} / {size//1024} KB", end="", flush=True)
    print()
    return bytes(out)

def read_stable(dev, addr, size, tries=3):
    """Read until two reads in a row agree, so a backup is never taken from a bad transfer."""
    last = read(dev, addr, size)
    for _ in range(tries - 1):
        again = read(dev, addr, size)
        if again == last:
            return last
        print("   [retry] two reads differed; reading again", flush=True)
        last = again
    raise Failed(f"{tries} reads of {size} bytes at {addr:#x} never agreed twice in a row")

def write_sector(dev, addr, data, tries=3):
    """Erase, write and verify one 4 KB sector, repeating the whole sector if the check fails."""
    for attempt in range(tries):
        dev.cmd(0x03, arg1=addr, arg2=0x02, timeout_ms=10000)              # erase 4 KB
        if data != b"\xff" * 0x1000:
            dev.cmd(0x02, arg1=addr, arg3=0x1000, send=data, timeout_ms=10000)
        if dev.cmd(0x01, arg1=addr, arg3=0x1000, recv=0x1000) == data:
            return True
        if attempt < tries - 1:
            print(f"\n   [retry] {addr:#x} did not read back correctly; rewriting it", flush=True)
    return False

def save_file(path, data):
    """Write a file in one step: a half-written backup never replaces a good one."""
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)

def write_order(offsets):
    """Firmware sectors first, the two startup slots last: until the end, the startup slots still
    describe what is already on the chip, so a cut-off restore leaves less to redo."""
    return sorted(offsets, key=lambda o: (o < 0x2000, o))

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dev")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    sub.add_parser("dump").add_argument("file")
    rs = sub.add_parser("restore", help="rewrite the whole flash from a full backup image (only changed 4 KB sectors)")
    rs.add_argument("file")
    wb = sub.add_parser("write-boot")
    wb.add_argument("file")
    wb.add_argument("--addr", type=lambda x: int(x, 0), default=0, choices=[0, 0x1000],
                    help="startup slot to write: 0x0 (default) or 0x1000")
    a = ap.parse_args()

    if a.cmd == "restore":
        image = open(a.file, "rb").read()
        good = [hex(o) for o in (0, 0x1000) if not check_boot_area(image[o:o + 0x1000])]
        if not good:
            sys.exit(f"{a.file}: no valid startup slot in this image. Nothing was written.")
        print(f"{a.file}: {len(image)} bytes, valid startup slot(s) at {', '.join(good)}")

    if a.cmd == "write-boot":
        data = open(a.file, "rb").read()
        err = check_boot_area(data)
        if err:
            sys.exit(f"{a.file}: {err}. Nothing was written.")
        print(f"{a.file}: valid EPIC startup area (header and boot code checksums OK)")

    node = a.dev or find()
    if not node:
        sys.exit("No 'Generic Bootloader' device found (check: lsblk -o NAME,VENDOR,MODEL)")
    print("Device:", node)
    dev, size = connect(node)

    if a.cmd == "dump":
        if not size:
            sys.exit("Unknown flash size; not dumping.")
        print("Reading the flash until two reads agree ...")
        data = read_stable(dev, 0, size)
        save_file(a.file, data)
        print(f"Saved {len(data)} bytes to {a.file}. Nothing was written to the controller.")
    elif a.cmd == "restore":
        if size != len(image):
            sys.exit(f"Image is {len(image)} bytes but the flash is {size}. Nothing was written.")
        print("Comparing the controller's flash with the image ...")
        current = read(dev, 0, size)
        todo = write_order(o for o in range(0, size, 0x1000) if current[o:o + 0x1000] != image[o:o + 0x1000])
        if not todo:
            print("The flash already matches the image; nothing to do."); return
        print(f"{len(todo)} sector(s) of 4 KB differ: " + ", ".join(hex(o) for o in todo[:12]) + (" ..." if len(todo) > 12 else ""))
        if input("Type 'restore' to rewrite those sectors: ").strip() != "restore":
            sys.exit("Cancelled, nothing was written.")
        for n, o in enumerate(todo, 1):
            if not write_sector(dev, o, image[o:o + 0x1000]):
                sys.exit(f"\nVerify FAILED at {o:#x} after 3 tries. The chip's recovery loader is still there:"
                         " unplug, replug (recovery mode) and run the restore again.")
            print(f"\r   restored {n}/{len(todo)}", end="", flush=True)
        print("\nRestored and verified. Unplug the controller, then turn it on.")
    elif a.cmd == "write-boot":
        A = a.addr
        before = read(dev, A, 0x1000)
        if before == data:
            print("This startup slot already matches the file; nothing to do."); return
        name = f"slot_{A:04x}_before.bin"
        save_file(name, before)
        print(f"Saved the current contents of {A:#06x}-{A+0xFFF:#06x} to {name}")
        diff = [i for i in range(0x1000) if before[i] != data[i]]
        print(f"{len(diff)} byte(s) will change:")
        for i in diff[:16]:
            print(f"   {A+i:#06x}: {before[i]:02x} -> {data[i]:02x}")
        if len(diff) > 16:
            print("   ...")
        if input(f"Type 'write' to erase and rewrite flash {A:#06x}-{A+0xFFF:#06x}: ").strip() != "write":
            sys.exit("Cancelled, nothing was written.")
        if write_sector(dev, A, data):
            print("Written and verified. Unplug the controller, then turn it on.")
        else:
            sys.exit(f"Verify FAILED after 3 tries. Do not unplug; the old contents are in {name}.")

if __name__ == "__main__":
    try:
        main()
    except Gone as e:
        sys.exit(f"\n[FAIL] {e}. Replug the controller and run the same step again.")
    except Failed as e:
        sys.exit(f"\n[FAIL] {e}. Unplug and replug the controller, then run the same step again.")
    except KeyboardInterrupt:
        sys.exit("\ninterrupted")
