// libcvmenu_tile.so — native "CV Calibration" Mode Menu tile for MPC 3.10.1.12 (build-id 8b28179d…b837).
// In-memory only (LD_PRELOAD). Supplies, for the new ModeID 0x2BCA:
//   name   0x1bed7c0 ID->name returns "CV Calibration" (stock name->ID loop 0x1bee920 then resolves it)
//   icon   0x3a3c4c0 returns ImageCache::getFromMemory(cv_icon.png) via 0x11bd880
//   model  0x154dbf0 / 0x154da40 receive the availability list with 0x2BCA appended (copy; caller's list untouched)
//   state  0x1beb5c0 post-hook publishes enter/exit/Menu-overlay state for the calibrator controller
// Dispatch, reorder and persistence are MPC's own (see REQUIREMENTS.md). No view object is registered.
// Fail-closed: exe must be /usr/bin/MPC, ARM file must hold a positive start budget (decremented per start),
// build-id and the SHA-256 of all six 16-byte hook-site prologues must match; otherwise nothing is installed.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <fcntl.h>
#include <time.h>
#include <unistd.h>
#include <sys/auxv.h>
#include <sys/syscall.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <errno.h>
#include <dlfcn.h>
#include "patch.h"
#include "shadow_state.h"

#define CVT_ID        0x2BCAu
#define POPUP_NONE    12416u     /* 0x3080 "No Popup" */
#define POPUP_MENU    12545u     /* "Mode Select" = the hardware-Menu overlay (live-observed 2026-11-30) */
#define CVT_SHADOW_HOLD_SEC 120u /* bridge deadline window set on ENTER; covers the entry flip + session */
#ifndef CVT_DIR
#define CVT_DIR       "/tmp/cvmenu-tile"
#endif
#define VA_STRING_CTOR 0x108e5e4  /* juce::String::String(const char*) */
#define VA_IMAGECACHE  0x11bd880  /* juce::ImageCache::getFromMemory(const void*, int) -> Image (x8) */
#define BUILD_ID_VA    0x2e8
static const uint8_t BUILD_ID[20] = {0x8b,0x28,0x17,0x9d,0x89,0x27,0x7a,0x5f,0x73,0xc3,0x0b,0xe9,0x07,0x40,0x76,0x6e,0x61,0x66,0xb8,0x37};

__attribute__((visibility("hidden"))) const char cvt_name[] = "CV Calibration";
__attribute__((visibility("hidden"), aligned(16))) const uint8_t cvt_icon_png[] = {
#include "cv_icon.inc"
};
__attribute__((visibility("hidden"))) const uint32_t cvt_icon_len = sizeof cvt_icon_png;
__attribute__((visibility("hidden"))) uint64_t cvt_fn_string_ctor, cvt_fn_imagecache;

void cvt_id_to_name(void), cvt_icon_for(void);
uint64_t cvt_model_ctor(void *, void *, void *), cvt_model_apply(void *, void *, void *), cvt_select_view(uint8_t *, uint32_t), cvt_set_mode(uint8_t *, uint32_t);

static const struct cvm_site SITES[] = {
#include "tile_sites.inc"
};
enum { S_I2N, S_ICON, S_CTOR, S_APPLY, S_SEL, S_SETMODE };

static int g_fd = -1;
static uintptr_t g_base;
static struct shadow_state *g_shadow;   /* MPC_C2_STATE, mapped at init; NULL if unavailable */
static int g_installed;                 /* set once the patch sites are installed (armed tile) */
static uint8_t *g_sel_owner;            /* latest mode-manager owner, stashed in cvt_select_view */
static int (*g_real_atomic)(int, void *, uint32_t, void *); /* real drmModeAtomicCommit (RTLD_NEXT) */
#define CVT_EXITREQ CVT_DIR "/exitreq"  /* controller creates this file to ask the tile to leave CV mode */

