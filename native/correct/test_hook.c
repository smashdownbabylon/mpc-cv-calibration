/* Host test of cv_correct_hook.c's rewrite logic (built with -DCVC_TEST). */
#include "cv_correct.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
ssize_t cvc_write(int fd,const void *buf,size_t count);
void cvc_test_attach(struct cv_correct_table *t,int (*midi)(int),ssize_t(*w)(int,const void*,size_t));
static unsigned char sent[600]; static size_t sent_n; static int fails;
static ssize_t fake_write(int fd,const void *b,size_t n){(void)fd;memcpy(sent,b,n);sent_n=n;return (ssize_t)n;}
static int midi_fd(int fd){return fd==44;}
#define CHECK(c,msg) do{if(!(c)){printf("FAIL %s\n",msg);fails++;}else printf("PASS %s\n",msg);}while(0)
static int same(const unsigned char *a,const unsigned char *b,size_t n){return sent_n==n&&!memcmp(a,b,n);}
int main(void){
  static struct cv_correct_table t; memset(&t,0,sizeof t); t.magic=CVC_MAGIC;t.version=CVC_VERSION;
  for(unsigned c=0;c<CVC_CODES;c++)t.map[c]=(uint16_t)c;
  t.map[6553]=10764; t.map[8464]=12777;               /* MIDI 60 / 67 -> corrected codes */
  unsigned char on60[]={0xbf,0x00,0x33,0xbf,0x01,0x19,0xbf,0x02,0x7f,0xbf,0x03,0x7f};   /* 6553 + gate on */
  unsigned char exp60[]={0xbf,0x00,10764>>7,0xbf,0x01,10764&127,0xbf,0x02,0x7f,0xbf,0x03,0x7f};
  unsigned char orig[sizeof on60]; memcpy(orig,on60,sizeof on60);
  cvc_test_attach(NULL,midi_fd,fake_write);
  cvc_write(44,on60,sizeof on60); CHECK(same(on60,on60,sizeof on60),"no table -> bytes unchanged");
  cvc_test_attach(&t,midi_fd,fake_write);
  cvc_write(44,on60,sizeof on60); CHECK(same(on60,on60,sizeof on60)&&t.bypassed==1,"disabled -> passthrough, counted bypassed");
  t.valid=1; cvc_write(44,on60,sizeof on60); CHECK(same(on60,on60,sizeof on60)&&t.bypassed==2,"valid but not enabled -> passthrough");
  t.enabled=1; t.valid=0; cvc_write(44,on60,sizeof on60); CHECK(same(on60,on60,sizeof on60),"enabled but invalid -> passthrough");
  t.valid=1; ssize_t r=cvc_write(44,on60,sizeof on60);
  CHECK(r==(ssize_t)sizeof on60&&same(exp60,exp60,sizeof exp60)&&t.rewritten==1,"enabled -> pitch rewritten 6553->10764");
  CHECK(!memcmp(on60,orig,sizeof on60),"caller buffer never modified");
  CHECK(sent[6]==0xbf&&sent[7]==0x02&&sent[8]==0x7f&&sent[10]==0x03&&sent[11]==0x7f,"gate CC2/CC3 untouched");
  unsigned char gate_off[]={0xbf,0x02,0x00,0xbf,0x03,0x00}; cvc_write(44,gate_off,6); CHECK(same(gate_off,gate_off,6),"gate-only write untouched");
  unsigned char led[]={0xb0,0x35,0x04}; cvc_write(44,led,3); CHECK(same(led,led,3),"short non-CV write untouched");
  unsigned char two[]={0xbf,0x00,0x33,0xbf,0x01,0x19,0xbf,0x00,8464>>7,0xbf,0x01,8464&127};
  cvc_write(44,two,sizeof two); CHECK(sent[2]==(10764>>7)&&sent[5]==(10764&127)&&sent[8]==(12777>>7)&&sent[11]==(12777&127),"two pitch messages in one write both corrected");
  unsigned char same_code[]={0xbf,0x00,0x10,0xbf,0x01,0x00}; uint64_t u=t.unchanged; cvc_write(44,same_code,6); CHECK(same(same_code,same_code,6)&&t.unchanged==u+1,"identity entry -> unchanged");
  cvc_write(7,on60,sizeof on60); CHECK(same(on60,on60,sizeof on60)&&t.other_fd==1,"non-MIDI fd never rewritten");
  t.seq=5; cvc_write(44,on60,sizeof on60); CHECK(same(on60,on60,sizeof on60)&&t.busy==1,"update in progress (odd seq) -> passthrough");
  t.seq=6; unsigned char bad[]={0xbf,0x00,0x33,0xbf,0x02,0x19}; cvc_write(44,bad,6); CHECK(same(bad,bad,6),"CC0 without CC1 -> untouched");
  unsigned char big[600]; memset(big,0,sizeof big); memcpy(big,on60,12); cvc_write(44,big,sizeof big); CHECK(same(big,big,sizeof big),">512 bytes -> passthrough");
  unsigned char shifted[]={0xb0,0x35,0x04,0xbf,0x00,0x33,0xbf,0x01,0x19}; cvc_write(44,shifted,sizeof shifted); CHECK(sent[5]==(10764>>7)&&sent[8]==(10764&127)&&sent[0]==0xb0,"pitch after another message corrected, prefix kept");
  printf("\nHOOK: %d failed\n",fails); return fails!=0;
}
