#!/usr/bin/env python3
"""
recovery-mode.py - put an SP5248LED controller (NYXI Chaos / ECHTPower Wireless Pro) into the chip's
USB recovery mode on purpose, take a full flash backup there, and take it back out again.
No vendor files are used or needed: the small update package below is generated here.

    sudo python3 recovery-mode.py enter                 # controller in update mode (hold L3, plug in)
    sudo python3 recovery-mode.py dump BACKUP.bin       # controller in recovery mode
    sudo python3 recovery-mode.py leave --backup BACKUP.bin
    python3 recovery-mode.py status

What "enter" sends: a 9 KB update package made of
  * 4 KB of filler for the spare firmware area,
  * a 4 KB startup slot holding only our 88-byte routine (source: recovery_entry.S): if Turbo is
    held at power-on it starts the chip's own USB recovery loader (ROM 0x80CA2); otherwise it
    returns to the chip, which then starts your firmware exactly as before.
  * deliberately wrong checksums, so the controller stops the update with error 11 right after
    writing the slot and BEFORE it would erase anything of the current firmware.
The controller only lands in recovery mode if the new slot was written to the first position
(0x0). If your controller currently starts from 0x0, the slot lands in 0x1000 instead, the
controller keeps starting normally, and this script tells you what to do.

"leave" erases only our 4 KB startup slot, and only if it is byte-for-byte ours and the other
slot is a valid, complete startup slot. Needs gamepad-updater.py and bt-flash.py in this folder.
"""
import argparse, datetime, hashlib, importlib.util, os, struct, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name, file):
    path = os.path.join(HERE, file)
    if not os.path.exists(path):                      # the app ships them as gamepad_updater.py etc.
        path = os.path.join(HERE, file.replace("-", "_"))
    if not os.path.exists(path):
        sys.exit(f"{file} must be in the same folder as this script")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


GU = _load("gamepad_updater", "gamepad-updater.py")
BT = _load("bt_flash", "bt-flash.py")
crc16, lfsr = BT.crc16, BT.lfsr

# ------------------------------------------------------------------ the generated package
LVMG = 0x474D564C
# recovery_entry.S, assembled for 0x10800 (rv32im). Turbo = PB5, active low.
STUB = bytes.fromhex(
    "832200650323c0648323c06513ee02022328c065136e03022326c06513ee0302232ec065374e0000"
    "130efeffe31e0efe032e80642328506423266064232e7064137e0e0263180e00b7120800938222ca"
    "6780020067800000")
MODELS = {bytes.fromhex("a1ca51da724cb6103658c05d7d4e2070"): "NYXI Chaos",
          bytes.fromhex("a1ca51da724cb6103658c05d7d4e1999"): "ECHTPower Wireless Pro"}
# SHA-256 of the exact package per model, as tested in emulation; anything else is refused.
EXPECTED = {"NYXI Chaos": "fe5cc8a584d5658d1ce491aeef78c1777a7e219ffe6888524b5a246790826805",
            "ECHTPower Wireless Pro": "a418809388ac1d5b68330724140a342113d078d422b032ffb6702a86ffdfdfb2"}
