#define _GNU_SOURCE
/* CV1 playback correction inside MPC. Interposes write(); for writes to /dev/snd/midiC0D0 that contain
 * MPC's CV1 pitch message (ch16 CC0 MSB, CC1 LSB: bf 00 mm bf 01 ll) it substitutes the 14-bit code from
 * the shared table — only when the table is valid AND enabled AND not mid-update. Gate (CC2/CC3) and every
 * other byte are untouched; the caller's buffer is never modified (a private copy is written instead).
 * Fail-open: any problem (no table, bad header, disabled, odd shape) passes the original bytes through. */
#include "cv_correct.h"
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

static ssize_t (*real_write)(int, const void *, size_t);
static struct cv_correct_table *tab;
static dev_t midi_rdev; static int have_rdev;

__attribute__((constructor)) static void cvc_init(void){
  real_write=(ssize_t(*)(int,const void*,size_t))dlsym(RTLD_NEXT,"write");
  struct stat ms; if(stat("/dev/snd/midiC0D0",&ms)==0&&S_ISCHR(ms.st_mode)){midi_rdev=ms.st_rdev;have_rdev=1;}
  const char *path=getenv("MPC_CV_CORRECT_TABLE"); if(!path||!real_write||!have_rdev)return;
  int fd=open(path,O_RDWR|O_CLOEXEC|O_NOFOLLOW); if(fd<0)return; struct stat st;
  if(fstat(fd,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=(off_t)sizeof(struct cv_correct_table)){close(fd);return;}
  void *p=mmap(NULL,sizeof(struct cv_correct_table),PROT_READ|PROT_WRITE,MAP_SHARED,fd,0); close(fd); if(p==MAP_FAILED)return;
  struct cv_correct_table *t=p; if(t->magic!=CVC_MAGIC||t->version!=CVC_VERSION){munmap(p,sizeof(*t));return;}
  tab=t;
}

static int is_midi_fd(int fd){ struct stat st; return fstat(fd,&st)==0&&S_ISCHR(st.st_mode)&&st.st_rdev==midi_rdev; }
static int pitch_at(const unsigned char *b,size_t i,size_t n){
  return i+5<n&&b[i]==0xbf&&b[i+1]==0x00&&b[i+2]<0x80&&b[i+3]==0xbf&&b[i+4]==0x01&&b[i+5]<0x80;
}

#ifdef CVC_TEST
ssize_t cvc_write(int fd,const void *buf,size_t count);
#define WRITE_NAME cvc_write
void cvc_test_attach(struct cv_correct_table *t,int (*midi)(int),ssize_t(*w)(int,const void*,size_t));
static int (*test_is_midi)(int);
void cvc_test_attach(struct cv_correct_table *t,int (*midi)(int),ssize_t(*w)(int,const void*,size_t)){tab=t;test_is_midi=midi;real_write=w;}
#define IS_MIDI(fd) (test_is_midi?test_is_midi(fd):is_midi_fd(fd))
#else
#define WRITE_NAME write
#define IS_MIDI(fd) is_midi_fd(fd)
#endif

ssize_t WRITE_NAME(int fd,const void *buf,size_t count){
  if(!real_write){real_write=(ssize_t(*)(int,const void*,size_t))dlsym(RTLD_NEXT,"write");if(!real_write){errno=ENOSYS;return -1;}}
  struct cv_correct_table *t=tab; const unsigned char *b=buf;
  if(!t||!b||count<6||count>512)return real_write(fd,buf,count);
  size_t first=count; for(size_t i=0;i+5<count;i++)if(pitch_at(b,i,count)){first=i;break;}
  if(first==count)return real_write(fd,buf,count);                       /* fast path: no CV1 pitch here */
  if(!IS_MIDI(fd)){atomic_fetch_add_explicit(&t->other_fd,1,memory_order_relaxed);return real_write(fd,buf,count);}
  if(!atomic_load_explicit(&t->enabled,memory_order_acquire)||!atomic_load_explicit(&t->valid,memory_order_acquire)){
    atomic_fetch_add_explicit(&t->bypassed,1,memory_order_relaxed);return real_write(fd,buf,count);}
  unsigned char copy[512]; memcpy(copy,b,count); int changed=0;
  for(size_t i=first;i+5<count;i++){
    if(!pitch_at(copy,i,count))continue;
    unsigned code=(unsigned)copy[i+2]*128u+copy[i+5];
    uint32_t s1=atomic_load_explicit(&t->seq,memory_order_acquire);
    unsigned out=atomic_load_explicit(&t->map[code],memory_order_relaxed);
    atomic_thread_fence(memory_order_acquire);
    uint32_t s2=atomic_load_explicit(&t->seq,memory_order_relaxed);
    if((s1&1u)||s1!=s2||out>=CVC_CODES){atomic_fetch_add_explicit(&t->busy,1,memory_order_relaxed);i+=5;continue;}
    if(out!=code){copy[i+2]=(unsigned char)(out>>7);copy[i+5]=(unsigned char)(out&127u);changed=1;
      atomic_fetch_add_explicit(&t->rewritten,1,memory_order_relaxed);}
    else atomic_fetch_add_explicit(&t->unchanged,1,memory_order_relaxed);
    i+=5;
  }
  return real_write(fd,changed?(const void*)copy:buf,count);
}
