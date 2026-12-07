#pragma once
#include <stdint.h>
#include <stddef.h>
#define CVM_MAX_HOOKS 12
struct cvm_site { uint64_t va; uint8_t sha256[32]; void (*stub)(void); int slot; const char *name; };  // sha256 of the 16 bytes at va
void cvm_sha256(const void *data, size_t len, uint8_t out[32]);
struct cvm_ctx { uint64_t x[9]; uint64_t k; uint64_t ret0, ret1; };   // layout matches wrap.S (sp+0x10)
extern uint64_t cvm_tramp_tab[CVM_MAX_HOOKS];
int cvm_install(const struct cvm_site *sites, int n, uintptr_t base, char *err, size_t errlen);
void cvm_pre(struct cvm_ctx *c, uint64_t lr);
void cvm_post(struct cvm_ctx *c, uint64_t lr);
#define STUBDECL(k) void cvm_stub_##k(void)
STUBDECL(0); STUBDECL(1); STUBDECL(2); STUBDECL(3); STUBDECL(4); STUBDECL(5);
STUBDECL(6); STUBDECL(7); STUBDECL(8); STUBDECL(9); STUBDECL(10); STUBDECL(11);
