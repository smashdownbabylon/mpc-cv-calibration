#ifndef CV_AUDIO_RING_H
#define CV_AUDIO_RING_H
#include <stdatomic.h>
#include <stdint.h>
#define CV_AUDIO_MAGIC 0x31564143u
#define CV_AUDIO_CHANNELS 28u
#define CV_AUDIO_FRAMES 128u
#define CV_AUDIO_SLOTS 256u
/* Private shared memory, single nonblocking capture writer. A slot's serial is
 * odd while being changed and even after publication. Samples are atomic so a
 * reader can detect and discard a slot overwritten while it was copying. */
struct cv_audio_slot {
 _Atomic uint64_t serial;
 _Atomic uint32_t frames,channels;
 _Atomic uint32_t sample[CV_AUDIO_FRAMES*CV_AUDIO_CHANNELS];
};
struct cv_audio_ring {
 uint32_t magic,version,channels,rate;
 _Atomic uint32_t enabled,writer_busy,configured;
 _Atomic uint64_t head,dropped,calls,frames,rejected;
 struct cv_audio_slot slots[CV_AUDIO_SLOTS];
};
_Static_assert(ATOMIC_INT_LOCK_FREE==2 && ATOMIC_LLONG_LOCK_FREE==2,"audio tap requires lock-free atomics");
#endif
