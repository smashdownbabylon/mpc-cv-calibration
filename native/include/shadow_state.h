#ifndef SHADOW_STATE_H
#define SHADOW_STATE_H
#include <stdatomic.h>
#include <stdint.h>
#include <stddef.h>
#define SHADOW_MAGIC 0x43325348u
/* Files must be created privately by the supervisor; configuration is immutable except the atomic, owner-published shadow_fb
 * after ready=1 and remains alive until the instrumented process exits. */
struct shadow_state { uint32_t magic; _Atomic uint32_t ready, active; uint32_t host_fd,plane,fb_property; _Atomic uint32_t shadow_fb; uint32_t fence_property,damage_property; _Atomic uint64_t deadline_ns; _Atomic uint64_t copied, passed, failed, in_flight; };
_Static_assert(ATOMIC_INT_LOCK_FREE==2 && ATOMIC_LLONG_LOCK_FREE==2,"shared atomics must be lock-free");
_Static_assert(sizeof(_Atomic uint32_t)==4 && offsetof(struct shadow_state,shadow_fb)==24 && offsetof(struct shadow_state,deadline_ns)==40 && sizeof(struct shadow_state)==80,"shared state ABI mismatch");
#endif