/* Drive the display bridge directly from the mode transition: on ENTER (tile mode, no Menu overlay) set
 * active=1 with a fresh deadline so MPC's own enter-transition flip substitutes the pre-warmed app frame
 * (no "coming soon"); on EXIT clear active so the exit flip shows MPC again. Keyed on (active && !overlay).
 * Gated on g_shadow->ready (set by the app's pre-warm configure), so a bare active write is harmless. */
static void shadow_set(int on) {
    if (!g_shadow) return;
    if (on) {
        struct timespec t;
        if (!clock_gettime(CLOCK_MONOTONIC, &t)) {
            uint64_t dl = (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec
                        + (uint64_t)CVT_SHADOW_HOLD_SEC * 1000000000ull;
            atomic_store_explicit(&g_shadow->deadline_ns, dl, memory_order_release);
        }
        atomic_store_explicit(&g_shadow->active, 1, memory_order_release);
    } else {
        atomic_store_explicit(&g_shadow->active, 0, memory_order_release);
    }
}
static void logf_(const char *fmt, ...) {
    if (g_fd < 0) return;
    char b[1024]; struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    int n = snprintf(b, sizeof b, "%ld.%06ld t%ld ", (long)ts.tv_sec, ts.tv_nsec / 1000, (long)syscall(SYS_gettid));
    va_list ap; va_start(ap, fmt); n += vsnprintf(b + n, sizeof b - n, fmt, ap); va_end(ap);
    if (n >= (int)sizeof b) n = sizeof b - 1;
    b[n++] = '\n'; (void)!write(g_fd, b, n);
}

/* ---- model: append CVT_ID to a private copy of the availability list --------------------------- */
struct vec32 { uint32_t *b, *e, *c; };
#define MAXLIST 512
static int with_tile(const struct vec32 *in, struct vec32 *out, uint32_t *buf) {
    long n = in->e - in->b;
    if (n < 0 || n >= MAXLIST) return 0;
    for (long i = 0; i < n; i++) if (in->b[i] == CVT_ID) return 0;     /* already present: pass through */
    memcpy(buf, in->b, n * sizeof *buf); buf[n] = CVT_ID;
    out->b = buf; out->e = out->c = buf + n + 1;                       /* callees only read and copy it */
    return 1;
}
typedef uint64_t (*fn3)(void *, void *, void *);
uint64_t cvt_model_ctor(void *model, void *list, void *sig) {
    uint32_t buf[MAXLIST]; struct vec32 v;
    fn3 o = (fn3)cvm_tramp_tab[S_CTOR];
    if (!with_tile(list, &v, buf)) return o(model, list, sig);
    logf_("model_ctor: list n=%ld + tile", (long)(((struct vec32 *)list)->e - ((struct vec32 *)list)->b));
    return o(model, &v, sig);
}
uint64_t cvt_model_apply(void *model, void *list, void *props) {
    uint32_t buf[MAXLIST]; struct vec32 v;
    fn3 o = (fn3)cvm_tramp_tab[S_APPLY];
    if (!with_tile(list, &v, buf)) return o(model, list, props);
    logf_("model_apply_list: list n=%ld + tile", (long)(((struct vec32 *)list)->e - ((struct vec32 *)list)->b));
    return o(model, &v, props);
}

/* ---- lifecycle state for the calibrator controller -------------------------------------------- */
static unsigned g_seq; static int g_active = -1, g_overlay = -1; static uint32_t g_last_mode, g_return;
static void publish(uint32_t mode, uint32_t popup) {
    char tmp[] = CVT_DIR "/state.tmp", b[256];
    int n = snprintf(b, sizeof b, "seq=%u\nactive=%d\noverlay=%d\nmode=%u\npopup=%u\nreturn=%u\n",
                     ++g_seq, g_active, g_overlay, mode, popup, g_return);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd >= 0) { (void)!write(fd, b, n); close(fd); rename(tmp, CVT_DIR "/state"); }
}
typedef uint64_t (*fnsel)(uint8_t *, uint32_t);
/* v4 "CV over Main": tapping the tile really selects Main Mode (8320) and the CV app is shown on top of it
 * through the display bridge, so pads, pad banks, transport and the CV track behave exactly as in Main.
 * (v1-v3 entered 0x2BCA with no view: MPC then had no view to route pad hits to, so the pads were dead.)
 * select_view is MPC's single entry for mode switches, popup opens (lr 0x1bec128) and popup closes (which
 * re-select the current mode while +0x148 still names the popup). While the CV layer is up:
 *   Mode Select popup (12545) open   -> overlay=1, MPC's Menu shown;  tile picked again -> CV shown again
 *   any other popup open/close        -> stays up (e.g. 12434 "Progress"); the popup id is logged
 *   any real mode selection           -> EXIT (hardware mode buttons, Menu pick, Main pressed in Main)  */
