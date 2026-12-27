#define _GNU_SOURCE
/* Experimental, bounded exclusive touchscreen reader. Never run against the
 * MPC without specific approval and an independent recovery supervisor.
 * It does not modify, forward, synthesize, or persist input events. */
#include "touch_decoder.h"
#include <glob.h>
#include <fcntl.h>
#include <signal.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <errno.h>
#ifdef CV_TOUCH_MOCK
#include "mock_redirect.h"
#endif
static volatile sig_atomic_t stopping;
static void on_signal(int s){(void)s;stopping=1;}
static int empty_slots(int fd){int32_t values[CV_SLOTS+1];values[0]=ABS_MT_TRACKING_ID;if(ioctl(fd,EVIOCGMTSLOTS(sizeof(values)),values)<0)return -1;for(int i=1;i<=CV_SLOTS;i++)if(values[i]>=0)return 0;return 1;}
/* Discard the ambiguous gesture, then resume when every finger is lifted. */
static int resync_touch(int fd,time_t end_time){
 struct input_event discard[64];
 while(!stopping){
  struct timespec ts;if(clock_gettime(CLOCK_MONOTONIC,&ts)||(end_time&&ts.tv_sec>=end_time))return -1;
  ssize_t n=read(fd,discard,sizeof(discard));
  if(n>0){if(n%(ssize_t)sizeof(*discard))return -1;continue;}
  if(n<0&&errno==EINTR)continue;
  if(n<0&&(errno==EAGAIN||errno==EWOULDBLOCK)){
   int idle=empty_slots(fd);if(idle<0)return -1;if(idle==1)return 0;
   struct pollfd p={.fd=fd,.events=POLLIN};int r=poll(&p,1,30);if(r<0&&errno!=EINTR)return -1;if(r>0&&(p.revents&(POLLERR|POLLHUP|POLLNVAL)))return -1;continue;
  }
  return -1;
 }
 return -1;
}
static int open_touch(void){
 /* Default: the XL's panel (ILI210x on I2C). CV_TOUCH_NAME names another device (any bus), e.g. an emulator's. */
 const char *want=getenv("CV_TOUCH_NAME");int any_bus=want&&*want;if(!any_bus)want="ILI210x Touchscreen";
 glob_t g={0};int chosen=-1,count=0;if(glob("/dev/input/event*",0,NULL,&g))return -1;
 for(size_t i=0;i<g.gl_pathc;i++){
  int f=open(g.gl_pathv[i],O_RDONLY|O_NONBLOCK|O_CLOEXEC|O_NOFOLLOW);if(f<0)continue;
  char name[128]={0};struct input_id id={0};
  if(ioctl(f,EVIOCGNAME(sizeof(name)),name)>=0&&!strcmp(name,want)&&ioctl(f,EVIOCGID,&id)>=0&&(any_bus||id.bustype==0x18)){count++;if(chosen<0)chosen=f;else close(f);}else close(f);
 }
 globfree(&g);if(count!=1){if(chosen>=0)close(chosen);errno=ENODEV;return -1;}return chosen;
}
static int emit(const char *s,size_t n){ssize_t r;do{r=write(STDOUT_FILENO,s,n);}while(r<0&&errno==EINTR&&!stopping);return r==(ssize_t)n?0:-1;}
int main(int argc,char **argv){
 if(argc!=3||strcmp(argv[1],"--approved-touch-test")){fprintf(stderr,"requires --approved-touch-test SECONDS; never run without separate approval\n");return 2;}
 char *end;long seconds=strtol(argv[2],&end,10);if(*end||seconds<0||seconds>120)return 2;
 int fd=open_touch();if(fd<0){perror("touch discovery");return 3;}
 struct input_absinfo slots={0},x={0},y={0};
 if(ioctl(fd,EVIOCGABS(ABS_MT_SLOT),&slots)<0||slots.minimum!=0||slots.maximum!=CV_SLOTS-1||ioctl(fd,EVIOCGABS(ABS_MT_POSITION_X),&x)<0||ioctl(fd,EVIOCGABS(ABS_MT_POSITION_Y),&y)<0||x.minimum>=x.maximum||y.minimum>=y.maximum||empty_slots(fd)!=1){fprintf(stderr,"touch capabilities or idle state not verified\n");close(fd);return 4;}
 int flags=fcntl(STDOUT_FILENO,F_GETFL);if(flags<0||fcntl(STDOUT_FILENO,F_SETFL,flags|O_NONBLOCK)<0){close(fd);return 5;}
 struct sigaction sa={0};sa.sa_handler=on_signal;sigemptyset(&sa.sa_mask);sigaction(SIGTERM,&sa,NULL);sigaction(SIGINT,&sa,NULL);signal(SIGPIPE,SIG_IGN);
 if(ioctl(fd,EVIOCGRAB,1)<0){perror("EVIOCGRAB");close(fd);return 6;}
 int rc=0;struct input_event discard[64];
 int drained=0;for(int attempts=0;attempts<128;attempts++){ssize_t n=read(fd,discard,sizeof(discard));if(n>0)continue;if(n<0&&errno==EINTR)continue;if(n<0&&(errno==EAGAIN||errno==EWOULDBLOCK)){drained=1;break;}rc=7;goto done;}
 if(!drained){fprintf(stderr,"touch queue did not become idle\n");rc=7;goto done;}
 if(empty_slots(fd)!=1){fprintf(stderr,"touch became active during grab; aborting\n");rc=7;goto done;}
 char line[160];int len=snprintf(line,sizeof(line),"READY %d %d %d %d\n",x.minimum,x.maximum,y.minimum,y.maximum);if(len<0||(size_t)len>=sizeof(line)||emit(line,(size_t)len)){rc=8;goto done;}
 struct timespec ts;if(clock_gettime(CLOCK_MONOTONIC,&ts)){rc=9;goto done;}time_t end_time=seconds?ts.tv_sec+seconds:0;struct cv_decoder decoder;cv_init(&decoder);
 while(!stopping){
  if(clock_gettime(CLOCK_MONOTONIC,&ts)){rc=9;break;}if(end_time&&ts.tv_sec>=end_time)break;
  struct pollfd p={.fd=fd,.events=POLLIN};int ready=poll(&p,1,100);if(ready<0){if(errno==EINTR)continue;rc=10;break;}if(!ready)continue;
  if(p.revents&(POLLERR|POLLHUP|POLLNVAL)){rc=10;break;}
  struct input_event ev[32];ssize_t n=read(fd,ev,sizeof(ev));if(n<0&&(errno==EAGAIN||errno==EINTR))continue;if(n<=0||n%(ssize_t)sizeof(*ev)){rc=10;break;}
  for(size_t i=0;i<(size_t)n/sizeof(*ev);i++){
   struct cv_touch_event out[CV_MAX_REPORT];int k=cv_decode(&decoder,&ev[i],out);if(k<0){
    if(emit("C\n",2)){rc=8;goto done;}
    if(resync_touch(fd,end_time)){fprintf(stderr,"touch resynchronization failed\n");rc=11;goto done;}
    cv_init(&decoder);fprintf(stderr,"touch gesture canceled and resynchronized\n");break;
   }
   for(int j=0;j<k;j++){
    if(out[j].x<x.minimum||out[j].x>x.maximum||out[j].y<y.minimum||out[j].y>y.maximum){rc=11;goto done;}
    len=snprintf(line,sizeof(line),"%c %d %d %d\n",out[j].kind,out[j].slot,out[j].x,out[j].y);if(len<0||(size_t)len>=sizeof(line)||emit(line,(size_t)len)){rc=8;goto done;}
   }
  }
 }
done:
 if(ioctl(fd,EVIOCGRAB,0)<0){perror("release grab");rc=12;}close(fd);fcntl(STDOUT_FILENO,F_SETFL,flags);return rc;
}
