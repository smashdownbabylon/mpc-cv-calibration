/* Shared CV1 playback-correction table: created before MPC starts (25-cv-prepare), mapped once by
 * cv_correct_hook.so inside MPC, written only by cv_correct_ctl (seqlock: odd seq = update in progress). */
#ifndef CV_CORRECT_H
#define CV_CORRECT_H
#include <stdatomic.h>
#include <stdint.h>
#define CVC_MAGIC 0x31435643u   /* "CVC1" */
#define CVC_VERSION 1u
#define CVC_CODES 16384u
struct cv_correct_table {
  uint32_t magic, version;
  _Atomic uint32_t seq;        /* odd while the map is being replaced */
  _Atomic uint32_t enabled;    /* 1 = rewrite MPC's CV1 pitch codes */
  _Atomic uint32_t valid;      /* 1 = map holds a complete, checked profile table */
  uint32_t reserved;
  char profile[40];            /* profile id the map was built from (NUL-terminated) */
  _Atomic uint64_t rewritten;  /* pitch messages whose code changed */
  _Atomic uint64_t unchanged;  /* pitch messages whose corrected code equalled the native one */
  _Atomic uint64_t bypassed;   /* pitch messages passed through because disabled/invalid */
  _Atomic uint64_t busy;       /* pitch messages passed through during a table update */
  _Atomic uint64_t other_fd;   /* matching byte pattern on a non-MIDI fd (never rewritten) */
  _Atomic uint16_t map[CVC_CODES];
};
#endif
