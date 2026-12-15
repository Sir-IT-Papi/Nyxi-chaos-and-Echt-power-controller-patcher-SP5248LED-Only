"""Firmware package handling for SP5248LED controllers (NYXI Chaos / ECHTPower Wireless Pro).

Reads the firmware package out of an official updater (.exe) or a raw package (.bin),
decrypts the code, and rebuilds a package with new code, model ID and version.
No vendor code is stored here: everything is derived from the file the user supplies.
"""
import hashlib
import struct

BLOCK = 0x200
XCOD_KEY = 0xC4816401             # per-block key = XCOD_KEY ^ CRC16(plaintext block)
MAGIC_LVMG, MAGIC_XAPP = 0x474D564C, 0x50504158
DOWN_TAG = bytes([0xC4, 0xCF, 0xD7, 0xCE])

MODEL_ECH = bytes.fromhex("a1ca51da724cb6103658c05d7d4e1999")     # ECHTPower Wireless Pro
MODEL_CHAOS = bytes.fromhex("a1ca51da724cb6103658c05d7d4e2070")   # NYXI Chaos
MODELS = {MODEL_CHAOS: "NYXI Chaos", MODEL_ECH: "ECHTPower Wireless Pro"}

# Builds this tool knows how to patch, identified by the SHA-256 of the decrypted code
KNOWN_BUILDS = {
    "2038f5c49fd36b75c0e30e98df59636d520a61778ae45780c17473f142061d6f": "ECHTPower 1.05",
}


class FirmwareError(Exception):
    pass


def vstr(v):
    return f"{v // 100}.{v % 100:02d}"


# ---------------------------------------------------------------- CRC16 / cipher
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


# ---------------------------------------------------------------- package
class Package:
    """A firmware package plus where it came from."""

    def __init__(self, data, model_id, version, container=None, fot_offset=None):
        self.data = bytearray(data)
        self.model_id = bytes(model_id)
        self.version = version
        self.container = container          # full .exe bytes, or None for a raw package
        self.fot_offset = fot_offset

    @property
    def is_exe(self):
        return self.container is not None


def load(path_or_bytes):
    if isinstance(path_or_bytes, str):
        with open(path_or_bytes, "rb") as f:
            raw = f.read()
    else:
        raw = bytes(path_or_bytes)
    fot = raw.find(b"FOT\x00")
    if fot < 0:
        raise FirmwareError("no firmware package found in this file (it is not an SP5248LED updater)")
    total = struct.unpack_from("<I", raw, fot + 4)[0] + 8
    data = raw[fot:fot + total]
    if len(data) != total:
        raise FirmwareError("the firmware package in this file is cut short")
    if fot >= 0x20 and struct.unpack_from("<I", raw, fot - 0x0C)[0] == total:
        model = raw[fot - 0x20:fot - 0x10]
        ver = struct.unpack_from("<H", raw, fot - 0x10)[0]
        return Package(data, model, ver, container=raw, fot_offset=fot)
    return Package(data, data[0x24:0x34], struct.unpack_from("<H", data, 0x34)[0])


def _region(p, off):
    t, hs, ds, _w, hc = struct.unpack_from("<4sIIHH", p, off)
    return hs, ds


def regions(p):
    """Offsets of the XCOD (code) and XRES (resources) regions and the boot area."""
    hs, ds = _region(p, 0x200)
    xres = 0x200 + hs + ds
    hs2, ds2 = _region(p, xres)
    end = xres + hs2 + ds2           # header copy starts here; boot area follows it
    return 0x200, xres, end, end + 0x200


def decrypt_region(p, roff, key):
    hs, ds = _region(p, roff)
    nb = (ds + BLOCK - 1) // BLOCK
    crcs = struct.unpack_from(f"<{nb}H", p, roff + 16)
    out = bytearray()
    for i in range(nb):
        blk = lfsr(p[roff + hs + i * BLOCK:roff + hs + (i + 1) * BLOCK], key ^ crcs[i])
        if crc16(blk, i + 1) != crcs[i]:
            raise FirmwareError(f"code block {i} does not decrypt correctly; the file is damaged")
        out += blk
    return bytes(out)


def encrypt_region(p, roff, plain, key):
    hs, ds = _region(p, roff)
    nb = (ds + BLOCK - 1) // BLOCK
    if len(plain) != nb * BLOCK:
        raise FirmwareError("patched code has the wrong size")
    for i in range(nb):
        blk = plain[i * BLOCK:(i + 1) * BLOCK]
        c = crc16(blk, i + 1)
        struct.pack_into("<H", p, roff + 16 + 2 * i, c)
        p[roff + hs + i * BLOCK:roff + hs + (i + 1) * BLOCK] = lfsr(blk, key ^ c)


