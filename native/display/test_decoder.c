#include "touch_decoder.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static int ev(struct cv_decoder *d,int type,int code,int value,struct cv_touch_event *out){struct input_event e={.type=type,.code=code,.value=value};return cv_decode(d,&e,out);}
int main(void){
 struct cv_decoder d;struct cv_touch_event o[CV_MAX_REPORT];cv_init(&d);
 assert(ev(&d,EV_ABS,ABS_MT_SLOT,2,o)==0);assert(ev(&d,EV_ABS,ABS_MT_TRACKING_ID,42,o)==0);
 assert(ev(&d,EV_ABS,ABS_MT_POSITION_X,100,o)==0);assert(ev(&d,EV_ABS,ABS_MT_POSITION_Y,200,o)==0);
 assert(ev(&d,EV_SYN,SYN_REPORT,0,o)==1&&o[0].kind=='D'&&o[0].slot==2&&o[0].x==100&&o[0].y==200);
 assert(ev(&d,EV_SYN,SYN_REPORT,0,o)==0);assert(ev(&d,EV_ABS,ABS_MT_POSITION_X,120,o)==0);assert(ev(&d,EV_SYN,SYN_REPORT,0,o)==1&&o[0].kind=='M'&&o[0].x==120);
 assert(ev(&d,EV_ABS,ABS_MT_TRACKING_ID,-1,o)==0);assert(ev(&d,EV_SYN,SYN_REPORT,0,o)==1&&o[0].kind=='U'&&o[0].x==120);
 cv_init(&d);assert(ev(&d,EV_ABS,ABS_MT_TRACKING_ID,11,o)==0);assert(ev(&d,EV_ABS,ABS_MT_POSITION_X,33,o)==0);assert(ev(&d,EV_ABS,ABS_MT_POSITION_Y,44,o)==0);assert(ev(&d,EV_ABS,ABS_MT_TRACKING_ID,-1,o)==0);assert(ev(&d,EV_SYN,SYN_REPORT,0,o)==2&&o[0].kind=='D'&&o[1].kind=='U');
 cv_init(&d);assert(ev(&d,EV_ABS,ABS_MT_SLOT,10,o)==-1);assert(ev(&d,EV_SYN,SYN_REPORT,0,o)==-1);
 cv_init(&d);assert(ev(&d,EV_ABS,ABS_MT_TRACKING_ID,-2,o)==-1);
 cv_init(&d);assert(ev(&d,EV_SYN,SYN_DROPPED,0,o)==-1);
 cv_init(&d);assert(ev(&d,EV_ABS,ABS_MT_TRACKING_ID,1,o)==0);assert(ev(&d,EV_ABS,ABS_MT_SLOT,1,o)==0);assert(ev(&d,EV_ABS,ABS_MT_TRACKING_ID,2,o)==0);assert(ev(&d,EV_SYN,SYN_REPORT,0,o)==-1);
 puts("PASS: touch frames, drag, fast tap, slot bounds, malformed release, dropped and multitouch rejection");return 0;
}