#define MODE_MAIN  8320u
#define POPUP_BASE 0x3080u
static int g_layer;   /* the CV layer is up over a real Main */
static int g_entering; /* inside set_mode(Main) on behalf of a tile pick */
static void layer_publish(const char *what, uint8_t *owner) {
    uint32_t mode = *(uint32_t *)(owner + 0x14c), popup = *(uint32_t *)(owner + 0xd8);
    int overlay = g_layer && popup == POPUP_MENU;
    if (g_layer == g_active && overlay == g_overlay) return;
    if (!what) what = g_layer != g_active ? (g_layer ? "ENTER" : "EXIT") : (overlay ? "MENU-OVERLAY-OPEN" : "MENU-OVERLAY-CLOSED");
    g_active = g_layer; g_overlay = overlay;
    publish(g_layer ? CVT_ID : mode, popup);
    shadow_set(g_layer && !overlay);
    logf_("%s mode=%u active@80=%u popup=%u return=%u view=%#lx shadow=%d (over-main)", what, mode, *(uint32_t *)(owner + 0x80), popup, g_return,
          (unsigned long)*(uint64_t *)(owner + 0x150), g_layer && !overlay);
}
uint64_t cvt_select_view(uint8_t *owner, uint32_t id) {
    g_sel_owner = owner;   /* stash the mode-manager owner for the exit path */
    fnsel o = (fnsel)cvm_tramp_tab[S_SEL];
    uint32_t shown_pre = *(uint32_t *)(owner + 0x148), mode_pre = *(uint32_t *)(owner + 0x14c);
    if (id == CVT_ID) {                                  /* tile picked: really go to Main, CV on top */
        if (!g_layer) g_return = mode_pre == CVT_ID ? MODE_MAIN : mode_pre;
        /* The Menu-pick caller stores the requested ID in +0x80 (MPC's "active mode") BEFORE select_view
         * (session log: PRE id=8332 active@80=8332). Left at 0x2BCA, Main is shown but MPC's input routing
         * still sees an unknown mode and drops pad hits. Make it exactly what picking the Main tile leaves. */
        uint32_t a80 = *(uint32_t *)(owner + 0x80);
        if (a80 == CVT_ID) *(uint32_t *)(owner + 0x80) = MODE_MAIN;
        uint64_t r = o(owner, MODE_MAIN);
        logf_("tile pick -> Main: active@80 %u -> %u", a80, *(uint32_t *)(owner + 0x80));
        g_layer = *(uint32_t *)(owner + 0x14c) == MODE_MAIN;
        if (!g_layer) logf_("ENTER-FAILED: select_view(Main) left mode=%u", *(uint32_t *)(owner + 0x14c));
        layer_publish(0, owner);
        return r;
    }
    uint64_t r = o(owner, id);
    uint32_t mode = *(uint32_t *)(owner + 0x14c);
    if (g_entering) return r;                             /* set_mode(Main) for a tile pick: decided there */
    if (!g_layer) { if (mode != CVT_ID) g_last_mode = mode; return r; }
    if (id >= POPUP_BASE) {                               /* popup opened over Main */
        if (id != POPUP_MENU) logf_("popup %u over CV layer (kept)", id);
    } else if (shown_pre >= POPUP_BASE && shown_pre != POPUP_MENU && mode == MODE_MAIN) {
        /* a non-Menu popup closing back to Main: keep the CV layer */
    } else {
        g_layer = 0;                                      /* a real mode selection (incl. Main, Menu pick) */
        logf_("leave CV layer: select_view(%u) shown_pre=%u mode_pre=%u", id, shown_pre, mode_pre);
    }
    layer_publish(0, owner);
    return r;
}

