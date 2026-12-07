// On-device unit test for libcvmenu_tile logic, linked with tile.c/tile.S (constructor stays inert: exe != /usr/bin/MPC).
// Replaces the MPC callees with fakes and checks: x8-sret fast/slow paths, register preservation on passthrough,
// list append/copy semantics, select_view state transitions. Runs in /tmp, touches nothing else.
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#ifndef CVT_DIR
#define CVT_DIR "/tmp/cvmenu-tile"
#endif
#include "patch.h"
extern uint64_t cvt_fn_string_ctor, cvt_fn_imagecache; extern const char cvt_name[]; extern const uint8_t cvt_icon_png[]; extern const uint32_t cvt_icon_len;
void cvt_id_to_name(void), cvt_icon_for(void);
uint64_t cvt_model_ctor(void *, void *, void *), cvt_model_apply(void *, void *, void *), cvt_select_view(uint8_t *, uint32_t);
static int fails; static void ck(int c, const char *m) { printf("%s %s\n", c ? "PASS" : "FAIL", m); fails += !c; }
// fakes
static void *g_ctor_this; static const char *g_ctor_s;
static void fake_ctor(void **thisp, const char *s) { g_ctor_this = thisp; g_ctor_s = s; *thisp = (void *)s; }
__attribute__((used)) const void *g_ic_data; __attribute__((used)) int g_ic_len; __attribute__((used)) void *g_ic_x8;
__attribute__((naked)) static void fake_imagecache(void) { __asm__("adrp x9, g_ic_x8\n str x8, [x9, :lo12:g_ic_x8]\n mov x9, #0x1234\n str x9, [x8]\n"
  "adrp x9, g_ic_data\n str x0, [x9, :lo12:g_ic_data]\n adrp x9, g_ic_len\n str w1, [x9, :lo12:g_ic_len]\n ret"); }
__attribute__((used)) uint64_t g_orig_id, g_orig_x8, g_orig_x19;
__attribute__((naked)) static void fake_orig(void) { __asm__("adrp x9, g_orig_id\n str x0, [x9, :lo12:g_orig_id]\n adrp x9, g_orig_x8\n str x8, [x9, :lo12:g_orig_x8]\n"
  "adrp x9, g_orig_x19\n str x19, [x9, :lo12:g_orig_x19]\n mov x9, #0x7777\n str x9, [x8]\n mov x0, x8\n ret"); }
static uint64_t call_sret(void (*f)(void), uint32_t id, uint64_t *slot) {
    register uint64_t x0 __asm__("x0") = id; register uint64_t *x8 __asm__("x8") = slot;
    __asm__ volatile("blr %2" : "+r"(x0) : "r"(x8), "r"(f) : "x1","x2","x3","x4","x5","x6","x7","x9","x10","x11","x12","x13","x14","x15","x16","x17","x30","memory","cc");
    return x0; }
struct vec32 { uint32_t *b, *e, *c; };
static struct vec32 g_seen; static uint32_t g_seen_buf[600]; static void *g_seen_a2;
static uint64_t fake_model(void *m, void *l, void *a2) { struct vec32 *v = l; long n = v->e - v->b; memcpy(g_seen_buf, v->b, n * 4);
    g_seen.b = g_seen_buf; g_seen.e = g_seen_buf + n; g_seen_a2 = a2; return 0x55; }
static uint32_t g_sel_last; static int g_sel_calls;
static uint64_t fake_sel(uint8_t *o, uint32_t id) { g_sel_last = id; g_sel_calls++; *(uint32_t *)(o + 0x148) = id;
    if (id >= 0x3080) *(uint32_t *)(o + 0xd8) = id; else { *(uint32_t *)(o + 0x14c) = id; *(uint32_t *)(o + 0xd8) = 0x3080; } return 9; }
