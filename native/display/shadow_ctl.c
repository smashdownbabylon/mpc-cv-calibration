#define _GNU_SOURCE
/* Local IPC prototype; do not install or use on the device yet. */
#include "shadow_state.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
static int number(const char *s,uint32_t *out){char *end;errno=0;unsigned long v=strtoul(s,&end,0);if(errno||*end||v>UINT32_MAX)return 0;*out=(uint32_t)v;return 1;}
int main(int argc,char **argv){
 if(argc<3){fprintf(stderr,"usage: STATE create | configure FD PLANE FBPROP SHADOWFB FENCEPROP DAMAGEPROP | activate SECONDS | deactivate | status\n");return 2;}
 int init=!strcmp(argv[2],"create"),config=!strcmp(argv[2],"configure");if((init&&argc!=3)||(config&&argc!=9)||(!init&&!config&&strcmp(argv[2],"activate")&&strcmp(argv[2],"deactivate")&&strcmp(argv[2],"status")))return 2;
 int fd=open(argv[1],O_RDWR|O_CLOEXEC|O_NOFOLLOW|(init?(O_CREAT|O_EXCL):0),0600);if(fd<0){perror("state open");return 3;}
 if(init&&ftruncate(fd,sizeof(struct shadow_state))){perror("ftruncate");close(fd);return 3;}
 struct stat st;if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=sizeof(struct shadow_state)){close(fd);return 3;}
 struct shadow_state *s=mmap(NULL,sizeof(*s),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);close(fd);if(s==MAP_FAILED)return 3;
 int rc=0;
 if(init){memset(s,0,sizeof(*s));s->magic=SHADOW_MAGIC;}
 else if(config){uint32_t v[6]={0};if(s->magic!=SHADOW_MAGIC||atomic_load(&s->ready))rc=3;for(int i=0;i<6;i++)if(!number(argv[3+i],&v[i]))rc=2;if(!v[1]||!v[2]||!v[3])rc=2;if(!rc){s->host_fd=v[0];s->plane=v[1];s->fb_property=v[2];s->shadow_fb=v[3];s->fence_property=v[4];s->damage_property=v[5];atomic_store_explicit(&s->ready,1,memory_order_release);}}
 else if(s->magic!=SHADOW_MAGIC||!atomic_load_explicit(&s->ready,memory_order_acquire))rc=3;
 else if(!strcmp(argv[2],"activate")){uint32_t sec=0;struct timespec t;if(argc!=4||!number(argv[3],&sec)||sec<1||sec>5||clock_gettime(CLOCK_MONOTONIC,&t))rc=2;/* XL: allow refresh while active for a flicker-free hold; still auto-expires within SECONDS if refresh stops */else{uint64_t deadline=(uint64_t)t.tv_sec*1000000000ull+t.tv_nsec+(uint64_t)sec*1000000000ull;atomic_store_explicit(&s->deadline_ns,deadline,memory_order_release);atomic_store_explicit(&s->active,1,memory_order_release);}}
 else if(!strcmp(argv[2],"deactivate")){if(argc!=3)rc=2;else atomic_store_explicit(&s->active,0,memory_order_release);}
 else if(argc!=3)rc=2;else printf("ready=%u active=%u shadow_fb=%u copied=%" PRIu64 " passed=%" PRIu64 " failed=%" PRIu64 " in_flight=%" PRIu64 "\n",atomic_load(&s->ready),atomic_load(&s->active),s->shadow_fb,atomic_load(&s->copied),atomic_load(&s->passed),atomic_load(&s->failed),atomic_load(&s->in_flight));
 munmap(s,sizeof(*s));if(init&&rc)unlink(argv[1]);return rc;
}