/* v4.2: hook MPC's set_mode (0x1beb830), the function a Menu tile pick runs. It stores the new mode through
 * the notifying setter 0x1be9f40(owner+0x30, id) BEFORE calling select_view, then broadcasts "mode changed"
 * (0x1beca00, event 0x10) with that id. In v4.0/4.1 those listeners (pad routing among them) were told
 * 0x2BCA, so pads stayed dead although Main was on screen. Now a CV pick runs the stock set_mode(Main):
 * every listener sees exactly a Main pick, and the CV layer is shown over it. */
typedef uint64_t (*fnset)(uint8_t *, uint32_t);
uint64_t cvt_set_mode(uint8_t *owner, uint32_t id) {
    fnset o = (fnset)cvm_tramp_tab[S_SETMODE];
    if (id != CVT_ID) return o(owner, id);
    g_sel_owner = owner;
    uint32_t mode_pre = *(uint32_t *)(owner + 0x14c);
    if (!g_layer) g_return = mode_pre == CVT_ID ? MODE_MAIN : mode_pre;
    g_entering = 1;
    uint64_t r = o(owner, MODE_MAIN);
    g_entering = 0;
    g_layer = *(uint32_t *)(owner + 0x14c) == MODE_MAIN;
    logf_("set_mode(CV) -> stock set_mode(Main): mode=%u active@80=%u layer=%d", *(uint32_t *)(owner + 0x14c),
          *(uint32_t *)(owner + 0x80), g_layer);
    layer_publish(0, owner);
    return r;
}

/* ---- in-app exit: return MPC to the pre-CV mode when the app ends while in the CV mode --------
 * The CV app grabs the touchscreen for the whole session, so MPC gets no touches to leave the mode
 * on its own. When the app exits (user Cancel or touch timeout) the controller sets CVT_DIR/exitreq;
 * MPC's own per-frame drmModeAtomicCommit (interposed below, on the commit/message thread) polls it
 * and calls the ORIGINAL select_view(owner, g_return) — the exact mode-switch MPC itself uses — to
 * return to the mode the user was in before entering CV. Gated on mode==CVT_ID and a re-entrancy
 * guard; a bare/stale flag is harmless. If anything here faults, the one-shot ARM brings MPC back
 * stock on the auto-restart. */
static void cvt_poll_exit(void) {
    if (!g_installed || !g_sel_owner) return;
    if (access(CVT_EXITREQ, F_OK) != 0) return;         /* no request pending (one cheap stat/frame) */
    uint32_t mode = *(uint32_t *)(g_sel_owner + 0x14c);
    if (!g_layer && mode != CVT_ID) { unlink(CVT_EXITREQ); return; } /* CV not up: drop stale request */
    static volatile int busy = 0;
    if (busy) return;
    busy = 1;
    unlink(CVT_EXITREQ);
    uint32_t rmode = g_layer ? MODE_MAIN : g_return;    /* over-main: already in Main; re-select it to redraw */
    logf_("EXIT-REQ: select_view(owner, %u) from atomic-commit", rmode);
    g_layer = 0;
    ((fnsel)cvm_tramp_tab[S_SEL])(g_sel_owner, rmode);  /* MPC (re)selects the mode: stock frames resume */
    shadow_set(0);
    g_active = 0; g_overlay = 0;
    publish(rmode, POPUP_NONE);
    busy = 0;
}
/* Interpose drmModeAtomicCommit (MPC imports it; called every frame on the commit thread). The real
 * commit still runs first (so the display bridge's drmIoctl substitution is unchanged); we only poll
 * the exit flag afterwards, at a clean frame boundary. No-op until the tile is armed. */
