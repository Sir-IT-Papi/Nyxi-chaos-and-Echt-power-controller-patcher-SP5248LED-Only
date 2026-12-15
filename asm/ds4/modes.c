/* Switch modes without pairing again (NYXI Chaos tool). Built with ds4.c; see pack.py.
 *
 * Each mode has its own Bluetooth address (byte 2, low two bits: Generic 0, Xbox 2, Switch as
 * built; 0x1001193C), and every paired-host record (settings 0x100 + 62 * i, 4 records) carries a
 * CRC over the host's address and the controller's own address. When the mode changes, the stock
 * start-up check (0x10040EE4) finds the records do not match the new address and erases all four:
 * every mode change means pairing again.
 *
 * Here every mode change keeps the hosts: the outgoing mode's most recent host goes to settings
 * page 6 (unused by the firmware), the incoming mode's last host comes back to page 1, still valid
 * because it was made with that mode's address. The active mode keeps up to 4 hosts as before.
 * Page 6: four records of 62 bytes, one per address class (0-3); byte 7 = MARK when one is kept.
 *
 * swap_hook (stubs.S) runs this in the stock mode change at 0x1001644E, after the link was
 * stopped (0x1003B0F8) and before the Bluetooth stack restarts and checks the records. The
 * "Capture held: reconnect instead of pairing" part is cap_changed / cap_same in stubs.S. */
#include <stdint.h>

#define R8(a)  (*(volatile uint8_t *)(uintptr_t)(a))

#define MODE       0x112B4u     /* mode just chosen */
#define MODE_PREV  0x10FCBu     /* mode the Bluetooth identity was built for */
#define ONE_ADDR   0x11049u     /* nonzero: the same address in every mode */
#define BASE_ADDR2 0x10C55u     /* byte 2 of the base Bluetooth address */

#define REC   62
#define PAGE1 0x100u
#define PAGE6 0x600u
#define MARK  0x5A

typedef void (*rw_fn)(void *buf, uint32_t key, uint32_t len);
#define SETTINGS_READ  ((rw_fn)0x1001239Eu)
#define SETTINGS_SAVE  ((rw_fn)0x1001239Au)
#define CALL(a)        (((void (*)(void))(uintptr_t)(a))())

/* which address a mode uses: the same rule as 0x1001193C */
__attribute__((noinline))
static uint32_t addr_class(uint32_t m)
{
    if (R8(ONE_ADDR) || m == 6) return R8(BASE_ADDR2) & 3;
    return m == 2 ? 2 : 0;
}

__attribute__((noinline))
static void fill_ff(uint8_t *p)
{
    for (int i = 0; i < REC; i++) p[i] = 0xFF;
}

/* one settings read (save = 0) or write (save = 1) */
__attribute__((noinline))
static void cm(void *buf, uint32_t key, int save)
{
    (save ? SETTINGS_SAVE : SETTINGS_READ)(buf, key, REC);
}

/* Called with the link stopped, before the stack restarts in the new mode. */
void swap_now(void)
{
    uint32_t co = addr_class(R8(MODE_PREV)), cn = addr_class(R8(MODE));
    if (co == cn) return;                           /* same address: the records stay valid */
    uint8_t keep[REC], buf[REC];
    cm(keep, PAGE6 + REC * cn, 0);                  /* the incoming mode's last host, if kept */
    int i;
    for (i = 0; i < 4; i++) {                       /* the outgoing mode's most recent host */
        cm(buf, PAGE1 + REC * i, 0);
        if (buf[6] == 0) break;
    }
    if (i == 4) fill_ff(buf);
    else buf[7] = MARK;
    cm(buf, PAGE6 + REC * co, 1);
    int ok = keep[7] == MARK && keep[6] == 0;
    keep[7] = 0;                                    /* back in slot 0 of page 1, rank 0 */
    for (i = 0; i < 4; i++) {
        fill_ff(buf);
        cm(i == 0 && ok ? keep : buf, PAGE1 + REC * i, 1);
    }
    CALL(0x10019CAEu);                              /* write the settings to flash */
}
