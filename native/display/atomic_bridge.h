#ifndef XL_ATOMIC_BRIDGE_H
#define XL_ATOMIC_BRIDGE_H
#include <stddef.h>
#include <stdint.h>
/* Offline-only UAPI-shaped request. This is not an ioctl interposer. */
struct xl_atomic { uint32_t flags, count_objs; uint64_t objs_ptr, count_props_ptr, props_ptr, prop_values_ptr, reserved, user_data; };
struct xl_request_copy { struct xl_atomic req; uint32_t *objs, *counts, *props; uint64_t *values; };
struct xl_policy { uint32_t plane_id, fb_property_id, fence_property_id, damage_property_id, shadow_fb_id; int property_discovery_complete, buffer_ready; };
enum xl_result { XL_PASS=0, XL_SUBSTITUTE=1, XL_UNSAFE=-1 };
int xl_prepare(const struct xl_atomic *in,const struct xl_policy *policy,struct xl_request_copy *out);
void xl_release(struct xl_request_copy *copy);
#endif
