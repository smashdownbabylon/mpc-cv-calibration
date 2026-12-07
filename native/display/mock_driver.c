#define _GNU_SOURCE
#include <glob.h>
#include <fcntl.h>
#include <linux/input.h>
#include <sys/ioctl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <stdio.h>
#include <errno.h>
#include <poll.h>
#include <time.h>
#include <unistd.h>
static int grabbed,released,closed,reads,slot_reads,ticks;
static int scenario(const char *name){const char *s=getenv("CV_MOCK");return s&&!strcmp(s,name);}
static void summary(void){printf("MOCK grabbed=%d released=%d closed=%d\n",grabbed,released,closed);}
__attribute__((constructor))static void init(void){atexit(summary);}
int mock_glob(const char *p,int flags,int(*err)(const char *,int),glob_t *g){(void)p;(void)flags;(void)err;static char *paths[]={"/dev/input/event2",NULL};memset(g,0,sizeof(*g));g->gl_pathv=paths;g->gl_pathc=1;return 0;}
void mock_globfree(glob_t *g){(void)g;}
int mock_open(const char *p,int flags,...){(void)p;(void)flags;return 42;}
int mock_close(int fd){if(fd==42)closed++;return 0;}
int mock_ioctl(int fd,unsigned long req,...){
 (void)fd;va_list a;va_start(a,req);
 if(req==EVIOCGRAB){int v=va_arg(a,int);va_end(a);if(v){if(scenario("grab_denied")){errno=EBUSY;return -1;}grabbed++;}else{released++;if(scenario("release_fail")){errno=EIO;return -1;}}return 0;}
 void *p=va_arg(a,void*);va_end(a);unsigned nr=_IOC_NR(req);
 if(nr==0x06){strcpy(p,scenario("wrong_name")?"unexpected":"ILI210x Touchscreen");return 0;}
 if(nr==0x02){struct input_id *id=p;memset(id,0,sizeof(*id));id->bustype=0x18;return 0;}
 if(nr==0x0a){int32_t *v=p;slot_reads++;for(int i=1;i<=10;i++)v[i]=-1;if(scenario("busy_before")||(scenario("busy_after")&&slot_reads>1))v[1]=7;return 0;}
 if(nr>=0x40){unsigned axis=nr-0x40;struct input_absinfo *v=p;memset(v,0,sizeof(*v));v->maximum=axis==ABS_MT_SLOT?9:2047;if(scenario("bad_caps"))v->maximum=0;return 0;}
 errno=EINVAL;return -1;
}
ssize_t mock_read(int fd,void *buf,size_t len){
 (void)fd;reads++;if(reads==1){errno=EAGAIN;return -1;}if(reads>2){errno=EAGAIN;return -1;}
 struct input_event e[]={
 {.type=EV_ABS,.code=ABS_MT_SLOT,.value=0},{.type=EV_ABS,.code=ABS_MT_TRACKING_ID,.value=12},
 {.type=EV_ABS,.code=ABS_MT_POSITION_X,.value=100},{.type=EV_ABS,.code=ABS_MT_POSITION_Y,.value=200},
 {.type=EV_SYN,.code=SYN_REPORT},{.type=EV_ABS,.code=ABS_MT_TRACKING_ID,.value=-1},{.type=EV_SYN,.code=SYN_REPORT}};
 if(scenario("drop")){e[0].type=EV_SYN;e[0].code=SYN_DROPPED;}
 if(scenario("outside"))e[2].value=3000;
 if(len<sizeof(e)){errno=EINVAL;return -1;}memcpy(buf,e,sizeof(e));return scenario("short_read")?(ssize_t)sizeof(e)-1:(ssize_t)sizeof(e);
}
int mock_poll(struct pollfd *p,nfds_t n,int timeout){(void)n;(void)timeout;if(scenario("poll_error")){errno=EIO;return -1;}p->revents=POLLIN;return 1;}
int mock_clock_gettime(clockid_t id,struct timespec *t){(void)id;t->tv_sec=ticks++;t->tv_nsec=0;return 0;}
