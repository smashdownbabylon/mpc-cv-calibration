#ifndef CV_TOUCH_DECODER_H
#define CV_TOUCH_DECODER_H
#include <linux/input.h>
#define CV_SLOTS 10
#define CV_MAX_REPORT 20
struct cv_touch_event {char kind;int slot,x,y;};
struct cv_slot {int active,announced,ended,has_x,has_y,x,y,last_x,last_y;};
struct cv_decoder {int slot,failed;struct cv_slot slots[CV_SLOTS];};
void cv_init(struct cv_decoder *d);
/* Returns number of complete events, or -1 on an ambiguous/invalid stream. */
int cv_decode(struct cv_decoder *d,const struct input_event *e,struct cv_touch_event out[CV_MAX_REPORT]);
#endif
