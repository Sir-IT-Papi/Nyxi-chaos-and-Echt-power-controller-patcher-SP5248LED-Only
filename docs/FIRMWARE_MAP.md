# NYXI Chaos / ECHTPower firmware map

What the controller's firmware contains, how it runs, and what can be changed. Based on
ECHTPower 1.05 (the base every `nyxi-tool` build uses), decompiled with Ghidra. Addresses are
where code runs (`0x1000xxxx` = flash, `0x1xxxx`/`0x5xxxx` = RAM). `firmware-functions.csv`
lists every function with its subsystem; `tools/firmware-map` re-creates the analysis.

Confidence: **confirmed** = seen in code and tested on a controller or in emulation;
everything else is read from the decompiled code. Wording such as "probably" marks guesses.

## 1. What is in it

The firmware is 325 KB of RISC-V code (RV32IMC) for a Bluetrum AB532x chip, plus a 64 KB
boot ROM inside the chip that the firmware calls. About 2,860 functions in total.

| Part | Size | What it is |
| --- | ---: | --- |
| Bluetooth (classic + BLE) | ~190 KB, ~1,400 functions | link manager, pairing crypto, HCI, L2CAP, SDP, GATT, link keys |
| Controller logic | ~45 KB, ~200 functions | buttons, sticks, motion, rumble, lights, modes, reports, macros, turbo |
| Platform | ~30 KB | start-up, tasks, clocks, sleep, settings storage, USB |
| Leftovers from the chip maker's SDK | ~8 KB | audio/DAC code and ~50 empty audio callbacks (never used), radio test mode |
| Data | ~10 KB | HID descriptors, Bluetooth service records, names, colors, defaults |

So roughly two thirds of the firmware is the Bluetooth stack; the part that makes it a
controller is small.

## 2. How it runs

- **Start:** the boot ROM loads the startup slot, which jumps to `0x1001A16E`. It clears RAM,
  copies three blocks of code from flash to RAM (`0x14400`, `0x50000`, `0x54000`: code that
  must be fast or must run while flash is busy) and starts the operating system.
- **Operating system:** an RT-Thread-style kernel in the boot ROM. Tasks:

  | Task | Entry | Job |
  | --- | --- | --- |
  | `mai` | `0x1001A5CA` | creates the others, then runs the app main loop `0x10017764` |
  | `tmr` | `0x15E22` | 5 ms timer: wakes the input tick |
  | `bts` | `0x158DC` | Bluetooth stack |
  | `bth` | `0x15832` | Bluetooth controller events |
  | `pcm` | `0x15378` | USB events |
  | `dec` | `0x1001C7BE` | power and system messages |
  | `idl` | ROM | idle |

- **Boot mode:** a word in RAM (`0x1003C`) selects update mode (`UPDT`/`UPDR`, set by the
  updater and by our recovery tools) or normal start.
- **Timing (confirmed):** timer 0 interrupts every 1 ms (`0x15C5E`); every 5 ms it advances the
  OS tick. The input tick (`0x54BB2`) runs every 5 ms, so buttons, sticks and motion are read
  **200 times a second**. Time limits in settings are counted in these 5 ms ticks.

## 3. Memory map

### Flash (1 MB)

| Address | Content |
| --- | --- |
| `0x00000`, `0x01000` | two startup slots (which firmware copy to run) |
| `0x02000` | firmware copy A |
| `0x7B000` | **back-button macros and mappings**: 6 slots of 213 bytes (`0xD5`) |
| `0x80000` | firmware copy B |
| `0xFB000`-`0xFFFFF` | settings ("cm" config manager, up to 8 rotating pages) |

### Settings keys

Read with `0x1001239E`, written with `0x1001239A` into a RAM cache, flushed by `0x10019CAE`.
Defaults come from `0x10013A6E`, which runs at every start and resets everything when the
magic key `0x43E` is missing (factory reset).

