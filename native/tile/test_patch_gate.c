// Host test for the tile's install gate (patch.c): SHA-256 against FIPS 180-4 vectors, and cvm_install
// refusing a site whose prologue hash differs (nothing patched) or that passes the hash but is unrelocatable.
#include <stdio.h>
#include <string.h>
#include "patch.h"
static int fails;
static void ck(int ok, const char *what) { printf("%s %s\n", ok ? "ok  " : "FAIL", what); fails += !ok; }
static int hex_eq(const uint8_t h[32], const char *hex) { char s[65]; for (int i = 0; i < 32; i++) sprintf(s + 2*i, "%02x", h[i]); return !strcmp(s, hex); }
void cvm_stub_0(void){} void cvm_stub_1(void){} void cvm_stub_2(void){} void cvm_stub_3(void){} void cvm_stub_4(void){} void cvm_stub_5(void){}
void cvm_stub_6(void){} void cvm_stub_7(void){} void cvm_stub_8(void){} void cvm_stub_9(void){} void cvm_stub_10(void){} void cvm_stub_11(void){}
static void stub(void) {}
int main(void) {
    uint8_t h[32]; char err[64];
    cvm_sha256("", 0, h);    ck(hex_eq(h, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"), "sha256 empty");
    cvm_sha256("abc", 3, h); ck(hex_eq(h, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"), "sha256 abc");
    const char *m = "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq";
    cvm_sha256(m, strlen(m), h); ck(hex_eq(h, "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"), "sha256 two blocks");
    static uint8_t code[16] = {0x1f,0x20,0x03,0xd5, 0x1f,0x20,0x03,0xd5, 0x00,0x00,0x00,0x14, 0x1f,0x20,0x03,0xd5}; // NOP,NOP,B .,NOP
    uint8_t before[16]; memcpy(before, code, 16);
    struct cvm_site s = { 0, {0}, stub, 0, "t" };
    int rc = cvm_install(&s, 1, (uintptr_t)code, err, sizeof err);
    ck(rc == -100 && !strcmp(err, "hook site mismatch") && !memcmp(code, before, 16), "wrong hash refused, nothing written");
    cvm_sha256(code, 16, s.sha256);
    rc = cvm_install(&s, 1, (uintptr_t)code, err, sizeof err);
    ck(rc == -200 && !memcmp(code, before, 16), "matching hash passes the gate (then refused: B is unrelocatable)");
    printf("%s (%d failures)\n", fails ? "GATE FAILED" : "GATE OK", fails); return fails != 0;
}
