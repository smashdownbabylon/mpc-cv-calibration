#include "atomic_bridge.h"
#include <stdlib.h>
#include <string.h>
#define XL_MAX_OBJECTS 64u
#define XL_MAX_PROPS 1024u
#define XL_TEST_ONLY 0x0100u
_Static_assert(sizeof(struct xl_atomic)==56,"64-bit DRM atomic UAPI layout mismatch");
void xl_release(struct xl_request_copy *p){if(!p)return;free(p->objs);free(p->counts);free(p->props);free(p->values);memset(p,0,sizeof(*p));}
/* Only test-owned, valid arrays are accepted. No attempt is made here to safely
 * read arbitrary production pointers. It must not be loaded into MPC. */
int xl_prepare(const struct xl_atomic *in,const struct xl_policy *pol,struct xl_request_copy *out){
 if(!out)return XL_UNSAFE;
 memset(out,0,sizeof(*out));
 if(!in||!pol)return XL_UNSAFE;
 if(!pol->property_discovery_complete||!pol->buffer_ready||!pol->plane_id||!pol->fb_property_id||!pol->shadow_fb_id||(in->flags&XL_TEST_ONLY))return XL_PASS;
 if(!in->count_objs)return XL_PASS;
 if(in->count_objs>XL_MAX_OBJECTS||!in->objs_ptr||!in->count_props_ptr||!in->props_ptr||!in->prop_values_ptr)return XL_UNSAFE;
 const uint32_t *objs=(const void *)(uintptr_t)in->objs_ptr,*counts=(const void *)(uintptr_t)in->count_props_ptr,*props=(const void *)(uintptr_t)in->props_ptr;
 const uint64_t *vals=(const void *)(uintptr_t)in->prop_values_ptr;
 size_t total=0,found=(size_t)-1;unsigned matches=0;
 for(uint32_t i=0;i<in->count_objs;i++){
  if(counts[i]>XL_MAX_PROPS-total)return XL_UNSAFE;
  for(uint32_t j=0;j<counts[i];j++)if(objs[i]==pol->plane_id){size_t k=total+j;
    if((pol->fence_property_id&&props[k]==pol->fence_property_id)||(pol->damage_property_id&&props[k]==pol->damage_property_id))return XL_PASS;
    if(props[k]==pol->fb_property_id){found=k;matches++;}
  }
  total+=counts[i];
 }
 if(matches==0)return XL_PASS;
 if(matches!=1||!total)return XL_UNSAFE;
 out->objs=malloc(in->count_objs*sizeof(*out->objs));out->counts=malloc(in->count_objs*sizeof(*out->counts));out->props=malloc(total*sizeof(*out->props));out->values=malloc(total*sizeof(*out->values));
 if(!out->objs||!out->counts||!out->props||!out->values){xl_release(out);return XL_UNSAFE;}
 memcpy(out->objs,objs,in->count_objs*sizeof(*objs));memcpy(out->counts,counts,in->count_objs*sizeof(*counts));memcpy(out->props,props,total*sizeof(*props));memcpy(out->values,vals,total*sizeof(*vals));
 out->req=*in;out->req.objs_ptr=(uintptr_t)out->objs;out->req.count_props_ptr=(uintptr_t)out->counts;out->req.props_ptr=(uintptr_t)out->props;out->req.prop_values_ptr=(uintptr_t)out->values;out->values[found]=pol->shadow_fb_id;
 return XL_SUBSTITUTE;
}