def code_of(pkg):
    """Decrypted code region (the part that runs on the controller)."""
    xcod, _, _, _ = regions(pkg.data)
    return decrypt_region(pkg.data, xcod, XCOD_KEY)


def identify(code):
    return KNOWN_BUILDS.get(hashlib.sha256(code).hexdigest())


def _model_offsets(p):
    _, _, copy, boot = regions(p)
    return [0x24, 0x70, copy + 0x24, copy + 0x70, boot + 0xC4]


def _version_offsets(p):
    _, _, copy, boot = regions(p)
    return [0x34, copy + 0x34, boot + 0xE4]


def fix_checksums(p):
    """Recompute every checksum the controller and its startup code check."""
    _, _, copy, boot = regions(p)
    d = boot + 0xC0
    if p[d:d + 4] != DOWN_TAG:
        raise FirmwareError("boot area not where expected")
    p[d + 0x3F] = (p[d + 0x3F] - sum(p[d:d + 0x40])) % 256           # DOWN block sums to 0
    vals = [crc16(bytes(p[boot:boot + 0x200])), crc16(bytes(p[boot + 0x200:boot + 0x400])),
            crc16(bytes(p[0x200:copy])), crc16(bytes(p[boot:boot + 0x1000]))]
    for base in (0, copy):
        struct.pack_into("<4H", p, base + 0x38, *vals)
    p[copy:copy + 0x200] = p[0:0x200]
    for base in (0, copy):
        struct.pack_into("<H", p, base + 0xFE, crc16(bytes(p[base:base + 0xFE])))


# ---------------------------------------------------------------- packages from a flash backup
# Header layout constants of this controller family's update packages (record tags, chip name,
# layout). EPIC_WORDS[2] must equal what the chip reports in register 0x880.
EPIC_WORDS = (0xD6A1BC01, 0x8768F5AA, 0xC297C1BA)
HDR_KEEP_MAC = bytes.fromhex("01684f010000060337e0000000000000000098b6e9325cf70000000000000000000098b6e9000000000000000000000000000000000000000000000000000000000098b6e9ffffff")
FLASH_SIZE = 0x100000
BANKS = {0x0000: 0x2000, 0x1000: 0x80000}          # startup slot -> firmware it describes


def _flash_region(flash, addr):
    """Firmware region at addr, every block checked: (end, magic, data size, CRC16 of the plain data)."""
    magic, doff, dsize, hs, hc = struct.unpack_from("<IIIHH", flash, addr)
    if hs != 0x10 or crc16(bytes(flash[addr:addr + 14])) != hc:
        raise FirmwareError(f"no firmware region at {addr:#x}")
    key = XCOD_KEY if magic == 0xC4CFC3D8 else 0
    nb = (dsize + BLOCK - 1) // BLOCK
    crcs = struct.unpack_from(f"<{nb}H", flash, addr + 16)
    plain = bytearray()
    for i in range(nb):
        o = addr + doff + i * BLOCK
        blk = lfsr(bytes(flash[o:o + BLOCK]), key ^ crcs[i])
        if crc16(blk, i + 1) != crcs[i]:
            raise FirmwareError(f"firmware block {i} at {o:#x} is damaged")
        plain += blk
    return addr + doff + nb * BLOCK, magic, dsize, crc16(bytes(plain))


def _firmware(flash, bank):
    """(end, table entries) for the firmware in a bank; raises FirmwareError if it is not complete."""
    end, m0, s0, c0 = _flash_region(flash, bank)
    res = end
    end, m1, s1, c1 = _flash_region(flash, res)
    if (m0, m1) != (0xC4CFC3D8, 0xD3C5D2D8):
        raise FirmwareError("unexpected firmware layout")
    rel = lambda a: a - bank + 0x2000
    return end, [(rel(bank), s0, c0), (rel(res), s1, c1)]


def _slot_ok(flash, slot):
    s = bytes(flash[slot:slot + 0x1000])
    h = lfsr(s[:0x40], MAGIC_LVMG)
    if crc16(h[:62]) != struct.unpack_from("<H", h, 62)[0] or h[0] != 0x5A or h[4:8] != b"EPIC":
        return False
    down = s[0xC0:0x100]
    return down[:4] == DOWN_TAG and sum(down) % 256 == 0