static int state_has(const char *kv) { char b[512] = {0}; FILE *f = fopen(CVT_DIR "/state", "r"); if (!f) return 0; fread(b, 1, sizeof b - 1, f); fclose(f); return strstr(b, kv) != 0; }
void g_sel_owner_for_test(uint8_t *), cvt_test_poll_exit(void);
uint64_t cvt_set_mode(uint8_t *, uint32_t);
static uint32_t g_set_last; static uint64_t fake_set(uint8_t *o, uint32_t id) { g_set_last = id; *(uint32_t *)(o + 0x80) = id; return cvt_select_view(o, id); }
int main(void) {
    mkdir(CVT_DIR, 0755);
    cvt_fn_string_ctor = (uint64_t)fake_ctor; cvt_fn_imagecache = (uint64_t)fake_imagecache;
    cvm_tramp_tab[0] = cvm_tramp_tab[1] = (uint64_t)fake_orig;
    cvm_tramp_tab[2] = cvm_tramp_tab[3] = (uint64_t)fake_model; cvm_tramp_tab[4] = (uint64_t)fake_sel; cvm_tramp_tab[5] = (uint64_t)fake_set;
    uint64_t slot = 0, r;
    r = call_sret(cvt_id_to_name, 0x2BCA, &slot);
    ck(g_ctor_this == &slot && slot == (uint64_t)cvt_name && r == (uint64_t)&slot && !strcmp(cvt_name, "CV Calibration"), "id_to_name(0x2BCA) builds \"CV Calibration\" at x8, returns x8");
    slot = 0; register uint64_t keep __asm__("x19") = 0xabcdef; __asm__ volatile("" : "+r"(keep));
    r = call_sret(cvt_id_to_name, 8320, &slot);
    ck(g_orig_id == 8320 && g_orig_x8 == (uint64_t)&slot && slot == 0x7777 && r == (uint64_t)&slot, "id_to_name(8320) passes through to original with x0/x8 intact");
    slot = 0; r = call_sret(cvt_icon_for, 0x2BCA, &slot);
    ck(g_ic_x8 == &slot && slot == 0x1234 && g_ic_data == cvt_icon_png && g_ic_len == (int)cvt_icon_len && r == (uint64_t)&slot, "icon_for(0x2BCA) -> ImageCache(png,len) at x8");
    ck(cvt_icon_len > 100 && !memcmp(cvt_icon_png, "\x89PNG\r\n\x1a\n", 8), "embedded icon is a PNG");
    slot = 0; g_orig_id = 0; r = call_sret(cvt_icon_for, 8356, &slot);
    ck(g_orig_id == 8356 && slot == 0x7777, "icon_for(8356) passes through");
    uint32_t L[3] = {8320, 8356, 8448}; struct vec32 v = {L, L + 3, L + 3};
    r = cvt_model_ctor((void *)1, &v, (void *)0xbeef);
    ck(r == 0x55 && g_seen.e - g_seen.b == 4 && g_seen_buf[3] == 0x2BCA && g_seen_buf[0] == 8320 && g_seen_a2 == (void *)0xbeef, "model_ctor sees list + 0x2BCA, other args intact");
    ck(v.e - v.b == 3 && v.b == L, "caller's list untouched");
    uint32_t L2[2] = {8320, 0x2BCA}; struct vec32 v2 = {L2, L2 + 2, L2 + 2};
    cvt_model_apply((void *)1, &v2, 0); ck(g_seen.e - g_seen.b == 2, "model_apply: no duplicate when already present");
    uint8_t owner[0x200] = {0};
    cvt_select_view(owner, 8356); ck(!state_has("active=1"), "plain mode change: not active");
    cvt_select_view(owner, 12545); *(uint32_t *)(owner + 0x80) = 0x2BCA; cvt_select_view(owner, 0x2BCA);
    ck(*(uint32_t *)(owner + 0x80) == 8320, "Menu pick: active@80 rewritten 0x2BCA -> Main");
    ck(g_sel_last == 8320 && *(uint32_t *)(owner + 0x14c) == 8320, "tile pick really selects Main (8320)");
    ck(state_has("active=1") && state_has("overlay=0") && state_has("mode=11210") && state_has("return=8356"), "ENTER published (mode=11210, return=prior)");
    cvt_select_view(owner, 12434); ck(state_has("active=1") && state_has("overlay=0"), "Progress popup opens: CV layer kept");
    cvt_select_view(owner, 8320); ck(state_has("active=1") && state_has("overlay=0"), "popup closes back to Main: CV layer kept");
    cvt_select_view(owner, 12545); ck(state_has("active=1") && state_has("overlay=1"), "Mode Select popup -> overlay=1");
    cvt_select_view(owner, 0x2BCA); ck(state_has("overlay=0") && state_has("active=1") && g_sel_last == 8320, "tile picked again -> CV shown over Main");
    cvt_select_view(owner, 8320); ck(state_has("active=0") && state_has("mode=8320"), "Main pressed in Main -> EXIT");
    cvt_select_view(owner, 12545); cvt_select_view(owner, 0x2BCA); cvt_select_view(owner, 12545); cvt_select_view(owner, 8332);
    ck(state_has("active=0") && state_has("mode=8332"), "Menu pick of another tile -> EXIT");
    cvt_select_view(owner, 0x2BCA); cvt_select_view(owner, 8324); ck(state_has("active=0") && state_has("mode=8324"), "hardware mode button -> EXIT");
    cvt_select_view(owner, 0x2BCA); ck(state_has("active=1"), "re-ENTER");
    cvt_select_view(owner, 8324); ck(state_has("active=0"), "reset to Track View");
    cvt_select_view(owner, 12545); cvt_set_mode(owner, 0x2BCA);
    ck(g_set_last == 8320 && *(uint32_t *)(owner + 0x80) == 8320 && *(uint32_t *)(owner + 0x14c) == 8320, "set_mode(CV) runs stock set_mode(Main): listeners see Main");
    ck(state_has("active=1") && state_has("overlay=0") && state_has("return=8324"), "set_mode(CV): CV layer up, return=Track View");
    cvt_select_view(owner, 12545); ck(state_has("overlay=1"), "Menu over CV layer");
    cvt_set_mode(owner, 0x2BCA); ck(state_has("active=1") && state_has("overlay=0"), "CV picked again from Menu: layer kept, not an exit");
    cvt_set_mode(owner, 8326); ck(state_has("active=0") && state_has("mode=8326") && g_set_last == 8326, "set_mode(other) passes through and exits");
    cvt_set_mode(owner, 0x2BCA); ck(state_has("active=1"), "re-ENTER via set_mode");
    g_sel_owner_for_test(owner); int c0 = g_sel_calls; creat(CVT_DIR "/exitreq", 0644); cvt_test_poll_exit();
    ck(state_has("active=0") && g_sel_calls == c0 + 1 && g_sel_last == 8320 && access(CVT_DIR "/exitreq", F_OK) != 0, "exit request leaves the CV layer and redraws Main");
    printf("%s (%d failures)\n", fails ? "SELFTEST FAILED" : "SELFTEST OK", fails); return fails != 0;
}
