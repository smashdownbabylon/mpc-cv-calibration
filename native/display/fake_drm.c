#include "atomic_bridge.h"
#include <stdint.h>
#include <errno.h>
#include <stdatomic.h>
#include <pthread.h>
static pthread_mutex_t mu=PTHREAD_MUTEX_INITIALIZER;
static _Atomic uint64_t received;static _Atomic int called;static void *last_arg;static uint32_t saved_flags;static uint64_t saved_user;static int captured_ok;
int drmIoctl(int fd,unsigned long req,void *arg){(void)fd;(void)req;pthread_mutex_lock(&mu);atomic_fetch_add(&called,1);last_arg=arg;struct xl_atomic *a=arg;uint32_t *counts=(void*)(uintptr_t)a->count_props_ptr;uint64_t *v=(void*)(uintptr_t)a->prop_values_ptr;size_t offset=a->count_objs==4&&counts[0]==10?8:0;atomic_store(&received,v[offset]);saved_flags=a->flags;saved_user=a->user_data;
 if(a->count_objs==4){uint32_t expected_obj[]={34,40,82,84},expected_count[]={10,2,2,1},expected_props[]={9,10,11,12,13,14,15,16,17,20,17,20,22,23,20};uint32_t *o=(void*)(uintptr_t)a->objs_ptr,*p=(void*)(uintptr_t)a->props_ptr;captured_ok=1;for(unsigned i=0;i<4;i++)if(o[i]!=expected_obj[i]||counts[i]!=expected_count[i])captured_ok=0;for(unsigned i=0;i<15;i++)if(p[i]!=expected_props[i]||v[i]!=(i==8?1234:(uint64_t)(i+1)))captured_ok=0;}
pthread_mutex_unlock(&mu);errno=EAGAIN;return 7;}
int fake_capture_ok(void){return captured_ok;}
uint64_t fake_value(void){return atomic_load(&received);}int fake_called(void){return atomic_load(&called);}void *fake_arg(void){return last_arg;}uint32_t fake_flags(void){return saved_flags;}uint64_t fake_user(void){return saved_user;}