SLOT_SHA = "46b0055513d94d87b5bd2a8f9eb821f9d5518a38708cb872f8bde6979159c8b8"
# startup.c (our own startup routine), built for 0x10800 with clang -Os, rv32imc. It does the
# same job as the vendor's routine (checked side by side in an emulator of the chip's ROM) and
# starts recovery mode first if Turbo is held.
STARTUP = bytes.fromhex(
    "6f004000011106ce22cc26ca4ac84ec6832500650326c0640325c06593e605022328d064936606022326d06493660502"
    "232ed06402c4a246b18289e6a246850636c4d5bf832680642328b0642326c06493f50602232ea06491e5371508001305"
    "25ca029549658345b5047d466366b60093050002a305b504232400502328000413050020232aa004232c000437a52400"
    "130505f0232ea00405452328a004032500041375051065dd032540064d9921052322a0060d452328a00a370508001305"
    "c507029541651d052320a05437150100130505bfb7450800f105829549658345b504130610026366b60093052002a305"
    "b50420417c45930504081305610009468146014782975dc1035561009305040413160501518d49667c46b74650509386"
    "8615a98e1305060a41677d171306000482972dcd0325403483556100420541816396a506c9641385040fb74508009386"
    "050413068002814582963745050023280500232a0500fc449305040c13850406130600048146014782970dc9a850b7d5"
    "d7ce938545fc6313b5020145c965138605069385050a834606001307160036953a86e31ab7fe1375f50f09c90145f240"
    "6244d2444249b24905618280c96583d645071396f60079752a963745050050c919c491c6b746050090ca23aa06001386"
    "050a9385050e14491842ba9614c24106e31bb6fe49658345b504130620026366b60093053002a305b5040324050a37c5"
    "cfc49305853d228597000000e780801e51d537050800130545060295c96423a4a41097000000e7804024376581c41305"
    "154023a4a4101305040123a2a41003a5440e229523a0a41003c5b4049305300263e6a50013054002a385a40403a50410"
    "83a5441003a68410854697000000e78080280dd549658325450bd9c10345e50b8545631fb50649658345b50413064002"
    "6366b60093055002a305b5040324050b37d5c5d39305852d228597000000e7806014e30505ee1305040149662328a610"
    "0325460e22952326a6100345f60b230aa6100345b6049305500263e6a50013056002a305a6040325c610832506118346"
    "f60b014697000000e780e01fe30005ea29452324a006032500051375052065dd49640345a4048d456365b5006844232e"
    "a40e456513050580232aa40e416913050960b74908009386090493053002130600209304002082960345b40493056002"
    "63e7a500496593057002a305b50423280004232a9004232a000c232c900c1305a05a232ea006829949651305050f9385"
    "c902829523200054232c00562322005423240054130500022320a03023220030232400302326003005452324a0509700"
    "0000e780c01c0325405f1365c500232aa05e0325803b33652501232ca03a0565232005882322058837050010029501a0"
    "2326a004032500041375051065dd8280411106c622c426c2c964fc442e84aa851385040e414681460147829721c903a5"
    "040e6314850449658355c50e4146639ec502c165fd152322b0349305050e1305e50e03c60500938615002320c034b685"
    "e399a6fe03254034c96583d5e50e420541812d8d1335150011a00145b240224492444101828041112304a10093568500"
    "a304d1009305a100135605012305c10013578501a305e1002306e100a306c1001306e1002307d100a307a10015651305"
    "55552322a034280083460500130715002320d0343a85e319c7fe032540342d661306a6aa2322c034100883c605001387"
    "15002320d034ba85e319c7fe832540344205c205c1814d8d856523a0a58841018280011106ce22cc26ca4ac84ec652c4"
    "56c2c96a83a48a0eb689328a2a8983a7ca04138404e013558400aa9513052100094681460147829721c10355210093b5"
    "190033454501fd15b3f6a50083a7ca04b305240113977400418313858a1113060020829711c903254034835521004205"
    "41812d8d13351500f2406244d2444249b249224a924a05618280011106ce22cc26ca4ac8032500658325c06403260066"
    "936605082328d06493e605082326d064936606082320d06602c0824625476369d700a946024705073ac00247e36cd7fe"
    "032980642328a0642326b0642320c0660565130525a0232aa05e02c0024505486369a8000945824585052ec08245e3ec"
    "a5fe0a84b705000409468d482547a947b704000137050010232cb05e02c6b2466368d800b246850636c6b246e3ecc6fe"
    "232a105f02c6b2466368d700b246850636c6b246e3ecf6fe8326c05f2300d4000504a695232ac05ee390a5fc02c63245"
    "854563e9a5000945b24585052ec6b245e3eca5fe232a005e374508009306050437450500414637440500814582960345"
    "110083450100034621008346310022054d8d4206e206558e518d08c00345510083454100137609082a062205d18d4d8d"
    "856523a2a5880345a1009305c003631db5000345b100930520096317b5003745050085452302b500f2406244d2444249"
    "05618280")
STARTUP_SHA = "d215e561776de60e52d2424e9b50a2a29a9f4d6b8acfa9020097e5fa9bac3654"
EPIC_WORDS = (0xD6A1BC01, 0x8768F5AA, 0xC297C1BA)   # word 3 must match what the chip reports
FILLER = 0x1000


