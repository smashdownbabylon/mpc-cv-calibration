/* cv_correct_ctl2 TABLE create
 *                       configure N STATUS MSB LSB     (N = 1..8; numbers decimal or 0x hex)
 *                       load N MAPFILE PROFILE_ID      (MAPFILE: 16384 little-endian uint16, non-decreasing)
 *                       enable N 0|1
 *                       status
 * Sole writer of the per-output correction table (v2). Loading disables the output first. */
#define _GNU_SOURCE
#include "cv_correct2.h"
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
static struct cvc2_table *open_table(const char *path){
  int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW); if(fd<0){perror("open");return NULL;}
  struct stat st; if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=(off_t)sizeof(struct cvc2_table)){fprintf(stderr,"bad table file\n");close(fd);return NULL;}
  void *p=mmap(NULL,sizeof(struct cvc2_table),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0); close(fd); if(p==MAP_FAILED){perror("mmap");return NULL;}
  struct cvc2_table *t=p; if(t->magic!=CVC2_MAGIC||t->version!=CVC2_VERSION||t->outputs!=CVC2_OUTPUTS){fprintf(stderr,"bad table header\n");return NULL;}
  return t;
}
static int output_arg(const char *s){ char *e; long n=strtol(s,&e,10); return (*e||n<1||n>(long)CVC2_OUTPUTS)?-1:(int)n-1; }
static int byte_arg(const char *s,int max){ char *e; long n=strtol(s,&e,0); return (*e||n<0||n>max)?-1:(int)n; }
int main(int argc,char **argv){
  if(argc<3){fprintf(stderr,"usage: cv_correct_ctl2 TABLE create|configure N S M L|load N MAP ID|enable N 0|1|status\n");return 2;}
  const char *path=argv[1],*cmd=argv[2];
  if(!strcmp(cmd,"create")&&argc==3){
    int fd=open(path,O_RDWR|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,0600); if(fd<0){perror("create");return 1;}
    if(ftruncate(fd,sizeof(struct cvc2_table))){perror("ftruncate");close(fd);unlink(path);return 1;}
    void *p=mmap(NULL,sizeof(struct cvc2_table),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0); close(fd); if(p==MAP_FAILED){perror("mmap");unlink(path);return 1;}
    struct cvc2_table *t=p; memset(t,0,sizeof(*t));
    for(unsigned k=0;k<CVC2_OUTPUTS;k++)for(unsigned c=0;c<CVC2_CODES;c++)atomic_init(&t->out[k].map[c],(uint16_t)c);
    t->version=CVC2_VERSION; t->outputs=CVC2_OUTPUTS; atomic_thread_fence(memory_order_release); t->magic=CVC2_MAGIC;
    msync(p,sizeof(*t),MS_SYNC); return 0;
  }
  struct cvc2_table *t=open_table(path); if(!t)return 1;
  if(!strcmp(cmd,"status")&&argc==3){
    printf("other_fd=%" PRIu64 "\n",atomic_load(&t->other_fd));
    for(unsigned k=0;k<CVC2_OUTPUTS;k++){ struct cvc2_output *o=&t->out[k];
      printf("CV%u configured=%u msg=%02x/%u/%u enabled=%u valid=%u seq=%u profile=%s rewritten=%" PRIu64 " unchanged=%" PRIu64 " bypassed=%" PRIu64 " busy=%" PRIu64 "\n",
        k+1,atomic_load(&o->configured),o->status,o->cc_msb,o->cc_lsb,atomic_load(&o->enabled),atomic_load(&o->valid),atomic_load(&o->seq),o->profile[0]?o->profile:"-",
        atomic_load(&o->rewritten),atomic_load(&o->unchanged),atomic_load(&o->bypassed),atomic_load(&o->busy)); }
    return 0;
  }
  if(argc<4){fprintf(stderr,"missing output number\n");return 2;}
  int k=output_arg(argv[3]); if(k<0){fprintf(stderr,"output must be 1..%u\n",CVC2_OUTPUTS);return 2;}
  struct cvc2_output *o=&t->out[k];
  if(!strcmp(cmd,"configure")&&argc==7){
    int s=byte_arg(argv[4],255),m=byte_arg(argv[5],127),l=byte_arg(argv[6],127);
    if(s<0x80||m<0||l<0||m==l){fprintf(stderr,"bad message format\n");return 2;}
    atomic_store_explicit(&o->enabled,0,memory_order_release); atomic_store_explicit(&o->configured,0,memory_order_release);
    atomic_thread_fence(memory_order_seq_cst);
    o->status=(uint8_t)s; o->cc_msb=(uint8_t)m; o->cc_lsb=(uint8_t)l;
    atomic_store_explicit(&o->configured,1,memory_order_release); return 0;
  }
  if(!strcmp(cmd,"enable")&&argc==5&&(!strcmp(argv[4],"0")||!strcmp(argv[4],"1"))){
    unsigned on=argv[4][0]=='1';
    if(on&&(!atomic_load(&o->valid)||!atomic_load(&o->configured))){fprintf(stderr,"output has no valid table or format\n");return 3;}
    atomic_store_explicit(&o->enabled,on,memory_order_release); return 0;
  }
  if(!strcmp(cmd,"load")&&argc==6){
    if(strlen(argv[5])>=sizeof(o->profile)){fprintf(stderr,"profile id too long\n");return 2;}
    FILE *f=fopen(argv[4],"rb"); if(!f){perror("map");return 1;}
    static uint16_t m[CVC2_CODES]; unsigned char raw[2*CVC2_CODES];
    size_t got=fread(raw,1,sizeof(raw),f); int extra=fgetc(f); fclose(f);
    if(got!=sizeof(raw)||extra!=EOF){fprintf(stderr,"map must be exactly %u bytes\n",2*CVC2_CODES);return 3;}
    for(unsigned c=0;c<CVC2_CODES;c++){m[c]=(uint16_t)(raw[2*c]|raw[2*c+1]<<8);
      if(m[c]>=CVC2_CODES||(c&&m[c]<m[c-1])){fprintf(stderr,"map entry %u invalid or decreasing\n",c);return 3;}}
    atomic_store_explicit(&o->enabled,0,memory_order_release); atomic_store_explicit(&o->valid,0,memory_order_release);
    uint32_t s=atomic_load(&o->seq); if(s&1u)s++;              /* recover from an interrupted writer */
    atomic_store_explicit(&o->seq,s+1,memory_order_release); atomic_thread_fence(memory_order_seq_cst);
    for(unsigned c=0;c<CVC2_CODES;c++)atomic_store_explicit(&o->map[c],m[c],memory_order_relaxed);
    memset(o->profile,0,sizeof(o->profile)); memcpy(o->profile,argv[5],strlen(argv[5]));
    atomic_thread_fence(memory_order_release); atomic_store_explicit(&o->seq,s+2,memory_order_release);
    atomic_store_explicit(&o->valid,1,memory_order_release);   /* loaded, still disabled */
    return 0;
  }
  fprintf(stderr,"bad command\n"); return 2;
}