| Key | Size | Meaning |
| --- | --- | --- |
| `0x0071`-`0x007F` | | BLE update resume state |
| `0x0100`+ | 62 B each | paired hosts (link keys): 4 records + counter at `0x01F8` |
| `0x0600` | 4 x 62 | (app 1.9.0, "switch modes without pairing again") each address class's last host |
| `0x0200`, `0x0201`, `0x0224` | | USB strings ("Gamepad") |
| `0x0226`, `0x0227` | | Bluetooth name in Generic mode |
| `0x0400` | 2 | current mode (default Switch) |
| `0x0402`, `0x040D` | | Switch "SPI flash" user data written by the console (e.g. colors) |
| `0x0418` | 38 | motion sensor zero calibration |
| `0x043E` | 4 | magic `l\` (settings valid) |
| `0x0444` | 4 | idle power-off time in ticks (default 60,000 = 5 minutes) |
| `0x044C` | 25 | ring light settings |
| `0x0465` | 14 | turbo settings |
| `0x0469`, `0x046C` | 3 each | buttons with turbo / auto-turbo (restored at start) |
| `0x0473` | 33 | **button remap table** (count + up to 31 entries) |
| `0x0494` | 15 | **stick dead zones and response curves** |
| `0x04A3` | 15 | second set of stick/trigger parameters (probably the other profile) |
| `0x04B2` | 13 | Switch stick calibration reply |
| `0x04BF`, `0x04C0` | | BLE (KeyLinker) name |
| `0x0502` | | ring light on/off |
| `0x0514`, `0x0515` | 1 + 24 | stick range calibration |

### RAM (main variables)

| Address | Meaning |
| --- | --- |
| `0x112EC`-`0x112EE` | buttons (see section 4.1) |
| `0x1106C`-`0x11072` | stick axes, 16-bit, centre `0x8000` |
| `0x112DE` | Turbo held (bit 4) and other special keys |
| `0x1121C` | back buttons (4 bits) |
| `0x112B4` | mode: 1 Generic, 2 Xbox, 6 Switch |
| `0x1135D` | Bluetooth link state (3 = connected) |
| `0x11037` | USB identity: `Y` Xbox 360, `Z` HID, `[` Switch |
| `0x113B2` | battery reading |
| `0x113E0` | ring lights: 4 LEDs × RGB |
| `0x56444` | back-button slots (copy of flash `0x7B000`) |

## 4. The controller logic

### 4.1 Input, every 5 ms (`0x54BB2`)

1. **Sticks** (`0x54600`): 4 ADC channels, 16 samples averaged (10-bit each), then per axis
   (`0x50CC8`) auto-calibrated min/centre/max, valid range `0x5800`-`0xA800`, scaled to 16 bits.
   Optional smoothing (`0x56290`) holds the value until it moves more than 7 counts.
2. **Battery and charger** (`0x546C6`), see 4.7.
3. **Buttons** (`0x50E82`): GPIO pins → three bytes. Bit names (hardware-confirmed for A/B/X/Y):

   | Byte | bit 0 | 1 | 3 | 4 | 6 | 7 |
   | --- | --- | --- | --- | --- | --- | --- |
   | `0x112EC` | A | B | X | Y | L | R |

   `0x112ED`: bit 0 ZL, 1 ZR, 2 Minus, 3 Plus, 5 L3, 6 R3.
   `0x112EE`: bits 0-3 D-pad, 4 Home, 5 Capture. Back buttons go to `0x1121C`, not here.
4. **Motion** (`0x54EE2`), see 4.5.
5. **Features**, in this order: motion calibration, rumble, turbo, stick curves, button remap,
   back buttons, macros, D-pad (`0x1004BF28` converts the D-pad bits to a hat value).
6. **Report** for the current mode (`0x5484A`), lights, link timers, watchdog.

### 4.2 Sticks: curves and dead zones already exist

- `0x100160AC`: per axis, an inner dead zone, a two-segment response curve and an outer limit,
  plus axis inversion. Parameters: settings `0x0494` (defaults `0E 05 14 55 55 AA AA 00` per stick).
- `0x10016A2E`: a round (radial) dead zone using a square root, up to 25 %.
- Hold-combination stick calibration (`0x100148EE`, about 3 s): resets the range and saves it
  to `0x0514`/`0x0515`.

These are normally set from the KeyLinker app; the firmware itself supports them in every mode.

### 4.3 Button remap, back buttons and macros

- **Remap** (`0x1001555C`): a table of up to 31 pairs (settings `0x0473`). Sources are the
  16 entries of `0x1004BE38` (face buttons, shoulders, triggers, Minus/Plus, D-pad, stick
  clicks); targets come from `0x1004BE48`. Back buttons are not sources here.
- **Back buttons** (`0x10015662`): each of the 4 back-button slots in flash `0x7B000` is either
  - a **mapping**: slot length byte = 7. While the back button is held, the buttons in the
    slot's 3-byte mask are held. The mask's 18 bits map to buttons through `0x1004BE24`:
    left/right stick direction, D-pad down/up/right/left, A, B, X, Y, L, R, ZL, ZR, L3, R3,
    Minus, Plus; or
  - a **macro**: length = 3 + 5 × steps; each step is a 3-byte button mask and a 12-bit
    duration. Byte 2 bit 7 chooses whether it starts on press or on release; a non-zero
    12-bit value in bytes 1-2 repeats it while the button stays held.
- Macros can be recorded on the controller (`0x100150D4`), or written by KeyLinker over BLE
  (`0x1004AA88`); either way they are saved to flash `0x7B000` by the main loop.

**So a back button can already be a plain remapped button:** the firmware supports it; only a
way to write the slot is needed (see section 6).

### 4.4 Turbo

`0x10015B7E`: holding Turbo and pressing a button cycles it through turbo / auto-turbo / off;
the choice is saved (`0x0469`, `0x046C`) and restored at start (`0x100139DA`). Holding Turbo
for 3 s clears all. Turbo + L3/R3 controls the ring lights (`0x1001317C`). `nyxi-tool`'s
"Turn off rapid-fire" option patches the first two.

### 4.5 Motion sensor

- Driver `0x10016C3A`-`0x100173DC`: software I2C on two GPIO pins. Supports chips at address
  `0xD0` (MPU/BMI family) and `0xD4`/`0xD6` (ST LSM6DS3/LSM6DSL, `WHO_AM_I` `0x69`/`0x6A`).
- Set-up for the ST chip (`0x10016E2C`, `0x10016E36`): accelerometer and gyro at **52 Hz**,
  8 g / 2000 °/s.
- Read every tick (200 Hz); the Switch report carries the last 3 readings.
- Zero calibration: hold Minus + Home + A (or B) with the controller flat while it starts
  (`0x10016D7E`); about 1.25 s later (`0x100172C2`) the averaged raw values become offsets
  (`0x11464`, accelerometer x/z referenced to 0x23B/0xFD8), saved to `0x0418`. Every sample is
  raw (`0x11474`, big-endian) + offset → `0x11440` (`0x54EE2`).

### 4.6 Rumble

Two motors on PWM timer 5 (`0x10013978`, pins PB6/PB7). Strength `0`-`255` → duty
`0x1FF − 2 × strength` (`0x1001392A`); per-mode handling `0x100149F6`. Switch HD-rumble data is
reduced to a strength per motor.

Xbox mode (report 3, handler around RAM `0x14B0C`): the stock code starts the strong motor only
if enable bit 0x04 is set and the weak motor only for 0x08, which are the trigger-motor bits;
the standard main-motor bits are 0x02 (strong) and 0x01 (weak). Steam sets all four bits, the
Linux `hid-microsoft` driver sets only 0x03, so its rumble was ignored. App 1.6.0 widens the two
tests (`andi 4` → `andi 6` at `0x1000091A`, `c.andi 8` → `c.andi 9` at `0x1000094A`).

### 4.7 Battery, charging and power

- Battery voltage averaged in mV (`0x546C6`, `0x1000F200`); level steps at 3.86 V / 3.55 V /
  3.41 V (`0x10014758`); percent = linear from 2.7 V to 4.2 V (`0x1001141A`).
- Charger state machine (`0x1000FD24`): charge current steps, full detection, timeouts.
- Idle power-off: after settings `0x0444` ticks without input (default 5 minutes; `0xFFFFFFFF` =
  never) (`0x5051C`).
- Pairing/reconnect gives up after 12,000 ticks (60 s).
- Sleep and wake-by-button: `0x10017E00`, `0x10017F2E`, `0x100142C6`.
- Factory reset by holding a combination for 3 s (`0x1001486E`).

### 4.8 Lights

- **Ring lights:** 4 addressable RGB LEDs driven by bit-banging one pin (`0x50164`, GPIOF bit 1,
  interrupts off). Colors from palette `0x1004BD8C` × brightness (`0x10012DB6`); effects
  `0x10012E08`, `0x10012E94`, `0x1001356C`.
- **Player lights:** pattern per state and mode (`0x507A2`, mode table `0x1004BE18`).

### 4.9 Modes and how the controller presents itself (confirmed)

| | Switch (6) | Xbox (2) | Generic (1) |
| --- | --- | --- | --- |
| Bluetooth name | Pro Controller | Xbox Wireless Controller | from settings `0x0227` |
| ID (vendor:product) | 057E:2009 | 045E:02E0 (Xbox One S, original Bluetooth firmware) | 1949:0402 (Amazon Fire game controller) |
| Class of device | `0x002508` | `0x000508` | `0x002504` |
| Service record | `0x1004B9A8` | `0x1004B6E4` | `0x1004BBB8` |
| Report | `0x30` full report + replies to subcommands | report 1: 16-bit sticks, triggers on/off only (`0x3FF`) | report 7 |

- Each mode uses a slightly different Bluetooth address (`0x1001193C`), so a PC sees three
  separate devices.
- All three use classic Bluetooth HID (L2CAP channels `0x11`/`0x13`, `0x10012B6A`). BLE carries
  only the KeyLinker settings service.
- When the HID connection opens the controller asks for a 5-6.25 ms polling interval (sniff
  8-10 slots, `0x1000A36C`, when flag `0x1142D` is set).
- **Switch protocol** (`0x550BA`): pairing, device info, input mode, "SPI flash" reads
  (calibration and colors), player lights, Home light, motion on/off, rumble on/off.
  Until the console sets the player lights, only one report in five is sent; after that one
  every tick. The handler does nothing unless the chip key (`USERKEY`, `0x880`) matches a
  stored value (a copy-protection check).

### 4.10 USB (`0x1000D000`-`0x1000EC00`)

- Three wired identities chosen by `0x11037`: Xbox 360 (XInput, 20-byte report
  `0x1000D07C`), HID gamepad, and Switch Pro wired. Plus the update drive
  ("Gamepad Updater"/"Gamepad", mass storage).
- In Xbox 360 mode the firmware moves the left stick through 40 preset positions in the
  first 5 seconds after connecting (`0x10016796`, table `0x1004BECC`); probably to get
  Windows to register the device.
- In wired Switch mode, Home + Capture swaps A/B and X/Y (`0x100166E0`).

### 4.11 KeyLinker (BLE)

GATT service at `0x1004B59C` (two custom services, name "SP5248LED"). A 7-byte unlock
(`0x100122A0`) opens a session; commands are scrambled (`keylinker_encode`/`decode`,
`0x1004997E`/`0x10049A36`) and handled by `0x10011D66` and `0x1004AA88`: settings, ring
colors, turbo, remap, macros, firmware update over BLE (`0x100121A0` → the same update
receiver as USB, `0x1001B046`).

### 4.12 Other

- **Radio test mode** (`0x10010400`): Bluetooth test patterns for factory testing.
- **Debug output:** UART0 prints start-up and error messages ("Hello Platform", "startup").

## 5. Problems found

1. **Motion data repeats (likely visible in gyro aiming).** The ST motion chip is set to
   52 Hz, but the firmware reads it at 200 Hz, so about 3 of every 4 readings repeat. A
   genuine Pro Controller sends a fresh reading every 5 ms.
2. **No battery level for PCs in Xbox mode.** The Xbox-mode HID descriptor declares report 4
   ("Battery Strength", as on real Xbox One S controllers), but the firmware never sends it, so
   Steam, xpadneo and other tools cannot show the charge. *nyxi-tool 1.4 fixes this.*
3. **Turbo choices persist across restarts** (by design, but surprising; now covered by the
   rapid-fire option).
4. **Dead code:** about 8 KB of unused SDK audio code and empty callbacks. Harmless; it only
   takes space.
5. No crashes, memory errors or Bluetooth timing problems found in the parts read in detail
   (input, reports, modes, lights, power, settings, update receiver). The Bluetooth stack was
   mapped by layer, not read line by line.

## 6. What we can do with it

| Idea | Effort | Risk | Notes |
| --- | --- | --- | --- |
| **Back buttons as remapped buttons** | small | low | Firmware already supports it (slot type "mapping"). `nyxi-tool` can write flash `0x7B000` in recovery mode, or a build can seed the slots. No firmware code change. |
| **Motion at 208 Hz** | tiny | low | Done in 1.4 (option). Needs a test on a Switch with a motion game. |
| **Idle power-off time** | small | low | Done in 1.4 (option): 5/10/15/30/60 minutes or never. |
| **Stick dead zones and curves in the app** | small | low | Firmware supports it (settings `0x0494`); we only need a page to set the values. |
| **Battery level in Xbox mode** | small | low | Done in 1.4: report 4 sent every 1.28 s (`asm/xbox_battery.S`). |
| **On-controller remapping** (hold back button + Capture, press a button) | medium | medium | New code that writes a mapping slot; the record/save path already exists for macros. |
| **Remove dead SDK code** | medium | low | Frees ~8 KB for new features. |
| Faster Bluetooth polling | none | | Already 5-6.25 ms; no gain. |

## 7. Reproduce or go further

`tools/firmware-map/README.md` explains how to load your own firmware into Ghidra with the
right memory layout and these names. Nothing from the vendor firmware is stored in this
repository; the map lists addresses and what they do, which you can check against your copy.


## PlayStation 4 mode hooks (app 1.5.0, experimental)

| Flash | Runs at | Stock | Becomes |
| --- | --- | --- | --- |
| 0x10008662 | RAM 0x54A62 (input report builder, Generic branch) | `456493074408` | jump to trampoline 0x53F98: build report 0x11, then the stock send logic |
| 0x10000900 | RAM 0x14B00 (output report handler) | `0947639de706` | jump to 0x53FA4: report 0x11 sets rumble and the light bar in mode 1 |
| 0x100089A8 | RAM 0x54DA8 (ring LED output call) | `efb0cfbb` | call 0x53FAC: light bar onto the ring, then the stock output 0x50164 |
| 0x1000A0F8 | XIP (HID GET_REPORT handler) | `29494a86` | jump to get_hook: feature reports 0x02, 0x05, 0xA3 |
| 0x1004BC24 | generic HID SDP record (359 bytes) | | DualShock 4 record and report descriptor |
| 0x1004BC0A/10/16 | Device ID record | 1949 / 0402 / 011B | 054C / 05C4 / 0100 |
| 0x10012D88 | class of device | 0x2504 | 0x2508 (gamepad) |

Code goes into the zero gaps at 0x10011094, 0x10017FF4 (gyro zeroing, 1.5.1), 0x1002A498 and
0x1003BCAC and 0x10045EC0 (report switching, light bar, low-battery pulse, 1.6.0), 0x10029A34,
0x10029C48 and 0x10029E50; the ring LED hook and these sections are shared by the low-battery
warning, which can be used without PS4 mode; trampolines at flash
0x10007B98 (RAM 0x53F98, copied with the third RAM region). The light-bar state uses RAM 0x56F00-0x56F04, report mode 0x56F05, low-battery latch 0x56F06,
saved ring colours 0x56F38-0x56F43, and the gyro zeroing 0x56F08-0x56F37 (cleared on
the first report after power-on, marked by a magic word),
above the highest address the firmware uses (0x56BCE).


## Switch mode: stock quirks fixed by the app (1.7.0)

* **Button positions.** Every Switch report first calls `0x10014FBA`, which swaps A<->B and X<->Y,
  so the bottom button goes out as A (a real Pro controller has B at the bottom). The call is at
  `0x100046C8` (RAM `0x50AC8`); the "Nintendo positions" option replaces it with two `nop`s. The
  other caller (Generic mode, only with `0x11049` set) is left alone.
* **Stick calibration.** SPI-read replies are built in `FUN_000550BA` (RAM; it starts with a
  chip-ID check against `0x880`). The address is dispatched on its low byte only: `0x3D` copies
  the factory block at `0x1004F200` (it claimed only ~±0x5C8..0x669 of travel around a slightly
  off centre), `0x10`/`0x1B` copy the user block at `0x1004F22C` (full range, marker 0xB2A1,
  replaced by a console calibration saved at settings `0x402`/`0x40D` if any). Reads of the parts,
  as Linux `hid-nintendo` makes them (`0x8012`, `0x801D`, `0x6046`), fell through and returned
  zeros. 1.7.0 writes full-range factory data and hooks the dispatch at RAM `0x55560`
  (`li a3,61`, flash `0x10009160`) via trampoline `0x53FBC` to `spi_hook`, which answers those three
  addresses (high byte checked) from the same data and otherwise continues at `0x55564`.
  The Switch report itself is linear and full range (12-bit = u16 >> 4) in every mode; the
  firmware's own radial deadzone and 1.1x outer scaling (`FUN_10016A2E`) apply to all modes.
* **Send logic.** `0x54934` sends only if the report path flagged a report (`0x11008`), a Switch
  periodic report is due (`0x1142A`), or a short countdown (`0x11362`) runs; PS4 mode's report-rate
  divider relies on this.


## Ring effects and code layout (app 1.8.0)

* **Preset routine** (`asm/preset_leds.S`, hook at `0x10012DB6` in `set_leds`): unchanged layout
  (code `0x10010E10`, mask `0x10010E9C`, table `0x10010EA0`). Its two exits now go through a small
  recorder at `0x10010F00`: after drawing custom preset k it stores `0x80 | k` at RAM `0x56F44`, the
  brightness at `0x56F45` and the 12 bytes it wrote at `0x56F48`; when the stock routine draws it
  stores 0.
* **Effects** (`asm/ds4/fx.c`, `fx_draw`, called from the 5 ms ring hook before the PS4 light bar and
  the low-battery pulse): animate only if the ring still holds exactly the recorded bytes, so any
  other ring state (pairing, mode colours, battery display, the mixed preset, the colour wave) is
  untouched. Settings: `FX` right after `CFG` at `0x100110A4` (8 x effect, flags, period ms; then
  8 x 4 LEDs x 3 extra colours). State at RAM `0x56F54`-`0x56F7B`.
* **Packing**: since 1.8.0 every function of `asm/ds4` is placed by `asm/ds4/pack.py` into 21 checked
  zero gaps (`features.DS4_HOLES`), best fit; `asm/ds4/update_app.py` writes the result into the
  app. The gaps are runs of zeros between functions (most are alignment padding before a function
  on a 256-byte boundary) that nothing in the firmware points into. `0x10040310` was left out
  (unidentified bytes just before it). The Xbox battery report (1.4-1.7) is retired; its area
  `0x1000CE60` is reused.


## Pairing records and modes (app 1.9.0)

* Settings ("cm", `0x10019DC8`): 8 pages of 250 bytes (`key = page << 8 | offset`,
  `offset + length <= 0xFA`, else the firmware halts), a 20 KB wear-levelled log at flash
  `0xFB000`, one page cached in RAM at `0x117A4`. Pages used: 0 (`0x0B`, `0x71`-`0x7F`), 1 (hosts),
  2 (USB strings and names), 3 (BLE bonds), 4 (settings), 5 (`0x500`-`0x515`), 7 (`0x700`-`0x704`,
  partly by the ROM). Page 6 is unused by the stock firmware.
* Host record (62 bytes): host address (6), recency (0 = most recent, `0xFF` = empty), own slot
  number, ..., `0x1A` flag, CRC-16 at `0x3C` over the host address followed by the controller's
  own address. `0x10040EE4` (Bluetooth start-up, `0x1003BEE2`) erases all four records if any
  is invalid, has a bad CRC or a duplicate recency.
* Own address per mode (`0x1001193C`): base address from `0x10C53`; unless `0x11049` is set,
  byte 2's low two bits become 0 (Generic) or 2 (Xbox); Switch keeps the base. A mode change
  therefore invalidates every record and they are erased.
* Mode choice (`0x1001638E`, power-key handler in the 5 ms tick): while the sync key is held
  (`0x112DB` bit 0) in pairing state 2, X/Y (or the app's table) set the mode, state 5 = pair;
  if the mode changed: stop the link (`0x1003B0F8`), restart (`0x1003B426`, `0x10011670`,
  `0x10044EEC`), `0x120D4 = 0xFF`. State 3 = reconnect to the most recent host
  (`0x5020E`; needs `0x11200` bit 7 clear). After a pairing connects, `0x10FCF` 1 -> 2 makes the
  main loop save `0x11200` to settings `0x400` (the mode at the next start).
* App 1.9.0 option: `swap_hook` at `0x1001644E` (after the stop, before the restart) keeps and
  restores hosts per address class; `cap_changed`/`cap_same` at `0x1001645A` (and the "mode
  unchanged" branch at `0x10016446` retargeted to them) turn state 5 into 3 and save the mode when
  Capture (`0x112BA` bit 5) is held.
