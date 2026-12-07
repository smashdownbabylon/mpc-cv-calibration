#ifndef CV_WHEEL_RING_H
#define CV_WHEEL_RING_H
#include <stdatomic.h>
#include <stdint.h>
#define CV_WHEEL_MAGIC 0x31485743u
struct cv_wheel_ring {
 uint32_t magic,version;
 _Atomic uint32_t enabled;
 _Atomic int32_t pending;
 _Atomic uint64_t heartbeat_ns,forwarded,suppressed,mixed,rejected;
};
_Static_assert(ATOMIC_INT_LOCK_FREE==2 && ATOMIC_LLONG_LOCK_FREE==2,"wheel input requires lock-free atomics");
#endif
