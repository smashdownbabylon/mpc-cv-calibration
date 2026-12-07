#define _GNU_SOURCE
#include "wheel_ring.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
static volatile sig_atomic_t stopping;
static void stop(int sig){(void)sig;stopping=1;}
static uint64_t ns(void){struct timespec t;if(clock_gettime(CLOCK_MONOTONIC,&t))return 0;return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
int main(int argc,char **argv){
 if(argc<3){fprintf(stderr,"usage: RING create|focus 0|1|status|pump\n");return 2;}
 int create=!strcmp(argv[2],"create");int fd=open(argv[1],O_RDWR|O_CLOEXEC|O_NOFOLLOW|(create?O_CREAT|O_EXCL:0),0600);if(fd<0){perror("wheel ring");return 3;}
 if(create&&ftruncate(fd,sizeof(struct cv_wheel_ring))){close(fd);unlink(argv[1]);return 3;}
 struct stat st;if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=(off_t)sizeof(struct cv_wheel_ring)){close(fd);return 3;}
 struct cv_wheel_ring *r=mmap(NULL,sizeof(*r),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);close(fd);if(r==MAP_FAILED)return 3;int rc=0;
 if(create){memset(r,0,sizeof(*r));atomic_init(&r->enabled,0);atomic_init(&r->pending,0);atomic_init(&r->heartbeat_ns,0);atomic_init(&r->forwarded,0);atomic_init(&r->suppressed,0);atomic_init(&r->mixed,0);atomic_init(&r->rejected,0);r->version=1;r->magic=CV_WHEEL_MAGIC;}
 else if(r->magic!=CV_WHEEL_MAGIC||r->version!=1)rc=3;
 else if(!strcmp(argv[2],"status")&&argc==3)printf("enabled=%u pending=%d suppressed=%" PRIu64 " forwarded=%" PRIu64 " rejected=%" PRIu64 "\n",atomic_load(&r->enabled),atomic_load(&r->pending),atomic_load(&r->suppressed),atomic_load(&r->forwarded),atomic_load(&r->rejected));
 else if(!strcmp(argv[2],"focus")&&argc==4&&(!strcmp(argv[3],"0")||!strcmp(argv[3],"1"))){
  unsigned on=(unsigned)(argv[3][0]-'0');uint64_t beat=atomic_load_explicit(&r->heartbeat_ns,memory_order_acquire),current=ns();
  if(on&&(!current||!beat||current<beat||current-beat>2000000000ull))rc=4;
  else{if(!on)atomic_store(&r->pending,0);atomic_store_explicit(&r->enabled,on,memory_order_release);}
 }
 else if(!strcmp(argv[2],"pump")&&argc==3){
  struct sigaction sa={0};sa.sa_handler=stop;sigaction(SIGTERM,&sa,NULL);sigaction(SIGINT,&sa,NULL);signal(SIGPIPE,SIG_IGN);int flags=fcntl(STDOUT_FILENO,F_GETFL);if(flags<0||fcntl(STDOUT_FILENO,F_SETFL,flags|O_NONBLOCK)<0)rc=3;
  while(!rc&&!stopping){
   uint64_t t=ns();if(!t){rc=3;break;}atomic_store_explicit(&r->heartbeat_ns,t,memory_order_release);int32_t delta=atomic_exchange_explicit(&r->pending,0,memory_order_acq_rel);
   if(delta){char buf[32];int n=snprintf(buf,sizeof(buf),"%d\n",delta);ssize_t written=write(STDOUT_FILENO,buf,(size_t)n);if(written!=n){rc=5;break;}}
   struct timespec wait={.tv_nsec=10000000};nanosleep(&wait,NULL);
  }
  atomic_store_explicit(&r->enabled,0,memory_order_release);atomic_store(&r->pending,0);atomic_store(&r->heartbeat_ns,0);if(flags>=0)fcntl(STDOUT_FILENO,F_SETFL,flags);
 }
 else rc=2;
 munmap(r,sizeof(*r));return rc;
}
