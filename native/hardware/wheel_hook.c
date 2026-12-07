#define _GNU_SOURCE
/* Interpose only whole, identified data-wheel packets while the field is
 * selected. All other input is passed through unchanged. */
#include "wheel_ring.h"
#include <alsa/asoundlib.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static ssize_t (*next_read)(snd_rawmidi_t *,void *,size_t);
static int (*next_close)(snd_rawmidi_t *);
static int (*next_info)(snd_rawmidi_t *,snd_rawmidi_info_t *),(*alloc_info)(snd_rawmidi_info_t **);
static void (*free_info)(snd_rawmidi_info_t *);
static int (*info_card)(const snd_rawmidi_info_t *);
static unsigned int (*info_sub)(const snd_rawmidi_info_t *);
static struct cv_wheel_ring *ring;
static _Atomic uintptr_t verified;
__attribute__((constructor)) static void init(void){
 next_read=(ssize_t(*)(snd_rawmidi_t *,void *,size_t))dlsym(RTLD_NEXT,"snd_rawmidi_read");
 next_close=(int(*)(snd_rawmidi_t *))dlsym(RTLD_NEXT,"snd_rawmidi_close");
 next_info=(int(*)(snd_rawmidi_t *,snd_rawmidi_info_t *))dlsym(RTLD_NEXT,"snd_rawmidi_info");alloc_info=(int(*)(snd_rawmidi_info_t **))dlsym(RTLD_NEXT,"snd_rawmidi_info_malloc");free_info=(void(*)(snd_rawmidi_info_t *))dlsym(RTLD_NEXT,"snd_rawmidi_info_free");
 info_card=(int(*)(const snd_rawmidi_info_t *))dlsym(RTLD_NEXT,"snd_rawmidi_info_get_card");info_sub=(unsigned int(*)(const snd_rawmidi_info_t *))dlsym(RTLD_NEXT,"snd_rawmidi_info_get_subdevice");
 const char *path=getenv("MPC_CV_WHEEL_RING");if(!path||!next_read||!next_close||!next_info||!alloc_info||!free_info||!info_card||!info_sub)return;
 int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW);if(fd<0)return;struct stat st;
 if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=(off_t)sizeof(struct cv_wheel_ring)){close(fd);return;}
 void *p=mmap(NULL,sizeof(struct cv_wheel_ring),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);close(fd);if(p==MAP_FAILED)return;
 struct cv_wheel_ring *r=p;if(r->magic!=CV_WHEEL_MAGIC||r->version!=1){munmap(p,sizeof(*r));return;}ring=r;
}
int snd_rawmidi_close(snd_rawmidi_t *handle){
 if(!next_close){errno=ENOSYS;return -ENOSYS;}uintptr_t expected=(uintptr_t)handle;atomic_compare_exchange_strong(&verified,&expected,0);return next_close(handle);
}
static int check_handle(snd_rawmidi_t *handle){
 uintptr_t cached=atomic_load_explicit(&verified,memory_order_acquire);if(cached)return cached==(uintptr_t)handle;
 snd_rawmidi_info_t *info=NULL;if(alloc_info(&info)<0||!info)return 0;
 int ok=next_info(handle,info)>=0&&info_card(info)==0&&info_sub(info)==1;free_info(info);
 if(ok){uintptr_t zero=0;atomic_compare_exchange_strong_explicit(&verified,&zero,(uintptr_t)handle,memory_order_release,memory_order_relaxed);}
 return ok;
}
ssize_t snd_rawmidi_read(snd_rawmidi_t *handle,void *buffer,size_t size){
 if(!next_read){errno=ENOSYS;return -ENOSYS;}ssize_t n=next_read(handle,buffer,size);int saved_errno=errno;struct cv_wheel_ring *r=ring;
 if(!r||n<=0||!buffer||!atomic_load_explicit(&r->enabled,memory_order_acquire)){errno=saved_errno;return n;}
 struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t)){errno=saved_errno;return n;}uint64_t now=(uint64_t)t.tv_sec*1000000000ull+t.tv_nsec,beat=atomic_load_explicit(&r->heartbeat_ns,memory_order_acquire);
 if(!beat||now<beat||now-beat>2000000000ull){atomic_store_explicit(&r->enabled,0,memory_order_release);errno=saved_errno;return n;}
 unsigned char *b=buffer;int delta=0,valid=(n%3)==0,wheels=0;
 for(ssize_t i=0;valid&&i<n;i+=3){
  if(b[i]<0x80||b[i]>=0xf0||(b[i]&0xe0)==0xc0||b[i+1]>=0x80||b[i+2]>=0x80){valid=0;break;}
  if(b[i]==0xb0&&b[i+1]==0x64&&b[i+2]!=0&&b[i+2]!=64){delta+=b[i+2]<64?b[i+2]:(int)b[i+2]-128;wheels++;}
 }
 if(!valid||!wheels){atomic_fetch_add_explicit(&r->forwarded,1,memory_order_relaxed);errno=saved_errno;return n;}
 if(!check_handle(handle)){atomic_fetch_add_explicit(&r->rejected,1,memory_order_relaxed);errno=saved_errno;return n;}
 ssize_t retained=0;for(ssize_t i=0;i<n;i+=3){
  if(b[i]==0xb0&&b[i+1]==0x64&&b[i+2]!=0&&b[i+2]!=64)continue;
  if(retained!=i){b[retained]=b[i];b[retained+1]=b[i+1];b[retained+2]=b[i+2];}retained+=3;
 }
 int32_t old=atomic_load_explicit(&r->pending,memory_order_relaxed),next;
 do{int64_t sum=(int64_t)old+delta;next=(int32_t)(sum>512?512:sum< -512?-512:sum);}while(!atomic_compare_exchange_weak_explicit(&r->pending,&old,next,memory_order_release,memory_order_relaxed));
 atomic_fetch_add_explicit(&r->suppressed,1,memory_order_relaxed);
 if(retained){atomic_fetch_add_explicit(&r->mixed,1,memory_order_relaxed);errno=saved_errno;return retained;}
 errno=EAGAIN;return -EAGAIN;
}
