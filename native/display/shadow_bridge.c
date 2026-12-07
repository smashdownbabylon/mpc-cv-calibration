#define _GNU_SOURCE
/* C2 prototype, NOT approved for deployment. Fail-open for malformed or
 * unsupported requests. The independent supervisor must retain the framebuffer. */
#include "atomic_bridge.h"
#include "shadow_state.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>
#define ATOMIC_REQUEST 0xc03864bcUL
#define MAX_OBJECTS 64u
#define MAX_PROPS 1024u
static int (*next_ioctl)(int,unsigned long,void *);
static struct shadow_state *state;
static pthread_once_t once=PTHREAD_ONCE_INIT;
static void resolve(void){*(void **)(&next_ioctl)=dlsym(RTLD_NEXT,"drmIoctl");}
static void child(void){state=NULL;}
static int copyin(void *out,uint64_t addr,size_t n){
 if(!n)return 1;
 if(!addr||addr>UINTPTR_MAX||n>UINTPTR_MAX-(uintptr_t)addr)return 0;
 struct iovec local={out,n},remote={(void *)(uintptr_t)addr,n};
 return process_vm_readv(getpid(),&local,1,&remote,1,0)==(ssize_t)n;
}
__attribute__((constructor)) static void initialize(void){
 int saved=errno;pthread_once(&once,resolve);pthread_atfork(NULL,NULL,child);
 const char *path=getenv("MPC_C2_STATE");
#ifndef C2_TEST
 char exe[4096];ssize_t exelen=readlink("/proc/self/exe",exe,sizeof(exe)-1);
 if(exelen<0)path=NULL;else {exe[exelen]=0;if(strcmp(exe,"/usr/bin/MPC"))path=NULL;}
#endif
 if(path&&path[0]=='/'){
  int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW);if(fd>=0){struct stat st;
   if(!fstat(fd,&st)&&S_ISREG(st.st_mode)&&st.st_uid==geteuid()&&(st.st_mode&077)==0&&st.st_size==sizeof(*state)){
    void *p=mmap(NULL,sizeof(*state),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);if(p!=MAP_FAILED){struct shadow_state *s=p;if(s->magic==SHADOW_MAGIC)state=s;else munmap(p,sizeof(*s));}
   }close(fd);
  }
 }errno=saved;
}
int drmIoctl(int fd,unsigned long req,void *arg){
 int saved=errno;pthread_once(&once,resolve);if(!next_ioctl){errno=ENOSYS;return -1;}
 struct shadow_state *s=state;struct xl_request_copy out={0};int use=0;
 int tracked=s&&req==ATOMIC_REQUEST&&atomic_load_explicit(&s->ready,memory_order_acquire)&&fd==(int)s->host_fd;
 if(tracked)atomic_fetch_add_explicit(&s->in_flight,1,memory_order_acq_rel);
 if(s&&req==ATOMIC_REQUEST&&atomic_load_explicit(&s->ready,memory_order_acquire)&&atomic_load_explicit(&s->active,memory_order_acquire)&&fd==(int)s->host_fd){
  struct timespec ts;uint64_t now=0;if(!clock_gettime(CLOCK_MONOTONIC,&ts))now=(uint64_t)ts.tv_sec*1000000000u+ts.tv_nsec;
  if(now&&now<atomic_load_explicit(&s->deadline_ns,memory_order_acquire)){
   struct xl_atomic in;uint32_t objs[MAX_OBJECTS],counts[MAX_OBJECTS],props[MAX_PROPS];uint64_t vals[MAX_PROPS];
   if(copyin(&in,(uintptr_t)arg,sizeof(in))&&in.flags==1&&in.reserved==0&&in.user_data&&in.count_objs==4&&copyin(objs,in.objs_ptr,in.count_objs*sizeof(*objs))&&copyin(counts,in.count_props_ptr,in.count_objs*sizeof(*counts))){
    size_t n=0;int valid=1;for(uint32_t i=0;i<in.count_objs;i++){if(counts[i]>MAX_PROPS-n){valid=0;break;}n+=counts[i];}
    if(valid&&n==15&&copyin(props,in.props_ptr,n*sizeof(*props))&&copyin(vals,in.prop_values_ptr,n*sizeof(*vals))){
     unsigned plane_matches=0;for(uint32_t i=0;i<in.count_objs;i++){for(uint32_t j=0;j<i;j++)if(objs[i]==objs[j])goto pass_through;if(objs[i]==s->plane&&counts[i]==10)plane_matches++;}
     if(plane_matches!=1)goto pass_through;
     in.objs_ptr=(uintptr_t)objs;in.count_props_ptr=(uintptr_t)counts;in.props_ptr=(uintptr_t)props;in.prop_values_ptr=(uintptr_t)vals;
     struct xl_policy p={.plane_id=s->plane,.fb_property_id=s->fb_property,.shadow_fb_id=atomic_load_explicit(&s->shadow_fb,memory_order_acquire),.fence_property_id=s->fence_property,.damage_property_id=s->damage_property,.property_discovery_complete=1,.buffer_ready=1};
     use=xl_prepare(&in,&p,&out)==XL_SUBSTITUTE;
    }
   }
  }else atomic_store_explicit(&s->active,0,memory_order_release);
 }
pass_through:
 errno=saved;int result=next_ioctl(fd,req,use?&out.req:arg);int result_errno=errno;
 if(s&&req==ATOMIC_REQUEST){if(use){atomic_fetch_add(&s->copied,1);if(result<0)atomic_fetch_add(&s->failed,1);}else atomic_fetch_add(&s->passed,1);}
 if(tracked)atomic_fetch_sub_explicit(&s->in_flight,1,memory_order_release);
 xl_release(&out);errno=result_errno;return result;
}
