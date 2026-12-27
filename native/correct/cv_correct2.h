/* Per-output CV playback-correction table (v2, takeover tile). Created by the tile before MPC starts,
 * mapped once by cv_correct_hook2.so inside MPC, written only by cv_correct_ctl2.
 * Each output has its own message format (MIDI status byte + MSB/LSB controller numbers), its own map,
 * its own on/off switch and its own seqlock (odd seq = that output's map is being replaced). */
#ifndef CV_CORRECT2_H
#define CV_CORRECT2_H
#include <stdatomic.h>
#include <stdint.h>
#define CVC2_MAGIC 0x32435643u   /* "CVC2" */
#define CVC2_VERSION 1u
#define CVC2_CODES 16384u
#define CVC2_OUTPUTS 8u
struct cvc2_output {
  _Atomic uint32_t configured; /* 1 = status/cc_msb/cc_lsb describe this output's pitch message */
  uint8_t status, cc_msb, cc_lsb, reserved0;  /* e.g. CV 1: 0xbf (ch16 CC), 0, 1 */
  _Atomic uint32_t seq;        /* odd while the map is being replaced */
  _Atomic uint32_t enabled;    /* 1 = rewrite this output's pitch codes */
  _Atomic uint32_t valid;      /* 1 = map holds a complete, checked profile table */
  uint32_t reserved1;
  char profile[40];            /* profile id the map was built from (NUL-terminated) */
  _Atomic uint64_t rewritten, unchanged, bypassed, busy;
  _Atomic uint16_t map[CVC2_CODES];
};
struct cvc2_table {
  uint32_t magic, version, outputs, reserved;
  _Atomic uint64_t other_fd;   /* matching byte pattern on a non-MIDI fd (never rewritten) */
  struct cvc2_output out[CVC2_OUTPUTS];
};
#endif
