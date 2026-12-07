#define _GNU_SOURCE
#include "pidfd_compat.h"
#include <sound/asound.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
int main(int argc,char **argv){
 if(argc!=3)return 2;int p=syscall(SYS_pidfd_open,atoi(argv[1]),0);if(p<0)return 3;
 int fd=syscall(SYS_pidfd_getfd,p,atoi(argv[2]),0);close(p);if(fd<0)return 3;
 struct snd_rawmidi_info i={0};if(ioctl(fd,SNDRV_RAWMIDI_IOCTL_INFO,&i)<0){close(fd);return 4;}
 printf("card=%d device=%u subdevice=%u stream=%d\n",i.card,i.device,i.subdevice,i.stream);close(fd);return 0;
}
