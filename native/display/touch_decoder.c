#include "touch_decoder.h"
#include <string.h>
void cv_init(struct cv_decoder *d){memset(d,0,sizeof(*d));}
int cv_decode(struct cv_decoder *d,const struct input_event *e,struct cv_touch_event out[CV_MAX_REPORT]){
 if(!d||!e||!out||d->failed)return -1;
 if(e->type==EV_SYN&&e->code==SYN_DROPPED)goto bad;
 if(e->type==EV_ABS){
  if(e->code==ABS_MT_SLOT){if(e->value<0||e->value>=CV_SLOTS)goto bad;d->slot=e->value;return 0;}
  struct cv_slot *s=&d->slots[d->slot];
  if(e->code==ABS_MT_TRACKING_ID){
   if(e->value>=0){if(s->active||s->ended)goto bad;memset(s,0,sizeof(*s));s->active=1;}
   else{if(e->value!=-1||!s->active)goto bad;s->active=0;s->ended=1;}
  }else if(e->code==ABS_MT_POSITION_X){if(!s->active)goto bad;s->x=e->value;s->has_x=1;}
  else if(e->code==ABS_MT_POSITION_Y){if(!s->active)goto bad;s->y=e->value;s->has_y=1;}
  return 0;
 }
 if(e->type!=EV_SYN||e->code!=SYN_REPORT)return 0;
 int n=0,contacts=0;for(int i=0;i<CV_SLOTS;i++)if(d->slots[i].active||d->slots[i].ended)contacts++;
 if(contacts>1)goto bad; /* This test deliberately refuses multitouch. */
 for(int i=0;i<CV_SLOTS;i++){
  struct cv_slot *s=&d->slots[i];
  if((s->active||s->ended)&&s->has_x&&s->has_y){
   if(!s->announced){out[n++]=(struct cv_touch_event){'D',i,s->x,s->y};s->announced=1;s->last_x=s->x;s->last_y=s->y;}
   else if(s->active&&(s->x!=s->last_x||s->y!=s->last_y)){out[n++]=(struct cv_touch_event){'M',i,s->x,s->y};s->last_x=s->x;s->last_y=s->y;}
  }
  if(s->ended){if(!s->announced)goto bad;out[n++]=(struct cv_touch_event){'U',i,s->x,s->y};memset(s,0,sizeof(*s));}
 }
 return n;
bad:d->failed=1;return -1;
}
