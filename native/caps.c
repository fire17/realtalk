/* rt-caps — read or set the HARDWARE caps-lock modifier state (IOKit IOHIDSetModifierLockState).
 *
 * The flip has to be the real state, because that is what the microphone switch reads.
 * The light is the only thing the user sees, so a state that leaves the light behind is wrong in whichever direction it
 * points: every set ends by bringing the keyboard's light along (HID LED page, usage CapsLock) and checking it. A light
 * that will not follow is a failure (exit 5), never silence.
 *
 *   rt-caps.bin get   -> prints "on" or "off" (logical state), exit 0
 *   rt-caps.bin led   -> prints "on"/"off" from the PHYSICAL keyboard LED, exit 0 (3 if unreadable)
 *   rt-caps.bin on    -> caps ON  + LED lit
 *   rt-caps.bin off   -> caps OFF + LED dark
 *
 * Exit: 0 state+LED ok · 3 environment failure · 4 state never reached · 5 state ok, LED did not follow.
 * Build: clang -O2 -framework IOKit -framework CoreFoundation -o rt-caps.bin rt-caps.c
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <IOKit/IOKitLib.h>
#include <IOKit/hidsystem/IOHIDLib.h>
#include <IOKit/hidsystem/IOHIDParameter.h>
#include <IOKit/hid/IOHIDManager.h>
#include <IOKit/hid/IOHIDUsageTables.h>
#include <CoreGraphics/CoreGraphics.h>
#include <unistd.h>

/* ── the physical LED, read and write, via the keyboard's HID LED element ───────────────── */
static IOHIDManagerRef ledMgr = NULL;
static int ledEach(bool set, bool want, int *state) {   /* returns count of LED elements touched */
    CFSetRef devs = IOHIDManagerCopyDevices(ledMgr);
    if (!devs) return 0;
    CFIndex n = CFSetGetCount(devs);
    const void **arr = malloc(sizeof(void *) * n);
    CFSetGetValues(devs, arr);
    int touched = 0;
    for (CFIndex i = 0; i < n; i++) {
        IOHIDDeviceRef d = (IOHIDDeviceRef)arr[i];
        CFArrayRef els = IOHIDDeviceCopyMatchingElements(d, NULL, kIOHIDOptionsTypeNone);
        if (!els) continue;
        for (CFIndex k = 0; k < CFArrayGetCount(els); k++) {
            IOHIDElementRef e = (IOHIDElementRef)CFArrayGetValueAtIndex(els, k);
            if (IOHIDElementGetUsagePage(e) != kHIDPage_LEDs || IOHIDElementGetUsage(e) != kHIDUsage_LED_CapsLock) continue;
            /* 19:29 live failure: Get/SetValue on a device the manager did not implicitly open
             * fails intermittently in the production spawn context. Open it EXPLICITLY, and put
             * the IOReturn on stderr so the next rc-5 names its cause instead of "unreadable". */
            IOReturn op = IOHIDDeviceOpen(d, kIOHIDOptionsTypeNone);
            if (set) {
                IOHIDValueRef v = IOHIDValueCreateWithIntegerValue(kCFAllocatorDefault, e, 0, want ? 1 : 0);
                IOReturn r = v ? IOHIDDeviceSetValue(d, e, v) : kIOReturnError;
                if (r == kIOReturnSuccess) touched++;
                else fprintf(stderr, "rt-caps: LED SetValue 0x%x (open 0x%x)\n", r, op);
                if (v) CFRelease(v);
            } else {
                IOHIDValueRef v = NULL;
                IOReturn r = IOHIDDeviceGetValue(d, e, &v);
                if (r == kIOReturnSuccess && v) {
                    if (state) *state = (int)IOHIDValueGetIntegerValue(v);
                    touched++;
                } else fprintf(stderr, "rt-caps: LED GetValue 0x%x (open 0x%x)\n", r, op);
            }
            if (op == kIOReturnSuccess) IOHIDDeviceClose(d, kIOHIDOptionsTypeNone);
        }
        CFRelease(els);
    }
    free(arr);
    CFRelease(devs);
    return touched;
}
static bool ledInit(void) {
    ledMgr = IOHIDManagerCreate(kCFAllocatorDefault, kIOHIDOptionsTypeNone);
    if (!ledMgr) return false;
    CFMutableDictionaryRef match = CFDictionaryCreateMutable(kCFAllocatorDefault, 0,
        &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    int page = kHIDPage_GenericDesktop, usage = kHIDUsage_GD_Keyboard;
    CFNumberRef p = CFNumberCreate(NULL, kCFNumberIntType, &page), u = CFNumberCreate(NULL, kCFNumberIntType, &usage);
    CFDictionarySetValue(match, CFSTR(kIOHIDDeviceUsagePageKey), p);
    CFDictionarySetValue(match, CFSTR(kIOHIDDeviceUsageKey), u);
    IOHIDManagerSetDeviceMatching(ledMgr, match);
    IOHIDManagerOpen(ledMgr, kIOHIDOptionsTypeNone);   /* read works even if open partially fails */
    return true;
}
/* -1 unreadable, else 0/1 */
static int ledRead(void) {
    int s = -1;
    if (!ledMgr && !ledInit()) return -1;
    return ledEach(false, false, &s) > 0 ? s : -1;
}
static bool ledWrite(bool want) {
    if (!ledMgr && !ledInit()) return false;
    return ledEach(true, want, NULL) > 0;
}

/* the REAL caps state — the same modifier flags lm-ptt's NSEvent read reflects; the lock-state
 * register can lie (2026-08-31: set-off flipped the register, bounced back within 1s, and the
 * system caps never changed — lm-ptt/caps-timeline saw nothing). */
static bool realCaps(void) {
    /* the READER'S representation : lm-ptt polls NSEvent.modifierFlags,
     * which reflects the COMBINED SESSION state — verify against that, and require the HID
     * state to agree, so neither register is left lying. */
    CGEventFlags c = CGEventSourceFlagsState(kCGEventSourceStateCombinedSessionState);
    CGEventFlags h = CGEventSourceFlagsState(kCGEventSourceStateHIDSystemState);
    return ((c | h) & kCGEventFlagMaskAlphaShift) != 0;   /* on if EITHER still shows on */
}
static bool waitReal(bool want, int ms) {
    for (int t = 0; t < ms; t += 50) { if (realCaps() == want) return true; usleep(50 * 1000); }
    return realCaps() == want;
}

/* after the state ladder lands: make the lamp agree with the state, verified at the LED read.
 * exit contribution: 0 = LED matches (natively or after our sync write); 5 = it will not follow. */
static int ledSync(bool want) {
    int led = ledRead();
    if (led == (want ? 1 : 0)) return 0;                     /* lamp already agrees */
    if (led < 0) {   /* transient unreadability seen live 19:29 — retry once before giving up */
        usleep(150 * 1000);
        led = ledRead();
        if (led == (want ? 1 : 0)) return 0;
        if (led < 0) { fprintf(stderr, "rt-caps: LED unreadable — lamp state UNKNOWN (state is %s)\n", want ? "on" : "off"); return 5; }
    }
    ledWrite(want);
    usleep(120 * 1000);
    led = ledRead();
    if (led != (want ? 1 : 0)) { usleep(500 * 1000); led = ledRead(); }   /* the driver can lag the write */
    if (led == (want ? 1 : 0)) { printf("LED synced %s\n", want ? "on" : "off"); return 0; }
    fprintf(stderr, "rt-caps: LED did NOT follow — lamp reads %s while caps state is %s (what the user sees is wrong)\n",
            led == 1 ? "on" : led == 0 ? "off" : "unknown", want ? "on" : "off");
    return 5;
}

int main(int argc, char **argv) {
    if (argc < 2 || (strcmp(argv[1], "get") && strcmp(argv[1], "on") && strcmp(argv[1], "off")
                     && strcmp(argv[1], "led") && strcmp(argv[1], "register") && strcmp(argv[1], "ledsync"))) {
        fprintf(stderr, "usage: rt-caps.bin get|register|led|ledsync|on|off\n");
        return 2;
    }
    if (!strcmp(argv[1], "led")) {                            /* the lamp instrument, read-only */
        int s = ledRead();
        if (s < 0) { fprintf(stderr, "rt-caps: no readable caps LED element\n"); return 3; }
        printf("%s\n", s ? "on" : "off");
        return 0;
    }
    io_service_t svc = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching(kIOHIDSystemClass));
    if (!svc) { fprintf(stderr, "rt-caps: IOHIDSystem not found\n"); return 3; }
    io_connect_t conn = 0;
    kern_return_t kr = IOServiceOpen(svc, mach_task_self(), kIOHIDParamConnectType, &conn);
    IOObjectRelease(svc);
    if (kr != KERN_SUCCESS) { fprintf(stderr, "rt-caps: IOServiceOpen failed 0x%x\n", kr); return 3; }
    int rc = 0;
    if (!strcmp(argv[1], "get")) {
        /* The lock register can be off while the session's flag, which the microphone switch follows, is still on. So `get`
         * says the session's state; `register` says the raw register. */
        printf("%s\n", realCaps() ? "on" : "off");
    } else if (!strcmp(argv[1], "register")) {
        bool state = false;
        kr = IOHIDGetModifierLockState(conn, kIOHIDCapsLockState, &state);
        if (kr != KERN_SUCCESS) { fprintf(stderr, "rt-caps: register read failed 0x%x\n", kr); rc = 3; }
        else printf("%s\n", state ? "on" : "off");
    } else if (!strcmp(argv[1], "ledsync")) {
        /* DIVERGENCE REPAIR: drive the lamp to the SESSION FLAG (what the microphone actually
         * follows), verify, honest rc. The caps-liveness watchdog calls this when they differ. */
        bool flag = realCaps();
        rc = ledSync(flag);
        if (rc == 0) printf("lamp synced to flag (%s)\n", flag ? "on" : "off");
    } else {
        bool want = !strcmp(argv[1], "on");
        /* Every deliberate close goes through here, so this is where its time is written down: for a while after it, the wake
         * word must not open the microphone again. Also for a close that was not needed, and for one that failed. */
        if (!want) {
            const char *dp = getenv("REALTALK_DELIB_CLOSE");
            char dbuf[512];
            if (!dp) { snprintf(dbuf, sizeof dbuf, "%s/.realtalk/deliberate-close.json", getenv("HOME") ?: ""); dp = dbuf; }
            struct timeval tv; gettimeofday(&tv, NULL);
            FILE *df = fopen(dp, "w");
            if (df) { fprintf(df, "{\"t\": %.1f}\n", tv.tv_sec * 1000.0 + tv.tv_usec / 1000.0); fclose(df); }
        }
        if (realCaps() == want) { printf("caps %s (already)\n", want ? "on" : "off"); IOServiceClose(conn); return ledSync(want); }
        /* R1: plain lock-state set (works for ON; asymmetric for OFF) */
        IOHIDSetModifierLockState(conn, kIOHIDCapsLockState, want);
        if (waitReal(want, 400)) { printf("caps %s (r1 lock-state)\n", want ? "on" : "off"); IOServiceClose(conn); return ledSync(want); }
        /* R2: double-write sync — assert the opposite then the target, forcing the register through a transition */
        IOHIDSetModifierLockState(conn, kIOHIDCapsLockState, !want);
        usleep(80 * 1000);
        IOHIDSetModifierLockState(conn, kIOHIDCapsLockState, want);
        if (waitReal(want, 600)) { printf("caps %s (r2 double-write)\n", want ? "on" : "off"); IOServiceClose(conn); return ledSync(want); }
        /* R3: HID caps key event pair, guarded by state (SET semantics, never a blind toggle) */
        if (realCaps() != want) {
            CGEventRef d = CGEventCreateKeyboardEvent(NULL, (CGKeyCode)0x39, true);
            CGEventRef u = CGEventCreateKeyboardEvent(NULL, (CGKeyCode)0x39, false);
            CGEventPost(kCGHIDEventTap, d); usleep(30 * 1000); CGEventPost(kCGHIDEventTap, u);
            if (d) CFRelease(d); if (u) CFRelease(u);
        }
        if (waitReal(want, 600)) { printf("caps %s (r3 key-event)\n", want ? "on" : "off"); IOServiceClose(conn); return ledSync(want); }
        /* honest failure — the WRITE→VERIFY law: an unobserved control did not happen */
        fprintf(stderr, "rt-caps: caps did NOT reach %s — real flags still %s after all three rungs\n",
                want ? "on" : "off", realCaps() ? "on" : "off");
        rc = 4;
    }
    IOServiceClose(conn);
    return rc;
}