def check_backup(flash):
    """Look at a full flash backup. Returns (findings [(ok, message)], plan or None).
    plan = (slot, bank, boot area 4 KB) for the firmware to build from."""
    from . import startup
    res, plan = [], None
    if len(flash) != FLASH_SIZE:
        res.append((False, f"size is {len(flash)} bytes; a full backup is {FLASH_SIZE} bytes"))
        return res, None
    res.append((True, "size is a full 1 MB backup"))
    stub = next((s for s in BANKS if startup.is_stub(bytes(flash[s:s + 0x1000]))), None)
    for slot, bank in BANKS.items():
        raw = bytes(flash[slot:slot + 0x1000])
        if slot == stub:
            res.append((True, f"startup slot {slot:#06x}: recovery routine from the backup step"))
            continue
        empty = raw == b"\xff" * 0x1000
        if not empty and not _slot_ok(flash, slot):
            res.append((True, f"startup slot {slot:#06x}: not a firmware slot"))
            continue
        if empty and stub is None:
            res.append((True, f"startup slot {slot:#06x}: empty"))
            continue
        try:
            _, entries = _firmware(flash, bank)
        except FirmwareError as e:
            res.append((False, f"startup slot {slot:#06x}: its firmware at {bank:#x} is damaged ({e})"))
            continue
        if empty:                     # backup step: rebuild the startup slot from the firmware itself
            s = bytes(flash[stub:stub + 0x1000])
            model, ver = s[0xC4:0xD4], struct.unpack_from("<H", s, 0xE4)[0]
            mac = s[startup.MAC_AT:startup.MAC_AT + 6]
            raw = startup.make_slot(startup.slot_data(entries, model, ver, mac))
            res.append((True, f"firmware at {bank:#x}, every block checks out (startup slot {slot:#06x} "
                              "generated from it)"))
        else:
            res.append((True, f"startup slot {slot:#06x}: firmware at {bank:#x}, every block checks out"))
        if plan is None:
            plan = (slot, bank, raw)          # the chip starts slot 0x0 first
    if plan is None:
        res.append((False, "no complete firmware in this backup"))
    return res, plan


def _header(model_id, version, regions_len):
    recs = [(0xCFC6CEC9, b"EPIC" + struct.pack("<I3I", 1, *EPIC_WORDS) + model_id
             + struct.pack("<I4H", version, 0, 0, 0, 0)),
            (0x00D6C5C4, struct.pack("<3I", 0x10, 0x01000101, 0x5000)),
            (0x00D9C5CB, struct.pack("<2I", 0x01000000, 0x092EE3EA)),
            (0x00C3D0D5, struct.pack("<I", 2) + model_id + bytes(8)),
            (0xC1D4C1C4, struct.pack("<6I", 0x200, regions_len, 0x200 + regions_len,
                                     0x400 + regions_len, 0x100, 0x100))]
    h = bytearray(BLOCK)
    h[0:4] = b"FOT\x00"
    struct.pack_into("<I", h, 4, 0x200 + regions_len + 0x200 + 0x1000 - 8)
    o = 8
    for tag, data in recs:
        struct.pack_into("<II", h, o, tag, len(data)); h[o + 8:o + 8 + len(data)] = data
        o += 8 + len(data)
    h[0x100:0x100 + len(HDR_KEEP_MAC)] = HDR_KEEP_MAC
    return h


def package_from_backup(flash):
    """Update package for the firmware in a full flash backup (no vendor file needed)."""
    from . import startup
    findings, plan = check_backup(flash)
    if plan is None:
        raise FirmwareError("; ".join(m for ok, m in findings if not ok) or "no firmware in this backup")
    slot, bank, boot = plan
    end, _ = _firmware(flash, bank)
    regions = bytes(flash[bank:end])
    boot = bytearray(boot)
    boot[startup.MAC_AT:startup.MAC_AT + 6] = bytes(6)   # the controller keeps its own address
    model = bytes(boot[0xC4:0xD4])
    version = struct.unpack_from("<H", boot, 0xE4)[0]
    h = _header(model, version, len(regions))
    p = bytearray(h + regions + h + boot)
    fix_checksums(p)
    return Package(p, model, version), slot


BUILD_STAMP_AT = 0x30          # in the DOWN block: unused bytes, kept in the checksum