__attribute__((visibility("default")))
int drmModeAtomicCommit(int fd, void *req, uint32_t flags, void *user_data) {
    if (!g_real_atomic) *(void **)&g_real_atomic = dlsym(RTLD_NEXT, "drmModeAtomicCommit");
    int r = g_real_atomic ? g_real_atomic(fd, req, flags, user_data) : -1;
    cvt_poll_exit();
    return r;
}

/* ---- arming -------------------------------------------------------------------------------- */
static int take_start_budget(void) {
    char b[32] = {0}; int fd = open(CVT_DIR "/ARM", O_RDWR | O_CLOEXEC);
    if (fd < 0) return -1;
    ssize_t n = read(fd, b, sizeof b - 1); long left = n > 0 ? strtol(b, 0, 10) : 0;
    if (left > 0) { char o[32]; int m = snprintf(o, sizeof o, "%ld\n", left - 1);
        (void)!ftruncate(fd, 0); (void)!pwrite(fd, o, m, 0); }
    close(fd); return (int)left;
}

__attribute__((constructor)) static void cvt_init(void) {
    char exe[256]; ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return; exe[n] = 0;
    if (strcmp(exe, "/usr/bin/MPC") != 0) return;
    unsetenv("LD_PRELOAD");
    g_fd = open(CVT_DIR "/tile.log", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    int left = take_start_budget();
    logf_("cvmenu-tile v4.2-over-main pid=%d start-budget=%d", (int)getpid(), left);
    if (left <= 0) { logf_("NOT ARMED (no start budget); stock MPC"); return; }
    g_base = (uintptr_t)getauxval(AT_PHDR) - 0x40;
    if (memcmp((void *)(g_base + BUILD_ID_VA), BUILD_ID, 20) != 0) { logf_("ABORT: build-id mismatch"); return; }
    cvt_fn_string_ctor = g_base + VA_STRING_CTOR;
    cvt_fn_imagecache = g_base + VA_IMAGECACHE;
    char err[128] = {0};
    int rc = cvm_install(SITES, CVT_NSITES, g_base, err, sizeof err);
    if (rc) { logf_("ABORT: install rc=%d (%s)%s", rc, err, rc <= -300 ? " PARTIAL" : ""); return; }
    /* Map the display bridge's shared state (if preloaded) so ENTER/EXIT can drive active directly. */
    const char *sp = getenv("MPC_C2_STATE");
    if (sp && *sp) {
        int sfd = open(sp, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
        if (sfd >= 0) {
            struct stat st;
            if (!fstat(sfd, &st) && S_ISREG(st.st_mode) && (off_t)st.st_size == (off_t)sizeof(struct shadow_state)) {
                void *p = mmap(NULL, sizeof(struct shadow_state), PROT_READ | PROT_WRITE, MAP_SHARED, sfd, 0);
                if (p != MAP_FAILED) {
                    struct shadow_state *s = p;
                    if (s->magic == SHADOW_MAGIC) g_shadow = s; else munmap(p, sizeof *s);
                }
            }
            close(sfd);
        }
        logf_("shadow state %s: %s", sp, g_shadow ? "mapped" : "unavailable");
    }
    /* Exit path uses a file-existence flag at CVT_EXITREQ (controller creates it; this process unlinks
     * it after acting), polled per frame by the drmModeAtomicCommit interposer. Clear any stale one. */
    unlink(CVT_EXITREQ);
    g_installed = 1;
    g_active = 0; g_overlay = 0; publish(0, 0);
    logf_("armed: tile id=%u name=\"%s\" icon=%u bytes base=%#lx", CVT_ID, cvt_name, cvt_icon_len, (unsigned long)g_base);
}
#ifdef CVT_SELFTEST
void g_sel_owner_for_test(uint8_t *o) { g_sel_owner = o; g_installed = 1; }
void cvt_test_poll_exit(void) { cvt_poll_exit(); }
#endif
