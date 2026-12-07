#define _GNU_SOURCE
/* Experimental audio tap: never opens an ALSA device, never changes samples,
 * and only copies successful bounded reads into a private nonblocking ring. */
#include "audio_ring.h"
#include <alsa/asoundlib.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static snd_pcm_sframes_t (*next_readi)(snd_pcm_t *,void *,snd_pcm_uframes_t);
static snd_pcm_stream_t (*next_stream)(snd_pcm_t *);
static int (*next_params)(snd_pcm_t *,snd_pcm_hw_params_t *),(*next_close)(snd_pcm_t *);
static int (*get_channels)(const snd_pcm_hw_params_t *,unsigned *),(*get_format)(const snd_pcm_hw_params_t *,snd_pcm_format_t *),(*get_access)(const snd_pcm_hw_params_t *,snd_pcm_access_t *),(*get_rate)(const snd_pcm_hw_params_t *,unsigned *,int *);
static struct cv_audio_ring *ring;
static _Atomic uintptr_t selected;

__attribute__((constructor)) static void init_tap(void){
 next_readi=(snd_pcm_sframes_t (*)(snd_pcm_t *,void *,snd_pcm_uframes_t))dlsym(RTLD_NEXT,"snd_pcm_readi");
 next_stream=(snd_pcm_stream_t (*)(snd_pcm_t *))dlsym(RTLD_NEXT,"snd_pcm_stream");
 next_params=(int (*)(snd_pcm_t *,snd_pcm_hw_params_t *))dlsym(RTLD_NEXT,"snd_pcm_hw_params");next_close=(int (*)(snd_pcm_t *))dlsym(RTLD_NEXT,"snd_pcm_close");
 get_channels=(int (*)(const snd_pcm_hw_params_t *,unsigned *))dlsym(RTLD_NEXT,"snd_pcm_hw_params_get_channels");get_format=(int (*)(const snd_pcm_hw_params_t *,snd_pcm_format_t *))dlsym(RTLD_NEXT,"snd_pcm_hw_params_get_format");get_access=(int (*)(const snd_pcm_hw_params_t *,snd_pcm_access_t *))dlsym(RTLD_NEXT,"snd_pcm_hw_params_get_access");get_rate=(int (*)(const snd_pcm_hw_params_t *,unsigned *,int *))dlsym(RTLD_NEXT,"snd_pcm_hw_params_get_rate");
 const char *path=getenv("MPC_CV_AUDIO_RING");if(!path||!next_readi||!next_stream||!next_params||!next_close||!get_channels||!get_format||!get_access||!get_rate)return;
 int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW);if(fd<0)return;
 struct stat st;if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=(off_t)sizeof(struct cv_audio_ring)){close(fd);return;}
 void *p=mmap(NULL,sizeof(struct cv_audio_ring),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);close(fd);if(p==MAP_FAILED)return;
 struct cv_audio_ring *r=p;if(r->magic!=CV_AUDIO_MAGIC||r->version!=2||r->channels!=CV_AUDIO_CHANNELS||r->rate!=44100){munmap(p,sizeof(*r));return;}ring=r;
}

int snd_pcm_hw_params(snd_pcm_t *pcm,snd_pcm_hw_params_t *params){
 if(!next_params){errno=ENOSYS;return -ENOSYS;}int rc=next_params(pcm,params);int saved_errno=errno;struct cv_audio_ring *r=ring;
 if(r&&rc==0&&next_stream(pcm)==SND_PCM_STREAM_CAPTURE){
  unsigned channels=0,rate=0;int dir=0;snd_pcm_format_t format=SND_PCM_FORMAT_UNKNOWN;snd_pcm_access_t access=SND_PCM_ACCESS_LAST;
  int ok=!get_channels(params,&channels)&&!get_rate(params,&rate,&dir)&&!get_format(params,&format)&&!get_access(params,&access)&&channels==CV_AUDIO_CHANNELS&&rate==44100&&format==SND_PCM_FORMAT_S32_LE&&access==SND_PCM_ACCESS_RW_INTERLEAVED;
  if(ok){uintptr_t expected=0;if(atomic_compare_exchange_strong(&selected,&expected,(uintptr_t)pcm)||expected==(uintptr_t)pcm)atomic_store_explicit(&r->configured,1,memory_order_release);else atomic_fetch_add(&r->rejected,1);}
  else {uintptr_t expected=(uintptr_t)pcm;if(atomic_compare_exchange_strong(&selected,&expected,0))atomic_store(&r->configured,0);atomic_fetch_add(&r->rejected,1);}
 }
 errno=saved_errno;return rc;
}

int snd_pcm_close(snd_pcm_t *pcm){
 if(!next_close){errno=ENOSYS;return -ENOSYS;}uintptr_t expected=(uintptr_t)pcm;
 if(atomic_compare_exchange_strong(&selected,&expected,0)&&ring)atomic_store_explicit(&ring->configured,0,memory_order_release);
 return next_close(pcm);
}

snd_pcm_sframes_t snd_pcm_readi(snd_pcm_t *pcm,void *buffer,snd_pcm_uframes_t requested){
 if(!next_readi){errno=ENOSYS;return -ENOSYS;}
 snd_pcm_sframes_t n=next_readi(pcm,buffer,requested);int saved_errno=errno;
 struct cv_audio_ring *r=ring;
 if(r&&n>0&&buffer&&atomic_load_explicit(&r->enabled,memory_order_acquire)){
  if(atomic_load_explicit(&selected,memory_order_relaxed)==(uintptr_t)pcm){
   atomic_fetch_add_explicit(&r->calls,1,memory_order_relaxed);
   if((uint64_t)n>requested||(uint64_t)n>CV_AUDIO_FRAMES||atomic_exchange_explicit(&r->writer_busy,1,memory_order_acquire))atomic_fetch_add_explicit(&r->dropped,1,memory_order_relaxed);
   else {
    uint64_t index=atomic_load_explicit(&r->head,memory_order_relaxed);struct cv_audio_slot *s=&r->slots[index%CV_AUDIO_SLOTS];
    atomic_exchange_explicit(&s->serial,index*2+1,memory_order_acq_rel);atomic_store_explicit(&s->frames,(uint32_t)n,memory_order_relaxed);atomic_store_explicit(&s->channels,CV_AUDIO_CHANNELS,memory_order_relaxed);
    const uint32_t *src=(const uint32_t *)buffer;size_t total=(size_t)n*CV_AUDIO_CHANNELS;
    for(size_t i=0;i<total;i++)atomic_store_explicit(&s->sample[i],src[i],memory_order_relaxed);
    atomic_store_explicit(&s->serial,index*2+2,memory_order_release);atomic_store_explicit(&r->head,index+1,memory_order_release);
    atomic_fetch_add_explicit(&r->frames,(uint64_t)n,memory_order_relaxed);atomic_store_explicit(&r->writer_busy,0,memory_order_release);
   }
  }
 }
 errno=saved_errno;return n;
}