def rebuild(pkg, code, model_id, version, own_startup=False, stamp=None):
    """New Package with patched code, model ID and version. Returns the Package.
    own_startup: replace the vendor startup code in the startup slot with ours (startup.py),
    which adds Turbo-at-power-on recovery mode. The slot's data area is kept as it is."""
    p = bytearray(pkg.data)
    xcod, _, _, boot = regions(p)
    encrypt_region(p, xcod, code, XCOD_KEY)
    # region table (encrypted with a key derived from its own CRC) stores the code CRC
    rtc = struct.unpack_from("<H", p, boot + 0x80)[0]
    rt = bytearray(lfsr(bytes(p[boot + 0x40:boot + 0x80]), MAGIC_XAPP ^ (0x10001 * rtc)))
    struct.pack_into("<H", rt, 0x0C, crc16(code))
    nrt = crc16(bytes(rt))
    p[boot + 0x40:boot + 0x80] = lfsr(bytes(rt), MAGIC_XAPP ^ (0x10001 * nrt))
    struct.pack_into("<H", p, boot + 0x80, nrt)
    for off in _model_offsets(p):
        p[off:off + 16] = model_id
    for off in _version_offsets(p):
        struct.pack_into("<H", p, off, version)
    if stamp is not None:
        # Every build gets its own stamp, so the controller never mistakes it for the firmware it
        # already has (it refuses an update whose startup area matches the installed one).
        struct.pack_into("<I", p, boot + 0xC0 + BUILD_STAMP_AT, stamp & 0xFFFFFFFF)
    if own_startup:
        from . import startup
        p[boot:boot + 0x1000] = startup.make_slot(bytes(p[boot + 0x40:boot + 0x400]))
    fix_checksums(p)
    out = Package(p, model_id, version)
    if pkg.is_exe:
        c = bytearray(pkg.container)
        f = pkg.fot_offset
        c[f - 0x20:f - 0x10] = model_id
        struct.pack_into("<H", c, f - 0x10, version)
        c[f:f + len(p)] = p
        out.container, out.fot_offset = bytes(c), f
    return out


def verify(pkg):
    """Run every integrity check. Returns a list of (ok, message)."""
    p, res = bytes(pkg.data), []

    def chk(cond, msg):
        res.append((bool(cond), msg))

    chk(p[:4] == b"FOT\x00", "package signature")
    chk(crc16(p[:0xFE]) == struct.unpack_from("<H", p, 0xFE)[0], "header self-checksum")
    chk(len(p) % BLOCK == 0, f"size {len(p)} bytes = {len(p) // BLOCK} blocks")
    chk(p[0x24:0x34] == pkg.model_id, "model ID inside the package")
    chk(struct.unpack_from("<H", p, 0x34)[0] == pkg.version, f"version inside the package = {vstr(pkg.version)}")
    try:
        xcod, xres, copy, boot = regions(p)
        code = decrypt_region(p, xcod, XCOD_KEY)
        chk(True, f"all {len(code) // BLOCK} code blocks decrypt with valid checksums")
        res_plain = decrypt_region(p, xres, 0)
        chk(True, f"all {len(res_plain) // BLOCK} resource blocks decrypt with valid checksums")
    except FirmwareError as e:
        chk(False, str(e))
        return res
    hdr = lfsr(p[boot:boot + 0x40], MAGIC_LVMG)
    chk(crc16(hdr[:62]) == struct.unpack_from("<H", hdr, 62)[0], "flash boot header")
    rtc = struct.unpack_from("<H", p, boot + 0x80)[0]
    rt = lfsr(p[boot + 0x40:boot + 0x80], MAGIC_XAPP ^ (0x10001 * rtc))
    chk(crc16(rt) == rtc, "region table")
    chk(struct.unpack_from("<H", rt, 0x0C)[0] == crc16(code), "region table: code checksum")
    chk(struct.unpack_from("<H", rt, 0x1C)[0] == crc16(res_plain), "region table: resources checksum")
    want = (crc16(p[boot:boot + 0x200]), crc16(p[boot + 0x200:boot + 0x400]),
            crc16(p[0x200:copy]), crc16(p[boot:boot + 0x1000]))
    chk(struct.unpack_from("<4H", p, 0x38) == want, "package header checksums")
    chk(p[copy:copy + 0x200] == p[:0x200], "header copy matches")
    down = p[boot + 0xC0:boot + 0x100]
    chk(down[:4] == DOWN_TAG and sum(down) % 256 == 0, "startup check block sums to zero")
    if pkg.is_exe:
        f = pkg.fot_offset
        chk(pkg.container[f - 0x20:f - 0x10] == pkg.model_id, "updater .exe carries the same model ID")
    return res
