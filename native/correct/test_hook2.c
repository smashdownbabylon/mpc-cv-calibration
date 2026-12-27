/* Host test of cv_correct_hook2.c's per-output rewrite logic (built with -DCVC_TEST). */
#include "cv_correct2.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
ssize_t cvc2_write(int fd,const void *buf,size_t count);
void cvc2_test_attach(struct cvc2_table *t,int (*midi)(int),ssize_t(*w)(int,const void*,size_t));
static unsigned char sent[600]; static size_t sent_n; static int fails;
static ssize_t fake_write(int fd,const void *b,size_t n){(void)fd;memcpy(sent,b,n);sent_n=n;return (ssize_t)n;}
static int midi_fd(int fd){return fd==44;}
#define CHECK(c,msg) do{if(!(c)){printf("FAIL %s\n",msg);fails++;}else printf("PASS %s\n",msg);}while(0)
static int same(const unsigned char *a,size_t n){return sent_n==n&&!memcmp(sent,a,n);}
static void setup(struct cvc2_output *o,unsigned s,unsigned m,unsigned l){o->status=(uint8_t)s;o->cc_msb=(uint8_t)m;o->cc_lsb=(uint8_t)l;o->configured=1;
  for(unsigned c=0;c<CVC2_CODES;c++)o->map[c]=(uint16_t)c;}
int main(void){
  static struct cvc2_table t; memset(&t,0,sizeof t); t.magic=CVC2_MAGIC;t.version=CVC2_VERSION;t.outputs=CVC2_OUTPUTS;
  setup(&t.out[0],0xbf,0,1); setup(&t.out[2],0xbf,4,5);           /* CV1 = CC0/1, CV3 = CC4/5 (test format) */
  t.out[0].map[6553]=10764; t.out[2].map[6553]=7000;
  unsigned char cv1[]={0xbf,0x00,0x33,0xbf,0x01,0x19}, cv3[]={0xbf,0x04,0x33,0xbf,0x05,0x19};
  unsigned char exp1[]={0xbf,0x00,10764>>7,0xbf,0x01,10764&127}, exp3[]={0xbf,0x04,7000>>7,0xbf,0x05,7000&127};
  unsigned char orig[6]; memcpy(orig,cv1,6);
  cvc2_test_attach(NULL,midi_fd,fake_write);
  cvc2_write(44,cv1,6); CHECK(same(cv1,6),"no table -> bytes unchanged");
  cvc2_test_attach(&t,midi_fd,fake_write);
  cvc2_write(44,cv1,6); CHECK(same(cv1,6)&&t.out[0].bypassed==1,"CV1 off -> passthrough, counted bypassed");
  t.out[0].valid=1; t.out[0].enabled=1; cvc2_write(44,cv1,6); CHECK(same(exp1,6)&&t.out[0].rewritten==1,"CV1 on -> rewritten 6553->10764");
  CHECK(!memcmp(cv1,orig,6),"caller buffer never modified");
  cvc2_write(44,cv3,6); CHECK(same(cv3,6)&&t.out[2].bypassed==1,"CV3 configured but off -> passthrough");
  t.out[2].valid=1; t.out[2].enabled=1; cvc2_write(44,cv3,6); CHECK(same(exp3,6)&&t.out[2].rewritten==1,"CV3 on -> its own map (6553->7000)");
  unsigned char both[12]; memcpy(both,cv1,6); memcpy(both+6,cv3,6); unsigned char expb[12]; memcpy(expb,exp1,6); memcpy(expb+6,exp3,6);
  cvc2_write(44,both,12); CHECK(same(expb,12),"CV1 and CV3 in one write each use their own map");
  t.out[0].enabled=0; memcpy(expb,cv1,6); cvc2_write(44,both,12); CHECK(same(expb,12),"CV1 switched off, CV3 still corrected in the same write");
  t.out[0].enabled=1;
  unsigned char cv2[]={0xbf,0x02,0x33,0xbf,0x03,0x19}; cvc2_write(44,cv2,6); CHECK(same(cv2,6),"unconfigured output (CC2/3) untouched");
  t.out[2].configured=0; cvc2_write(44,cv3,6); CHECK(same(cv3,6),"output unconfigured again -> untouched"); t.out[2].configured=1;
  unsigned char led[]={0xb0,0x35,0x04}; cvc2_write(44,led,3); CHECK(same(led,3),"short non-CV write untouched");
  cvc2_write(7,cv1,6); CHECK(same(cv1,6)&&t.other_fd==1,"non-MIDI fd never rewritten");
  t.out[0].seq=5; cvc2_write(44,cv1,6); CHECK(same(cv1,6)&&t.out[0].busy==1,"CV1 update in progress -> passthrough");
  cvc2_write(44,cv3,6); CHECK(same(exp3,6),"CV3 unaffected by CV1's update"); t.out[0].seq=6;
  unsigned char mixed[]={0xbf,0x00,0x33,0xbe,0x01,0x19}; cvc2_write(44,mixed,6); CHECK(same(mixed,6),"different status bytes -> untouched");
  unsigned char big[600]; memset(big,0,sizeof big); memcpy(big,cv1,6); cvc2_write(44,big,sizeof big); CHECK(same(big,sizeof big),">512 bytes -> passthrough");
  unsigned char shifted[]={0xb0,0x35,0x04,0xbf,0x00,0x33,0xbf,0x01,0x19}; cvc2_write(44,shifted,sizeof shifted);
  CHECK(sent[0]==0xb0&&sent[5]==(10764>>7)&&sent[8]==(10764&127),"pitch after another message corrected, prefix kept");
  printf("\nHOOK2: %d failed\n",fails); return fails!=0;
}
