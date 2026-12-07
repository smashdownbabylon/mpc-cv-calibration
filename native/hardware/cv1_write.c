#define _GNU_SOURCE
/* CV1 writer for the observed 14-bit pitch command. */
#include "pidfd_compat.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
int main(int argc,char **argv){
 if(argc!=4){fprintf(stderr,"usage: cv1_write PID FD CODE\n");return 2;}
 char *end;long pid=strtol(argv[1],&end,10);if(*end||pid<=1)return 2;long hostfd=strtol(argv[2],&end,10);if(*end||hostfd<0||hostfd>4096)return 2;long code=strtol(argv[3],&end,10);if(*end||code<0||code>16383)return 2;
 int pfd=(int)syscall(SYS_pidfd_open,pid,0);if(pfd<0){perror("pidfd_open");return 3;}
 int fd=(int)syscall(SYS_pidfd_getfd,pfd,(int)hostfd,0);close(pfd);if(fd<0){perror("pidfd_getfd");return 3;}
 struct stat got,want;if(fstat(fd,&got)||stat("/dev/snd/midiC0D0",&want)||!S_ISCHR(got.st_mode)||got.st_rdev!=want.st_rdev){close(fd);fprintf(stderr,"unexpected MIDI descriptor\n");return 3;}
 int flags=fcntl(fd,F_GETFL);if(flags<0||(flags&O_ACCMODE)==O_RDONLY){close(fd);return 3;}
 unsigned char b[6]={0xbf,0x00,(unsigned char)(code/128),0xbf,0x01,(unsigned char)(code%128)};
 ssize_t n=write(fd,b,sizeof(b));int saved=errno;close(fd);if(n!=(ssize_t)sizeof(b)){errno=saved;perror("CV1 write");return 4;}
 return 0;
}
