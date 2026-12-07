#define _GNU_SOURCE
/* cv_correct_ctl TABLE create | load MAPFILE PROFILE_ID | enable 0|1 | status
 * MAPFILE = 16384 little-endian uint16 codes (32768 bytes), each 0..16383, non-decreasing. */
#include "cv_correct.h"
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
static struct cv_correct_table *open_table(const char *path){
  int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW); if(fd<0){perror("open table");return NULL;}
  struct stat st; if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_size!=(off_t)sizeof(struct cv_correct_table)){fprintf(stderr,"bad table file\n");close(fd);return NULL;}
  void *p=mmap(NULL,sizeof(struct cv_correct_table),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0); close(fd);
  if(p==MAP_FAILED){perror("mmap");return NULL;}
  struct cv_correct_table *t=p; if(t->magic!=CVC_MAGIC||t->version!=CVC_VERSION){fprintf(stderr,"bad table header\n");return NULL;}
  return t;
}
int main(int argc,char **argv){
  if(argc<3){fprintf(stderr,"usage: cv_correct_ctl TABLE create|load MAP ID|enable 0|1|status\n");return 2;}
  const char *path=argv[1],*cmd=argv[2];
  if(!strcmp(cmd,"create")&&argc==3){
    int fd=open(path,O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600); if(fd<0){perror("create");return 1;}
    if(ftruncate(fd,sizeof(struct cv_correct_table))){perror("size");close(fd);return 1;}
    void *p=mmap(NULL,sizeof(struct cv_correct_table),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0); close(fd);
    if(p==MAP_FAILED){perror("mmap");return 1;}
    struct cv_correct_table *t=p; memset(t,0,sizeof(*t));
    for(unsigned c=0;c<CVC_CODES;c++)atomic_init(&t->map[c],(uint16_t)c);   /* identity until a profile loads */
    t->version=CVC_VERSION; atomic_thread_fence(memory_order_release); t->magic=CVC_MAGIC;
    msync(p,sizeof(*t),MS_SYNC); return 0;
  }
  struct cv_correct_table *t=open_table(path); if(!t)return 1;
  if(!strcmp(cmd,"status")&&argc==3){
    printf("enabled=%u valid=%u seq=%u profile=%s rewritten=%" PRIu64 " unchanged=%" PRIu64 " bypassed=%" PRIu64 " busy=%" PRIu64 " other_fd=%" PRIu64 "\n",
      atomic_load(&t->enabled),atomic_load(&t->valid),atomic_load(&t->seq),t->profile[0]?t->profile:"-",
      atomic_load(&t->rewritten),atomic_load(&t->unchanged),atomic_load(&t->bypassed),atomic_load(&t->busy),atomic_load(&t->other_fd));
    return 0;
  }
  if(!strcmp(cmd,"enable")&&argc==4&&(!strcmp(argv[3],"0")||!strcmp(argv[3],"1"))){
    unsigned on=argv[3][0]=='1'; if(on&&!atomic_load(&t->valid)){fprintf(stderr,"no valid table loaded\n");return 3;}
    atomic_store_explicit(&t->enabled,on,memory_order_release); return 0;
  }
  if(!strcmp(cmd,"load")&&argc==5){
    if(strlen(argv[4])>=sizeof(t->profile)){fprintf(stderr,"profile id too long\n");return 2;}
    FILE *f=fopen(argv[3],"rb"); if(!f){perror("map");return 1;}
    static uint16_t m[CVC_CODES]; unsigned char raw[2*CVC_CODES];
    size_t got=fread(raw,1,sizeof(raw),f); int extra=fgetc(f); fclose(f);
    if(got!=sizeof(raw)||extra!=EOF){fprintf(stderr,"map must be exactly %u bytes\n",2*CVC_CODES);return 3;}
    for(unsigned c=0;c<CVC_CODES;c++){m[c]=(uint16_t)(raw[2*c]|raw[2*c+1]<<8);
      if(m[c]>=CVC_CODES||(c&&m[c]<m[c-1])){fprintf(stderr,"map entry %u invalid or decreasing\n",c);return 3;}}
    atomic_store_explicit(&t->enabled,0,memory_order_release); atomic_store_explicit(&t->valid,0,memory_order_release);
    uint32_t s=atomic_load(&t->seq); if(s&1u)s++;              /* recover from an interrupted writer */
    atomic_store_explicit(&t->seq,s+1,memory_order_release); atomic_thread_fence(memory_order_seq_cst);
    for(unsigned c=0;c<CVC_CODES;c++)atomic_store_explicit(&t->map[c],m[c],memory_order_relaxed);
    memset(t->profile,0,sizeof(t->profile)); memcpy(t->profile,argv[4],strlen(argv[4]));
    atomic_thread_fence(memory_order_release); atomic_store_explicit(&t->seq,s+2,memory_order_release);
    atomic_store_explicit(&t->valid,1,memory_order_release);   /* loaded, still disabled */
    return 0;
  }
  fprintf(stderr,"bad command\n"); return 2;
}
