// cvmenu shim — in-memory inline hook installer (AArch64). Shared by the MPC shim and the self-test.
// Never writes files; modifies only this process's private copy of the target text pages.
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include "patch.h"

uint64_t cvm_tramp_tab[CVM_MAX_HOOKS] __attribute__((visibility("hidden")));

// Minimal SHA-256 (FIPS 180-4), used only to check the hook sites before patching.
static const uint32_t K256[64] = {
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,
    0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,
    0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,
    0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
#define ROR(x, n) (((x) >> (n)) | ((x) << (32 - (n))))
static void sha256_block(uint32_t h[8], const uint8_t b[64]) {
    uint32_t w[64], a, c, d, e, f, g, hh, bb;
    for (int i = 0; i < 16; i++) w[i] = (uint32_t)b[4*i] << 24 | (uint32_t)b[4*i+1] << 16 | (uint32_t)b[4*i+2] << 8 | b[4*i+3];
    for (int i = 16; i < 64; i++) {
        uint32_t s0 = ROR(w[i-15], 7) ^ ROR(w[i-15], 18) ^ (w[i-15] >> 3), s1 = ROR(w[i-2], 17) ^ ROR(w[i-2], 19) ^ (w[i-2] >> 10);
        w[i] = w[i-16] + s0 + w[i-7] + s1;
    }
    a = h[0]; bb = h[1]; c = h[2]; d = h[3]; e = h[4]; f = h[5]; g = h[6]; hh = h[7];
    for (int i = 0; i < 64; i++) {
        uint32_t t1 = hh + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K256[i] + w[i];
        uint32_t t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & bb) ^ (a & c) ^ (bb & c));
        hh = g; g = f; f = e; e = d + t1; d = c; c = bb; bb = a; a = t1 + t2;
    }
    h[0] += a; h[1] += bb; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
}
void cvm_sha256(const void *data, size_t len, uint8_t out[32]) {
    uint32_t h[8] = {0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    const uint8_t *p = data; uint8_t blk[64]; size_t i = 0;
    for (; i + 64 <= len; i += 64) sha256_block(h, p + i);
    size_t r = len - i; memset(blk, 0, 64); memcpy(blk, p + i, r); blk[r] = 0x80;
    if (r >= 56) { sha256_block(h, blk); memset(blk, 0, 64); }
    uint64_t bits = (uint64_t)len * 8; for (int k = 0; k < 8; k++) blk[63 - k] = (uint8_t)(bits >> (8 * k));
    sha256_block(h, blk);
    for (int k = 0; k < 8; k++) { out[4*k] = h[k] >> 24; out[4*k+1] = h[k] >> 16; out[4*k+2] = h[k] >> 8; out[4*k+3] = (uint8_t)h[k]; }
}

static int is_adrp(uint32_t i) { return (i & 0x9f000000u) == 0x90000000u; }
// Any PC-relative or control-flow instruction other than ADRP is refused.
static int is_refused(uint32_t i) {
    if ((i & 0x9f000000u) == 0x10000000u) return 1;               // ADR
    if ((i & 0x7c000000u) == 0x14000000u) return 1;               // B / BL
    if ((i & 0xff000010u) == 0x54000000u) return 1;               // B.cond
    if ((i & 0x7e000000u) == 0x34000000u) return 1;               // CBZ/CBNZ
    if ((i & 0x7e000000u) == 0x36000000u) return 1;               // TBZ/TBNZ
    if ((i & 0x3b000000u) == 0x18000000u) return 1;               // LDR (literal), incl. SIMD/PRFM
    if ((i & 0xfe1f0000u) == 0xd61f0000u) return 1;               // BR/BLR/RET/ERET...
    return 0;
}

static int set_prot(uintptr_t a, size_t n, int prot) {
    long pg = sysconf(_SC_PAGESIZE);
    uintptr_t s = a & ~(uintptr_t)(pg - 1), e = (a + n + pg - 1) & ~(uintptr_t)(pg - 1);
    return mprotect((void *)s, e - s, prot);
}

// Validate every site first (prologue hash + relocatability); install nothing unless all pass.
int cvm_install(const struct cvm_site *sites, int n, uintptr_t base, char *err, size_t errlen) {
    if (n > CVM_MAX_HOOKS) { strncpy(err, "too many hooks", errlen); return -1; }
    for (int k = 0; k < n; k++) {
        const uint8_t *p = (const uint8_t *)(base + sites[k].va);
        uint8_t got[32]; cvm_sha256(p, 16, got);
        if (memcmp(got, sites[k].sha256, 32) != 0) { strncpy(err, "hook site mismatch", errlen); return -(100 + k); }
        for (int j = 0; j < 4; j++) {
            uint32_t ins; memcpy(&ins, p + 4 * j, 4);
            if (!is_adrp(ins) && is_refused(ins)) { strncpy(err, "unrelocatable prologue", errlen); return -(200 + k); }
        }
    }
    size_t tsz = (size_t)n * 64;
    uint8_t *tr = mmap(NULL, tsz, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (tr == MAP_FAILED) { strncpy(err, "mmap failed", errlen); return -2; }
    for (int k = 0; k < n; k++) {
        uintptr_t fn = base + sites[k].va;
        uint32_t *t = (uint32_t *)(tr + 64 * k);
        uint64_t *lit = (uint64_t *)(tr + 64 * k + 0x20);
        for (int j = 0; j < 4; j++) {
            uint32_t ins; memcpy(&ins, (void *)(fn + 4 * j), 4);
            if (is_adrp(ins)) {
                uint32_t rd = ins & 31;
                int64_t imm = (int64_t)((((ins >> 5) & 0x7ffffu) << 2) | ((ins >> 29) & 3u));
                if (imm & (1 << 20)) imm -= (1 << 21);
                uint64_t page = ((fn + 4 * j) & ~(uint64_t)0xfff) + (uint64_t)(imm << 12);
                lit[j] = page;
                uintptr_t at = (uintptr_t)&t[j], la = (uintptr_t)&lit[j];
                uint32_t imm19 = (uint32_t)(((int64_t)(la - at) >> 2) & 0x7ffff);
                t[j] = 0x58000000u | (imm19 << 5) | rd;                 // LDR Xd, =page
            } else {
                t[j] = ins;
            }
        }
        t[4] = 0x58000050u;                                             // LDR X16, #8
        t[5] = 0xd61f0200u;                                             // BR X16
        uint64_t back = fn + 16; memcpy(&t[6], &back, 8);
        cvm_tramp_tab[sites[k].slot] = (uint64_t)(uintptr_t)t;
    }
    __builtin___clear_cache((char *)tr, (char *)tr + tsz);
    if (mprotect(tr, tsz, PROT_READ | PROT_EXEC) != 0) { strncpy(err, "mprotect tramp failed", errlen); return -3; }
    for (int k = 0; k < n; k++) {
        uintptr_t fn = base + sites[k].va;
        uint8_t patch[16];
        uint32_t i0 = 0x58000050u, i1 = 0xd61f0200u;                     // LDR X16,#8 ; BR X16
        uint64_t dst = (uint64_t)(uintptr_t)sites[k].stub;
        memcpy(patch, &i0, 4); memcpy(patch + 4, &i1, 4); memcpy(patch + 8, &dst, 8);
        if (set_prot(fn, 16, PROT_READ | PROT_WRITE | PROT_EXEC) != 0) { strncpy(err, "mprotect text rw failed", errlen); return -(300 + k); }
        memcpy((void *)fn, patch, 16);
        __builtin___clear_cache((char *)fn, (char *)fn + 16);
        if (set_prot(fn, 16, PROT_READ | PROT_EXEC) != 0) { strncpy(err, "mprotect text rx failed", errlen); return -(400 + k); }
    }
    return 0;
}
