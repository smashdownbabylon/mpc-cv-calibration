#define _GNU_SOURCE
#include "atomic_bridge.h"
#include "shadow_state.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <pthread.h>
int drmIoctl(int,unsigned long,void*);uint64_t fake_value(void);int fake_called(void);void *fake_arg(void);uint32_t fake_flags(void);uint64_t fake_user(void);int fake_capture_ok(void);
static void *stress(void *unused){(void)unused;for(int i=0;i<3000;i++){uint32_t o[]={34,40,82,84},c[]={10,2,2,1},p[]={9,10,11,12,13,14,15,16,17,20,17,20,22,23,20};uint64_t v[]={1,2,3,4,5,6,7,8,94,10,11,12,13,14,15};struct xl_atomic a={.flags=1,.count_objs=4,.objs_ptr=(uintptr_t)o,.count_props_ptr=(uintptr_t)c,.props_ptr=(uintptr_t)p,.prop_values_ptr=(uintptr_t)v,.user_data=42};assert(drmIoctl(12,0xc03864bcUL,&a)==7&&v[8]==94&&a.user_data==42);}return NULL;}
int main(int argc,char **argv){
 if(argc==1){char path[]="/tmp/c2state.XXXXXX";int fd=mkstemp(path);assert(fd>=0);assert(ftruncate(fd,sizeof(struct shadow_state))==0);struct shadow_state *s=mmap(NULL,sizeof(*s),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);assert(s!=MAP_FAILED);memset(s,0,sizeof(*s));s->magic=SHADOW_MAGIC;s->host_fd=12;s->plane=34;s->fb_property=17;s->shadow_fb=1234;struct timespec ts;assert(!clock_gettime(CLOCK_MONOTONIC,&ts));s->deadline_ns=(uint64_t)ts.tv_sec*1000000000ull+ts.tv_nsec+30000000000ull;atomic_store(&s->ready,1);atomic_store(&s->active,1);munmap(s,sizeof(*s));close(fd);assert(!setenv("MPC_C2_STATE",path,1));execl(argv[0],argv[0],path,(char*)0);perror("exec");return 1;}
 int fd=open(argv[1],O_RDWR);assert(fd>=0);struct shadow_state *s=mmap(NULL,sizeof(*s),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);assert(s!=MAP_FAILED);uint32_t objects[]={34,40,82,84},counts[]={10,2,2,1},props[]={9,10,11,12,13,14,15,16,17,20,17,20,22,23,20};uint64_t values[]={1,2,3,4,5,6,7,8,94,10,11,12,13,14,15};
 struct xl_atomic a={.flags=1,.count_objs=4,.objs_ptr=(uintptr_t)objects,.count_props_ptr=(uintptr_t)counts,.props_ptr=(uintptr_t)props,.prop_values_ptr=(uintptr_t)values,.user_data=0x12345678};
 assert(drmIoctl(12,0xc03864bcUL,&a)==7&&errno==EAGAIN);assert(fake_value()==1234&&fake_arg()!=&a&&values[8]==94&&fake_capture_ok()&&fake_flags()==1&&fake_user()==0x12345678);assert(atomic_load(&s->copied)==1);
 atomic_store(&s->shadow_fb,4321);assert(drmIoctl(12,0xc03864bcUL,&a)==7&&fake_value()==4321&&values[8]==94);atomic_store(&s->shadow_fb,1234);puts("PASS: retained framebuffer selection switches atomically");
 atomic_store(&s->active,0);assert(drmIoctl(12,0xc03864bcUL,&a)==7&&fake_value()==94&&fake_arg()==&a);
 atomic_store(&s->active,1);a.flags=0x100;assert(drmIoctl(12,0xc03864bcUL,&a)==7&&fake_value()==94&&fake_arg()==&a);a.flags=1;
 counts[0]=9;assert(drmIoctl(12,0xc03864bcUL,&a)==7&&fake_arg()==&a);counts[0]=10;
 s->deadline_ns=1;assert(drmIoctl(12,0xc03864bcUL,&a)==7&&fake_value()==94&&atomic_load(&s->active)==0);assert(fake_called()==6);
 struct timespec ts;assert(!clock_gettime(CLOCK_MONOTONIC,&ts));atomic_store(&s->deadline_ns,(uint64_t)ts.tv_sec*1000000000ull+ts.tv_nsec+30000000000ull);pthread_t threads[6];for(int i=0;i<6;i++)assert(!pthread_create(&threads[i],NULL,stress,NULL));for(int i=0;i<3000;i++)atomic_store(&s->active,i&1);atomic_store(&s->active,0);for(int i=0;i<6;i++)assert(!pthread_join(threads[i],NULL));assert(!atomic_load(&s->in_flight));puts("PASS: concurrent submissions and activation toggles; originals unchanged; in-flight count drained");
 munmap(s,sizeof(*s));close(fd);unlink(argv[1]);puts("PASS: live interposer mock activate, deactivate, expiry, original request and errno");return 0;
}
