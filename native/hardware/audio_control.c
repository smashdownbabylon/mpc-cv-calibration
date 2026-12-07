#define _GNU_SOURCE
#include "audio_ring.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

static int parse(const char *s,unsigned *v){char *e;errno=0;unsigned long n=strtoul(s,&e,10);if(errno||!s[0]||*e||n>10000000)return 0;*v=(unsigned)n;return 1;}
static int collect(struct cv_audio_ring *r,unsigned channel,unsigned wanted,int meters){
 uint64_t cursor=atomic_load_explicit(&r->head,memory_order_acquire);unsigned got=0;double sum[CV_AUDIO_CHANNELS]={0};uint32_t peak[CV_AUDIO_CHANNELS]={0};
 struct timespec start,now,pause={.tv_nsec=1000000};clock_gettime(CLOCK_MONOTONIC,&start);
 while(got<wanted){
  uint64_t head=atomic_load_explicit(&r->head,memory_order_acquire);
  if(head-cursor>CV_AUDIO_SLOTS){fprintf(stderr,"audio ring overrun\n");return 5;}
  if(cursor==head){clock_gettime(CLOCK_MONOTONIC,&now);if(now.tv_sec-start.tv_sec>10){fprintf(stderr,"audio input timed out\n");return 5;}nanosleep(&pause,NULL);continue;}
  struct cv_audio_slot *s=&r->slots[cursor%CV_AUDIO_SLOTS];uint64_t expected=cursor*2+2;
  if(atomic_load_explicit(&s->serial,memory_order_acquire)!=expected){fprintf(stderr,"audio slot not ready\n");return 5;}
  unsigned frames=atomic_load_explicit(&s->frames,memory_order_relaxed),ch=atomic_load_explicit(&s->channels,memory_order_relaxed);
  if(!frames||frames>CV_AUDIO_FRAMES||ch!=CV_AUDIO_CHANNELS){fprintf(stderr,"invalid audio slot\n");return 5;}
  unsigned take=frames;if(take>wanted-got)take=wanted-got;int32_t local[CV_AUDIO_FRAMES*CV_AUDIO_CHANNELS];
  for(size_t i=0;i<(size_t)take*ch;i++)local[i]=(int32_t)atomic_load_explicit(&s->sample[i],memory_order_relaxed);
  if(atomic_load_explicit(&s->serial,memory_order_acquire)!=expected){fprintf(stderr,"audio slot changed during read\n");return 5;}
  for(unsigned i=0;i<take;i++){
   if(meters){for(unsigned j=0;j<ch;j++){int32_t v=local[(size_t)i*ch+j];double f=(double)v/2147483648.;sum[j]+=f*f;uint32_t a=v<0?(uint32_t)(-(int64_t)v):(uint32_t)v;if(a>peak[j])peak[j]=a;}}
   else if(fwrite(&local[(size_t)i*ch+channel],sizeof(int32_t),1,stdout)!=1)return 6;
  }
  got+=take;cursor++;
 }
 if(meters){printf("{\"frames\":%u,\"rate\":44100,\"channels\":[",got);for(unsigned j=0;j<CV_AUDIO_CHANNELS;j++)printf("%s{\"index\":%u,\"rms\":%.8f,\"peak\":%.8f}",j?",":"",j,sqrt(sum[j]/got),(double)peak[j]/2147483648.);puts("]}");}
 return 0;
}
int main(int argc,char **argv){
 if(argc<3){fprintf(stderr,"usage: RING create|arm|disarm|status|meters FRAMES|capture CHANNEL FRAMES\n");return 2;}
 int create=!strcmp(argv[2],"create");int fd=open(argv[1],O_RDWR|O_CLOEXEC|O_NOFOLLOW|(create?O_CREAT|O_EXCL:0),0600);if(fd<0){perror("audio ring");return 3;}
 if(create&&ftruncate(fd,sizeof(struct cv_audio_ring))){close(fd);unlink(argv[1]);return 3;}
 struct stat st;if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=(off_t)sizeof(struct cv_audio_ring)){close(fd);return 3;}
 struct cv_audio_ring *r=mmap(NULL,sizeof(*r),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);close(fd);if(r==MAP_FAILED)return 3;int rc=0;
 if(create){
  memset(r,0,sizeof(*r));atomic_init(&r->enabled,0);atomic_init(&r->writer_busy,0);atomic_init(&r->configured,0);atomic_init(&r->head,0);atomic_init(&r->dropped,0);atomic_init(&r->calls,0);atomic_init(&r->frames,0);atomic_init(&r->rejected,0);
  for(unsigned j=0;j<CV_AUDIO_SLOTS;j++){atomic_init(&r->slots[j].serial,0);atomic_init(&r->slots[j].frames,0);atomic_init(&r->slots[j].channels,0);for(unsigned k=0;k<CV_AUDIO_FRAMES*CV_AUDIO_CHANNELS;k++)atomic_init(&r->slots[j].sample[k],0);}
  r->version=2;r->channels=CV_AUDIO_CHANNELS;r->rate=44100;r->magic=CV_AUDIO_MAGIC;
 }
 else if(r->magic!=CV_AUDIO_MAGIC||r->version!=2||r->channels!=CV_AUDIO_CHANNELS||r->rate!=44100)rc=3;
 else if(!strcmp(argv[2],"arm")&&argc==3)atomic_store_explicit(&r->enabled,1,memory_order_release);
 else if(!strcmp(argv[2],"disarm")&&argc==3)atomic_store_explicit(&r->enabled,0,memory_order_release);
 else if(!strcmp(argv[2],"status")&&argc==3)printf("enabled=%u configured=%u head=%" PRIu64 " calls=%" PRIu64 " frames=%" PRIu64 " dropped=%" PRIu64 " rejected=%" PRIu64 "\n",atomic_load(&r->enabled),atomic_load(&r->configured),atomic_load(&r->head),atomic_load(&r->calls),atomic_load(&r->frames),atomic_load(&r->dropped),atomic_load(&r->rejected));
 else if(!strcmp(argv[2],"meters")&&argc==4){unsigned frames;if(!parse(argv[3],&frames)||!frames||frames>44100)rc=2;else rc=collect(r,0,frames,1);}
 else if(!strcmp(argv[2],"capture")&&argc==5){unsigned channel,frames;if(!parse(argv[3],&channel)||channel>=CV_AUDIO_CHANNELS||!parse(argv[4],&frames)||!frames||frames>44100)rc=2;else rc=collect(r,channel,frames,0);}
 else rc=2;
 munmap(r,sizeof(*r));return rc;
}