def make_slot(code, data=None):
    """4 KB startup slot the ROM accepts: header, optional data area (0x40-0x3FF), code from 0x400."""
    n = (len(code) + 0x1FF) // 0x200 * 0x200
    plain = code.ljust(n, b"\x00")
    bcrc = crc16(plain)
    hdr = bytearray(0x40)
    hdr[0:4] = bytes([0x5A, 0x01, 0x00, 0xA5])
    hdr[4:12] = b"EPIC" + bytes([1, 0, 0, 0])
    struct.pack_into("<IIIIH", hdr, 12, 0x10800, 0x10800, 0x400, n, bcrc)
    struct.pack_into("<H", hdr, 62, crc16(bytes(hdr[:62])))
    slot = bytearray(b"\xff" * 0x1000)
    slot[0:0x40] = lfsr(bytes(hdr), LVMG)
    if data is not None:
        slot[0x40:0x400] = data
    for i in range(0, n, 0x200):
        slot[0x400 + i:0x600 + i] = lfsr(plain[i:i + 0x200], LVMG ^ (0x10001 * bcrc) ^ (i // 0x200 + 1))
    return bytes(slot)


def startup_slot():
    return make_slot(STUB)


def trigger_package(model):
    regions, slot = b"\xff" * FILLER, startup_slot()
    crcs = [crc16(slot[:0x200]), crc16(slot[0x200:0x400]), crc16(regions) ^ 0xFFFF, crc16(slot) ^ 0xFFFF]
    epic = b"EPIC" + struct.pack("<I3I", 1, *EPIC_WORDS) + model + struct.pack("<I4H", 0, *crcs)
    recs = [(0xCFC6CEC9, epic),
            (0x00D6C5C4, struct.pack("<3I", 0x10, 0x01000101, 0x5000)),
            (0x00D9C5CB, struct.pack("<2I", 0x01000000, 0x092EE3EA)),
            (0x00C3D0D5, struct.pack("<I", 2) + model + bytes(8)),
            (0xC1D4C1C4, struct.pack("<6I", 0x200, len(regions), 0x200 + len(regions),
                                     0x400 + len(regions), 0x100, 0x100))]
    h = bytearray(0x200)
    h[0:4] = b"FOT\x00"
    struct.pack_into("<I", h, 4, 0x400 + len(regions) + len(slot) - 8)
    o = 8
    for tag, data in recs:
        struct.pack_into("<II", h, o, tag, len(data)); h[o + 8:o + 8 + len(data)] = data
        o += 8 + len(data)
    struct.pack_into("<H", h, 0xFE, crc16(bytes(h[:0xFE])))
    return bytes(h) + regions + bytes(h) + slot


def rom_accepts(slot):
    """The checks the chip's ROM makes before it runs a startup slot."""
    h = lfsr(slot[:0x40], LVMG)
    if crc16(h[:62]) != struct.unpack_from("<H", h, 62)[0] or h[0] != 0x5A or h[4:8] != b"EPIC":
        return False
    _, _, _, _, off, size, bcrc = struct.unpack_from("<4s8sIIIIH", h, 0)
    code = b"".join(lfsr(slot[o:o + 512], LVMG ^ (0x10001 * bcrc) ^ ((o - off) // 512 + 1))
                    for o in range(off, off + size, 512))
    return crc16(code) == bcrc



# ------------------------------------------------------------------ slot data (generated)
# Layout constants of this controller family's startup slots (not code). The firmware table and
# the DOWN block are computed from the firmware itself; the Bluetooth address comes from the device.
T_82 = bytes.fromhex(  # slot 0x82-0xBF: 'carry over' marker for the Bluetooth address
    "0000cbd0930137e04f000600000000000000000000000000000000000000000000000000000000000000000000000000"
    "0000000000000000000000000000")
T_DOWN = bytes.fromhex(  # slot 0xC0-0xFF: DOWN block layout (model, bank, version set per controller)
    "c4cfd7cea1ca51da724cb6103658c05d7d4e199910000101000000000000000000000000690000000000000000000000"
    "0000000000000000000000000000000b")
T_INFO = bytes.fromhex(  # slot 0x100-0x231: settings block (Bluetooth address at 0x14F filled per controller)
    "494e464f01002201000000000000009d0000000006000000000000000006031e000506001a1a084101090802060d0042"
    "542d424f58000000000000000000000000000000000000000000000000000000000000000002ff000100070705370400"
    "040000200142542d50686f746f00000000000000000000000000000000000000000000000010004c452d52656d6f7465"
    "720000000000000000000000000000000000000000000000000d0000640000000101240003040000f1c4010080112000"
    "00020908000700010205070e000107050c0e00020b0a0c0e09080f1007050000020b0a0c0e09080f1007050000161700"
    "00000206040c0e1000ff7f0000001a190002010aff00401504ff0000aa0a000000aa0600006003030600000202560000"
    "0202560000020256000002025600aa000600")
T_HDR100 = bytes.fromhex(  # update header 0x100-0x147: 'keep the device's Bluetooth address' record
    "01684f010000060337e0000000000000000098b6e9325cf70000000000000000000098b6e90000000000000000000000"
    "00000000000000000000000000000000000098b6e9ffffff")
XCOD_KEY, XAPP = 0xC4816401, 0x50504158
MAC_AT = 0x14F


def region_info(flash, addr):
    """Firmware region at addr: (magic, data offset, data size, CRC16 of the plain data). Checks every block."""
    magic, doff, dsize, hs, hc = struct.unpack_from("<IIIHH", flash, addr)
    if hs != 0x10 or crc16(flash[addr:addr + 14]) != hc:
        raise ValueError(f"no firmware region at {addr:#x}")
    key = XCOD_KEY if magic == 0xC4CFC3D8 else 0
    nb = (dsize + 0x1FF) // 0x200
    crcs = struct.unpack_from(f"<{nb}H", flash, addr + 16)
    plain = bytearray()
    for i in range(nb):
        o = addr + doff + i * 0x200
        blk = lfsr(flash[o:o + 0x200], key ^ crcs[i])
        if crc16(blk, i + 1) != crcs[i]:
            raise ValueError(f"firmware block {i} at {o:#x} is damaged")
        plain += blk
    return magic, doff, dsize, crc16(bytes(plain))


def firmware_extent(flash, bank):
    m0, off0, size0, _ = region_info(flash, bank)
    res = bank + off0 + size0
    m1, off1, size1, _ = region_info(flash, res)
    return res + off1 + (size1 + 0x1FF) // 0x200 * 0x200


def slot_data(flash, slot, model, version, mac):
    """Data area (slot 0x40-0x3FF) for the firmware in bank A (slot 0) or bank B (slot 0x1000)."""
    bank = 0x2000 if slot == 0 else 0x80000
    m0, off0, size0, crc0 = region_info(flash, bank)
    res = bank + off0 + size0
    m1, off1, size1, crc1 = region_info(flash, res)
    if m0 != 0xC4CFC3D8 or m1 != 0xD3C5D2D8:
        raise ValueError("unexpected firmware regions")
    rel = lambda a: a - bank + 0x2000
    rt = bytearray(0x40)
    struct.pack_into("<IIIHBB", rt, 0x00, rel(bank), size0, 0, crc0, 0, 1)
    struct.pack_into("<IIIHBB", rt, 0x10, rel(res), size1, 0, crc1, 1, 1)
    rtc = crc16(bytes(rt))
    d = bytearray(0x3C0)
    d[0x00:0x40] = lfsr(bytes(rt), XAPP ^ (0x10001 * rtc))
    struct.pack_into("<H", d, 0x40, rtc)
    d[0x42:0x80] = T_82
    d[0x80:0xC0] = down_block(model, version)
    d[0xC0:0xC0 + len(T_INFO)] = T_INFO
    d[MAC_AT - 0x40:MAC_AT - 0x40 + 6] = mac
    return bytes(d)


def down_block(model, version):
    down = bytearray(T_DOWN)
    down[4:20] = model
    struct.pack_into("<H", down, 0x14, 0x10)
    struct.pack_into("<H", down, 0x24, version)
    down[0x3F] = (down[0x3F] - sum(down)) % 256
    return bytes(down)


def complete_trigger(model, version):
    """Generated update that finishes: Turbo routine + model/version + settings block in the new slot.
    The controller carries its own Bluetooth address into it and erases its old startup slot."""
    d = bytearray(0x3C0)
    d[0x80:0xC0] = down_block(model, version)
    d[0xC0:0xC0 + len(T_INFO)] = T_INFO
    slot = make_slot(STUB, bytes(d))
    regions = b"\xff" * FILLER
    crcs = [crc16(slot[:0x200]), crc16(slot[0x200:0x400]), crc16(regions), crc16(slot)]
    epic = b"EPIC" + struct.pack("<I3I", 1, *EPIC_WORDS) + model + struct.pack("<I4H", 0, *crcs)
    h = bytearray(trigger_package(model)[:0x200])
    h[0x10:0x10 + len(epic)] = epic
    h[0x100:0x100 + len(T_HDR100)] = T_HDR100
    struct.pack_into("<H", h, 0xFE, crc16(bytes(h[:0xFE])))
    return bytes(h) + regions + bytes(h) + slot

# ------------------------------------------------------------------ logging
def owner():
    """The user who started us through sudo or pkexec, so files we create are theirs."""
    uid = os.environ.get("SUDO_UID") or os.environ.get("PKEXEC_UID")
    if not uid:
        return None
    import pwd
    pw = pwd.getpwuid(int(uid))
    return pw.pw_uid, pw.pw_gid, pw.pw_dir


def give_back(path):
    o = owner()
    if o:
        os.chown(path, o[0], o[1])


class Log:
    def __init__(self, kind):
        stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
        folder = os.getcwd()
        if os.environ.get("PKEXEC_UID") and owner():        # started by the app: keep logs in the user's cache
            folder = os.path.join(owner()[2], ".cache", "nyxi-tool")
            os.makedirs(folder, exist_ok=True)
            give_back(folder)
        self.path = os.path.join(folder, f"recovery-mode-{stamp}-{kind}.log")
        self.f = open(self.path, "w")
        self(f"recovery-mode.py {kind}, {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}")

    def __call__(self, s=""):
        print(s); self.f.write(s + "\n"); self.f.flush()

    def close(self):
        self.f.close()
        give_back(self.path)
        print(f"\nLog saved: {self.path}")


def mode_now():
    if GU.rom_loader_present():
        return "recovery"
    if GU.find_devices():
        return "update"
    for _bus, v, p, _prod in GU.usb_devices():
        if (v, p) in GU.GAMEPAD_IDS:
            return "normal"
    return None


def status():
    m = mode_now()
    print({"recovery": "RECOVERY MODE ('Generic Bootloader'): dump / leave can run",
           "update": "UPDATE MODE ('Gamepad Updater'): enter can run",
           "normal": "running normally",
           None: "no controller found on USB"}[m])


# ------------------------------------------------------------------ enter
def enter(assume_yes, complete=False):
    log = Log("enter-complete" if complete else "enter")
    devs = []
    for _ in range(20):                              # it may still be settling after being plugged in
        devs = GU.find_devices()
        if devs:
            break
        time.sleep(0.5)
    if len(devs) != 1:
        sys.exit("Put exactly one controller in update mode first: turn it off, hold L3, plug it in.")
    _sb, node = devs[0]
    dev = GU.open_exclusive(node)                    # frees it from the desktop's automounter first
    r = dev.info()
    model, ver = bytes(r[:16]), struct.unpack_from("<H", r, 16)[0]
    name = MODELS.get(model)
    log(f"Controller in update mode on {node}: model ID {model.hex()} ({name or 'unknown'}), firmware {GU.vstr(ver)}")
    if not name:
        sys.exit("Unknown model ID; this script only supports the NYXI Chaos and ECHTPower Wireless Pro.")
    if complete:
        pkg = complete_trigger(model, ver)
        slot = pkg[-0x1000:]
        h = pkg[:0x200]
        crcs = struct.unpack_from("<4H", h, 0x38)
        checks = [("Turbo routine is the tested one", make_slot(STUB)[0x400:] == slot[0x400:]),
                  ("chip ROM would accept the startup slot", rom_accepts(slot)),
                  ("checksums all correct (this update is meant to finish)",
                   crcs == (crc16(slot[:0x200]), crc16(slot[0x200:0x400]), crc16(pkg[0x200:0x200 + FILLER]), crc16(slot))),
                  ("header self-checksum", crc16(h[:0xFE]) == struct.unpack_from("<H", h, 0xFE)[0])]
    else:
        pkg = trigger_package(model)
        slot = pkg[-0x1000:]
        checks = [("package is exactly the one tested in emulation", hashlib.sha256(pkg).hexdigest() == EXPECTED[name]),
                  ("startup slot is exactly the tested one", hashlib.sha256(slot).hexdigest() == SLOT_SHA),
                  ("chip ROM would accept the startup slot", rom_accepts(slot))]
    for text, good in checks:
        log(f"   [{' OK ' if good else 'FAIL'}] {text}")
    if not all(c[1] for c in checks):
        sys.exit("Self-check failed; nothing was sent.")

    if complete:
        log("\nThis sends a 9 KB generated update that FINISHES: the controller writes 4 KB of filler into")
        log("its spare firmware area and our Turbo routine into its spare startup slot, then erases its")
        log("current startup slot (4 KB) and restarts into recovery mode. The firmware itself and your")
        log("settings are not touched. Afterwards run 'dump' and then 'rebuild', which writes a new")
        log("startup slot so the controller starts its own firmware again.")
    else:
        log("\nThis sends a 9 KB generated package. The controller will write 4 KB of filler into its")
        log("spare firmware area and our startup slot into its spare startup slot, then stop with")
        log("error 11 before erasing anything. Your current firmware and settings stay as they are.")
    if not assume_yes and input("Type 'enter' to send it: ").strip() != "enter":
        dev.close(); sys.exit("Cancelled; nothing was sent.")

    blocks = [pkg[i:i + 0x200] for i in range(0, len(pkg), 0x200)]
    for i, blk in enumerate(blocks):
        try:
            dev.write_block(blk)
            if i == 0:
                st = dev.status()[0]
                if st:
                    log(f"   [FAIL] the controller refused the header (error {st}). Nothing was written.")
                    log("   Unplug, turn it off, and send me this log.")
                    dev.close(); log.close(); sys.exit(1)
                log("   [ OK ] header accepted")
        except GU.ScsiError as e:
            if complete and i == len(blocks) - 1:
                log("   [ OK ] last block sent; the controller finished the update and restarted (normal)")
                log("\nNext: wait; it should appear as 'Generic Bootloader' (recovery mode) by itself.")
                watch(log, timeout=60)
                log.close(); return
            log(f"   [FAIL] transfer stopped at block {i + 1}/{len(blocks)}: {e}")
            log("   Nothing of the current firmware is erased by a cut-off transfer. Unplug, turn the")
            log("   controller on normally (without Turbo) and check it works, then send me this log.")
            log.close(); sys.exit(1)
    try:
        st = dev.status()[0]
    except GU.ScsiError:
        st = None
    dev.close()
    if complete:
        log("   [ OK ] all blocks sent" + ("" if st in (None, 0) else f" (status {st})"))
        log("\nNext: the controller restarts into recovery mode by itself. If it does not, unplug it and")
        log("plug it back in (Turbo not needed).")
        watch(log, timeout=60)
        log.close(); return
    if st == 11:
        log(f"   [ OK ] all {len(blocks)} blocks sent; the controller stopped with error 11 as intended")
    elif st == 0:
        log("   [WARN] the controller reported success, which was not expected. Do not continue;")
        log("   send me this log before doing anything else.")
        log.close(); sys.exit(1)
    else:
        log(f"   [WARN] the controller reported error {st} instead of 11. Do not continue; send me this log.")
        log.close(); sys.exit(1)

    log("\nNext:")
    log("  1. Unplug the cable. If any light stays on, hold Home until everything goes dark.")
    log("  2. Hold Turbo, and keep holding it while you plug the cable back in.")
    log("  3. Let go of Turbo once this script reports what it sees (up to 3 minutes).")
    watch(log)
    log.close()


def watch(log, timeout=180):
    t0 = time.time()
    print("   waiting for the controller to leave update mode ...", flush=True)
    while mode_now() == "update" and time.time() - t0 < timeout:
        time.sleep(0.5)
    print("   waiting for it to come back ...", flush=True)
    while time.time() - t0 < timeout:
        m = mode_now()
        if m:
            time.sleep(2)                     # let it settle
            m = mode_now() or m
            break
        time.sleep(0.5)
    else:
        log("   Nothing seen. Run: python3 recovery-mode.py status")
        return
    if m == "recovery":
        log("   [ OK ] RECOVERY MODE reached ('Generic Bootloader').")
        log("   Next: sudo python3 recovery-mode.py dump my_backup.bin")
    elif m == "normal":
        log("   The controller started normally, so the recovery slot is not in the first position.")
        log("   Either Turbo was not held at power-on, or this controller currently starts from the")
        log("   first slot, which put our slot in the second one. Nothing was lost either way.")
        log("   Try once more: unplug, turn it off, hold Turbo, plug in, and run 'status'.")
        log("   If it still starts normally: flash one normal update (for example a build from the")
        log("   app), which moves the firmware to the other slot, then run 'enter' again.")
    else:
        log("   It is back in update mode. Unplug it, turn it fully off, then hold Turbo and plug in.")


# ------------------------------------------------------------------ dump / leave
def slots_report(log, img):
    ours = startup_slot()
    info = {}
    for o in (0, 0x1000):
        s = img[o:o + 0x1000]
        code = s[0x400:]
        if s == ours:
            info[o] = "ours"
        elif rom_accepts(s) and code == make_slot(STUB)[0x400:]:
            info[o] = "ours+data"                     # Turbo routine from 'enter --complete'
        elif rom_accepts(s) and code[:len(STARTUP)] and s[0x400:0x400 + 0x800] == make_slot(STARTUP)[0x400:0xC00]:
            info[o] = "startup"                       # our startup routine running the firmware
        elif s == b"\xff" * 0x1000:
            info[o] = "empty"
        else:
            problem = BT.check_boot_area(s)
            info[o] = "firmware" if not problem else f"invalid ({problem})"
        log(f"   startup slot {o:#06x}: {info[o]}")
    return info


def dump(path, then_leave, keep=False, then_rebuild=False, replace=False):
    if os.path.exists(path) and not replace:
        sys.exit(f"{path} already exists; choose a new name. Nothing was read or written.")
    log = Log("dump")
    node = BT.find()
    if not node:
        sys.exit("No 'Generic Bootloader' drive found. Check with: python3 recovery-mode.py status")
    dev, size = BT.connect(node)
    if not size:
        sys.exit("Unknown flash size; stopping. Nothing was written.")
    log(f"Flash: {size} bytes. Reading it until two reads agree, so the copy is exact ...")
    try:
        a = BT.read_stable(dev, 0, size)
    except BT.Gone:
        raise
    except BT.Failed as e:
        log(f"   [FAIL] {e}; the backup is not reliable. Replug and try again.")
        log.close(); sys.exit(1)
    BT.save_file(path, a)                 # replaces an older file only once the new one is complete
    give_back(path)
    log(f"   [ OK ] saved {path}, SHA-256 {hashlib.sha256(a).hexdigest()}")
    info = slots_report(log, a)
    if sorted(info.values()) == ["empty", "ours+data"]:
        if then_rebuild:
            log("   Layout after 'enter --complete': writing the startup slot so the firmware starts again.")
            rebuild_with(log, dev, a, True)
        else:
            log("   This is the layout after 'enter --complete'. Next, to make the firmware start again:")
            log(f"   sudo python3 recovery-mode.py rebuild --backup {path}")
    elif sorted(info.values()) == ["firmware", "ours"]:
        log("   This is the expected layout: your firmware's slot plus our recovery slot.")
        if then_leave or (not keep and input("Type 'leave' to remove the recovery slot now (recommended): ").strip() == "leave"):
            leave_with(log, dev, a)
        else:
            log("   Left as it is. Later: sudo python3 recovery-mode.py leave --backup " + path)
    else:
        log("   Not the expected layout, so nothing will be erased. Send me this log.")
    log.close()


def leave(backup):
    log = Log("leave")
    with open(backup, "rb") as f:
        bk = f.read()
    node = BT.find()
    if not node:
        sys.exit("No 'Generic Bootloader' drive found. Check with: python3 recovery-mode.py status")
    dev, size = BT.connect(node)
    if size != len(bk):
        sys.exit(f"Backup is {len(bk)} bytes but the flash is {size}; is it this controller's backup?")
    now = BT.read(dev, 0, size)
    changed = [o for o in range(0, size, 0x1000) if now[o:o + 0x1000] != bk[o:o + 0x1000]]
    if changed:
        sys.exit(f"The flash differs from {backup} in {len(changed)} sector(s); take a fresh dump first.")
    leave_with(log, dev, now)
    log.close()


def leave_with(log, dev, img):
    info = slots_report(log, img)
    ours = [o for o, v in info.items() if v == "ours"]
    other = [o for o, v in info.items() if v == "firmware"]
    if len(ours) != 1 or len(other) != 1:
        log("   Refusing: need exactly one recovery slot (ours) and one valid firmware slot.")
        return
    o = ours[0]
    live = BT.read(dev, 0, 0x2000)
    if live != img[:0x2000]:
        log("   Refusing: the startup area changed since it was read.")
        return
    log(f"   Erasing our recovery slot at {o:#06x} (4 KB) ...")
    if not BT.write_sector(dev, o, b"\xff" * 0x1000):
        log("   [FAIL] the slot did not read back empty. Do not unplug; send me this log.")
        return
    rest = BT.read(dev, 0, 0x2000)
    if rest[other[0]:other[0] + 0x1000] != img[other[0]:other[0] + 0x1000]:
        log("   [FAIL] the firmware slot changed. Do not unplug; send me this log.")
        return
    log("   [ OK ] recovery slot erased; your firmware's startup slot is unchanged.")
    log("   Unplug the controller, turn it on normally, and check it works.")


# ------------------------------------------------------------------ our startup routine (test)
def write_slot(log, dev, addr, data):
    if not BT.write_sector(dev, addr, data):
        log(f"   [FAIL] {addr:#06x} did not read back correctly. Do not unplug; send me this log.")
        return False
    log(f"   [ OK ] wrote and verified {addr:#06x}")
    return True


def try_startup(assume_yes):
    log = Log("try-startup")
    if hashlib.sha256(STARTUP).hexdigest() != STARTUP_SHA:
        sys.exit("Built-in startup routine is damaged; nothing was written.")
    node = BT.find()
    if not node:
        sys.exit("No 'Generic Bootloader' drive found. Check with: python3 recovery-mode.py status")
    dev, size = BT.connect(node)
    img = BT.read_stable(dev, 0, size)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    bpath = os.path.join(os.path.dirname(log.path), f"full-backup-before-startup-test-{stamp}.bin")
    BT.save_file(bpath, img)
    give_back(bpath)
    log(f"Full backup saved first: {bpath}")
    info = slots_report(log, img)
    if info[0x1000] != "firmware" or info[0] not in ("ours", "empty"):
        log("   This test needs: your firmware's startup slot at 0x1000, and our recovery slot (or nothing)")
        log("   at 0x0. That is not the case here, so nothing is written.")
        log.close(); return
    vendor = img[0x1000:0x2000]
    new = make_slot(STARTUP, vendor[0x40:0x400])
    checks = [("chip ROM would accept the new slot", rom_accepts(new)),
              ("firmware table, settings block and Bluetooth address copied unchanged", new[0x40:0x400] == vendor[0x40:0x400]),
              ("only the startup code changes", new[0x400:] != vendor[0x400:] and new[0x40:0x400] == vendor[0x40:0x400])]
    for text, good in checks:
        log(f"   [{' OK ' if good else 'FAIL'}] {text}")
    if not all(c[1] for c in checks):
        log.close(); sys.exit("Self-check failed; nothing was written.")
    log("\nThis replaces the startup code in slot 0x1000 with our own (same firmware, same settings).")
    log("Slot 0x0 keeps (or gets) the Turbo recovery routine, which runs first on every power-on.")
    if not assume_yes and input("Type 'try' to write it: ").strip() != "try":
        log.close(); sys.exit("Cancelled; nothing was written.")
    if info[0] == "empty" and not write_slot(log, dev, 0, startup_slot()):
        log.close(); return
    if not write_slot(log, dev, 0x1000, new):
        log.close(); return
    log("\nUnplug, then turn the controller on normally (no Turbo). If it works as usual, our startup")
    log("routine is running your firmware. Holding Turbo while plugging in still gives recovery mode.")
    log(f"To undo: sudo python3 recovery-mode.py undo-startup --backup {bpath}")
    log.close()


def undo_startup(backup):
    log = Log("undo-startup")
    with open(backup, "rb") as f:
        bk = f.read()
    old = bk[0x1000:0x2000]
    if BT.check_boot_area(old):
        sys.exit("The backup has no valid startup slot at 0x1000; nothing was written.")
    node = BT.find()
    if not node:
        sys.exit("No 'Generic Bootloader' drive found. Check with: python3 recovery-mode.py status")
    dev, size = BT.connect(node)
    now = BT.read(dev, 0x1000, 0x1000)
    if now[0x40:0x400] != old[0x40:0x400]:
        sys.exit("Slot 0x1000 describes different firmware than the backup; nothing was written.")
    write_slot(log, dev, 0x1000, old)
    log("Your original startup slot is back. Unplug and turn the controller on.")
    log.close()


# ------------------------------------------------------------------ rebuild after a complete trigger
def find_stub_slot(img):
    for o in (0, 0x1000):
        if rom_accepts(img[o:o + 0x1000]) and img[o + 0x400:o + 0x1000] == make_slot(STUB)[0x400:]:
            return o
    return None


def rebuild(backup, assume_yes):
    log = Log("rebuild")
    with open(backup, "rb") as f:
        bk = f.read()
    node = BT.find()
    if not node:
        sys.exit("No 'Generic Bootloader' drive found. Check with: python3 recovery-mode.py status")
    dev, size = BT.connect(node)
    img = BT.read(dev, 0, size)
    if img != bk:
        sys.exit(f"The flash differs from {backup}; take the backup with 'dump' first. Nothing was written.")
    rebuild_with(log, dev, img, assume_yes)
    log.close()


def rebuild_with(log, dev, img, assume_yes):
    """Write a startup slot for the firmware, next to the Turbo routine left by 'enter --complete'."""
    s = find_stub_slot(img)
    if s is None:
        log("   No Turbo routine slot found (from 'enter --complete'); nothing to rebuild from.")
        return False
    t = 0x1000 - s
    if img[t:t + 0x1000] != b"\xff" * 0x1000:
        log(f"   Startup slot {t:#06x} is not empty; nothing was written.")
        return False
    down = img[s + 0xC0:s + 0x100]
    model, ver, mac = down[4:20], struct.unpack_from("<H", down, 0x24)[0], img[s + MAC_AT:s + MAC_AT + 6]
    log(f"Model ID {model.hex()} ({MODELS.get(model, 'unknown')}), firmware {GU.vstr(ver)}, "
        f"Bluetooth address {':'.join(f'{b:02X}' for b in mac)}")
    if model not in MODELS or mac in (bytes(6), b"\xff" * 6):
        log("   Model or Bluetooth address missing in the Turbo routine slot; nothing was written.")
        return False
    try:
        data = slot_data(img, t, model, ver, mac)
    except ValueError as e:
        log(f"   The firmware for slot {t:#06x} is not complete ({e}); nothing was written.")
        return False
    new = make_slot(STARTUP, data)
    checks = [("chip ROM would accept the new slot", rom_accepts(new)),
              ("startup routine is the tested one", hashlib.sha256(STARTUP).hexdigest() == STARTUP_SHA),
              ("every firmware block checked", True)]
    for text, good in checks:
        log(f"   [{' OK ' if good else 'FAIL'}] {text}")
    if not all(c[1] for c in checks):
        log("   Self-check failed; nothing was written.")
        return False
    if not assume_yes and input(f"Type 'rebuild' to write startup slot {t:#06x}: ").strip() != "rebuild":
        log("   Cancelled; nothing was written.")
        return False
    if write_slot(log, dev, t, new):
        log("   Unplug, then turn the controller on normally. Turbo while plugging in = recovery mode.")
        return True
    return False


def make_factory(source, assume_yes):
    """Test helper: put an old full backup's bank A firmware back as the only firmware (first position)."""
    log = Log("make-factory")
    with open(source, "rb") as f:
        src = f.read()
    try:
        end = firmware_extent(src, 0x2000)
    except ValueError as e:
        sys.exit(f"{source}: no complete firmware in bank A ({e})")
    node = BT.find()
    if not node:
        sys.exit("No 'Generic Bootloader' drive found. Check with: python3 recovery-mode.py status")
    dev, size = BT.connect(node)
    if len(src) != size:
        sys.exit("The source is not a full backup of this chip. Nothing was written.")
    img = BT.read_stable(dev, 0, size)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H%M%S")
    bpath = os.path.join(os.path.dirname(log.path), f"full-backup-before-make-factory-{stamp}.bin")
    BT.save_file(bpath, img)
    give_back(bpath)
    log(f"Full backup saved first: {bpath}")
    stub_code, ours_code = make_slot(STUB)[0x400:], make_slot(STARTUP)[0x400:0xC00]
    cur = next((o for o in (0x1000, 0) if not BT.check_boot_area(img[o:o + 0x1000])
                and img[o + 0x400:o + 0x1000] != stub_code and img[o + 0x400:o + 0xC00] != ours_code), None)
    if cur is None:
        sys.exit("No startup slot with the vendor's own startup code on this controller. Nothing was written.")
    down = img[cur + 0xC0:cur + 0x100]
    model, mac = down[4:20], img[cur + MAC_AT:cur + MAC_AT + 6]
    ver = 100
    # Like a factory unit: the controller's own (vendor) startup code from slot {cur}, with a firmware
    # table for bank A. No Turbo routine anywhere, nothing in slot 0x1000 or bank B.
    new0 = bytearray(img[cur:cur + 0x1000])
    new0[0x40:0x400] = slot_data(src, 0, model, ver, mac)
    new0 = bytes(new0)
    if BT.check_boot_area(new0):
        sys.exit("Self-check of the new startup slot failed. Nothing was written.")
    try:
        bend = firmware_extent(img, 0x80000)
    except ValueError:
        bend = 0x80000
    bend = (bend + 0xFFF) & ~0xFFF
    end = (end + 0xFFF) & ~0xFFF
    log(f"Will write bank A 0x2000-{end:#x} from {os.path.basename(source)}, startup slot 0x0 (this controller's"
        f" own vendor startup code, firmware {GU.vstr(ver)}), and erase slot 0x1000 and bank B 0x80000-{bend:#x}.")
    log("Afterwards there is no Turbo routine on the controller, like a factory unit. Recovery mode is")
    log("then reached with 'enter --complete' (update mode), as a new user would.")
    if not assume_yes and input("Type 'factory' to do it: ").strip() != "factory":
        log.close(); sys.exit("Cancelled; nothing was written.")
    for o in range(0x2000, end, 0x1000):
        if img[o:o + 0x1000] != src[o:o + 0x1000] and not BT.write_sector(dev, o, src[o:o + 0x1000]):
            log(f"   [FAIL] {o:#x} did not verify. Do not unplug; send me this log."); log.close(); return
    log("   [ OK ] bank A written and verified")
    if not write_slot(log, dev, 0, new0):
        log.close(); return
    for o in [0x1000] + list(range(0x80000, bend, 0x1000)):
        if not BT.write_sector(dev, o, b"\xff" * 0x1000):
            log(f"   [FAIL] {o:#x} did not erase. Do not unplug; send me this log."); log.close(); return
    log("   [ OK ] slot 0x1000 and bank B erased")
    log("Unplug and turn it on: it should run the old firmware from the first position, like a factory unit.")
    log("Holding Turbo while plugging in should now do nothing special.")
    log.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    p = sub.add_parser("enter"); p.add_argument("--yes", action="store_true")
    p.add_argument("--complete", action="store_true", help="finish the update (works from either position)")
    p = sub.add_parser("rebuild", help="after 'enter --complete' and 'dump': make the firmware start again")
    p.add_argument("--backup", required=True); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("make-factory", help="test: old backup's firmware back as the only firmware")
    p.add_argument("--from", dest="source", required=True); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("dump"); p.add_argument("file"); p.add_argument("--leave", action="store_true")
    p.add_argument("--keep", action="store_true", help="do not ask; keep the recovery slot")
    p.add_argument("--rebuild", action="store_true", help="after 'enter --complete': also write the startup slot")
    p.add_argument("--replace", action="store_true", help="replace FILE if it exists (only once the new copy is complete)")
    p = sub.add_parser("leave"); p.add_argument("--backup", required=True)
    p = sub.add_parser("try-startup", help="test our own startup routine on this controller")
    p.add_argument("--yes", action="store_true")
    p = sub.add_parser("undo-startup", help="put the original startup slot back")
    p.add_argument("--backup", required=True)
    p = sub.add_parser("selftest", help="build the package and check it, without a controller")
    a = ap.parse_args()
    if a.cmd == "status":
        status()
    elif a.cmd == "enter":
        enter(a.yes, a.complete)
    elif a.cmd == "rebuild":
        rebuild(a.backup, a.yes)
    elif a.cmd == "make-factory":
        make_factory(a.source, a.yes)
    elif a.cmd == "dump":
        dump(a.file, a.leave, a.keep, a.rebuild, a.replace)
    elif a.cmd == "leave":
        leave(a.backup)
    elif a.cmd == "try-startup":
        try_startup(a.yes)
    elif a.cmd == "undo-startup":
        undo_startup(a.backup)
    else:
        for model, name in MODELS.items():
            pkg = trigger_package(model)
            print(f"{name}: {len(pkg)} bytes, matches tested package: "
                  f"{hashlib.sha256(pkg).hexdigest() == EXPECTED[name]}, ROM accepts slot: {rom_accepts(pkg[-0x1000:])}")
        print("startup routine intact:", hashlib.sha256(STARTUP).hexdigest() == STARTUP_SHA,
              "| ROM accepts a startup slot:", rom_accepts(make_slot(STARTUP, b"\xff" * 0x3C0)))


if __name__ == "__main__":
    try:
        main()
    except BT.Gone as e:
        sys.exit(f"\n[FAIL] {e}. Replug the controller and run the same step again; every step checks"
                 " what is on the controller before it writes.")
    except (BT.Failed, GU.ScsiError) as e:
        sys.exit(f"\n[FAIL] USB transfer error: {e}. Unplug and replug the controller, then run the same"
                 " step again.")
    except KeyboardInterrupt:
        sys.exit("\ninterrupted")
