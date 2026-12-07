#define _POSIX_C_SOURCE 200809L
/* Bounded note source for an explicitly configured MPC CV1 track. */
#include <alloca.h>
#include <alsa/asoundlib.h>
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static volatile sig_atomic_t stopping;
static void stop(int sig){(void)sig;stopping=1;}
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static int event(snd_seq_t *s,int source,int client,int port,int note,int on){
 snd_seq_event_t e;snd_seq_ev_clear(&e);snd_seq_ev_set_source(&e,source);snd_seq_ev_set_dest(&e,client,port);snd_seq_ev_set_direct(&e);
 if(on)snd_seq_ev_set_noteon(&e,0,note,100);else snd_seq_ev_set_noteoff(&e,0,note,0);
 return snd_seq_event_output_direct(s,&e)<0?-1:0;
}
static int bend(snd_seq_t *s,int source,int client,int port,int value){
 snd_seq_event_t e;snd_seq_ev_clear(&e);snd_seq_ev_set_source(&e,source);snd_seq_ev_set_dest(&e,client,port);snd_seq_ev_set_direct(&e);snd_seq_ev_set_pitchbend(&e,0,value);
 return snd_seq_event_output_direct(s,&e)<0?-1:0;
}
int main(int argc,char **argv){
 if(argc!=2||(strcmp(argv[1],"--dry-run")&&strcmp(argv[1],"--cv1-track-ready"))){fprintf(stderr,"usage: cv_notes --dry-run | --cv1-track-ready\n");return 2;}
 int dry=!strcmp(argv[1],"--dry-run");snd_seq_t *seq=NULL;int rc=snd_seq_open(&seq,"default",SND_SEQ_OPEN_OUTPUT,SND_SEQ_NONBLOCK);if(rc<0){fprintf(stderr,"ALSA sequencer: %s\n",snd_strerror(rc));return 1;}
 snd_seq_client_info_t *ci;snd_seq_client_info_alloca(&ci);snd_seq_port_info_t *pi;snd_seq_port_info_alloca(&pi);int client=-1,port=-1,matches=0;
 snd_seq_client_info_set_client(ci,-1);
 while(snd_seq_query_next_client(seq,ci)>=0){
  int c=snd_seq_client_info_get_client(ci);if(strcmp(snd_seq_client_info_get_name(ci),"MPC 3"))continue;
  snd_seq_port_info_set_client(pi,c);snd_seq_port_info_set_port(pi,-1);
  while(snd_seq_query_next_port(seq,pi)>=0)if(!strcmp(snd_seq_port_info_get_name(pi),"f_midi-0")&&(snd_seq_port_info_get_capability(pi)&SND_SEQ_PORT_CAP_WRITE)){client=c;port=snd_seq_port_info_get_port(pi);matches++;}
 }
 if(matches!=1){fprintf(stderr,"expected exactly one writable MPC 3 f_midi-0 input\n");snd_seq_close(seq);return 1;}
 if(dry){printf("READY_DRY target=%d:%d no_notes=yes\n",client,port);snd_seq_close(seq);return 0;}
 struct sigaction sa={0};sa.sa_handler=stop;sigaction(SIGINT,&sa,NULL);sigaction(SIGTERM,&sa,NULL);sigaction(SIGHUP,&sa,NULL);
 int source=snd_seq_create_simple_port(seq,"CV calibration temporary",SND_SEQ_PORT_CAP_READ,SND_SEQ_PORT_TYPE_APPLICATION);
 if(source<0){fprintf(stderr,"cannot create source port\n");snd_seq_close(seq);return 1;}
 printf("READY target=%d:%d\n",client,port);fflush(stdout);
 int held=-1,failed=0,bent=0;double last=now();char line[128];size_t used=0;
 while(!stopping){
  if(held>=0&&now()-last>10){if(event(seq,source,client,port,held,0)<0)failed=1;held=-1;if(bent&&bend(seq,source,client,port,0)<0)failed=1;bent=0;puts("TIMEOUT_RELEASED");fflush(stdout);}
  struct pollfd p={.fd=STDIN_FILENO,.events=POLLIN};int r=poll(&p,1,100);if(r<0){if(errno==EINTR)continue;failed=1;break;}if(!r)continue;
  if(p.revents&(POLLERR|POLLNVAL)){failed=1;break;}
  char buf[128];ssize_t n=read(STDIN_FILENO,buf,sizeof(buf));if(n<=0)break;
  for(ssize_t i=0;i<n;i++){
   if(buf[i]!='\n'){if(used>=sizeof(line)-1){failed=1;goto done;}line[used++]=buf[i];continue;}
   line[used]=0;used=0;
   if(!strcmp(line,"QUIT"))goto done;
   if(!strcmp(line,"KEEP")){last=now();puts("OK");fflush(stdout);continue;}
   if(!strcmp(line,"OFF")){if(held>=0&&event(seq,source,client,port,held,0)<0){failed=1;goto done;}held=-1;if(bent&&bend(seq,source,client,port,0)<0){failed=1;goto done;}bent=0;puts("OK");fflush(stdout);continue;}
   if(!strncmp(line,"BEND ",5)){
    char *end;errno=0;long value=strtol(line+5,&end,10);if(errno||end==line+5||*end||value< -8192||value>8191||held<0){failed=1;goto done;}
    bent=1;if(bend(seq,source,client,port,(int)value)<0){failed=1;goto done;}last=now();puts("OK");fflush(stdout);continue;
   }
   if(!strncmp(line,"HOLD ",5)){
    char *end;errno=0;long note=strtol(line+5,&end,10);if(errno||*end||note<48||note>72){failed=1;goto done;}
    if(held>=0&&event(seq,source,client,port,held,0)<0){failed=1;goto done;}held=-1;
    held=(int)note;if(event(seq,source,client,port,held,1)<0){failed=1;goto done;}last=now();puts("OK");fflush(stdout);continue;
   }
   failed=1;goto done;
  }
 }
done:
 if(held>=0&&event(seq,source,client,port,held,0)<0)failed=1;
 if(bent&&bend(seq,source,client,port,0)<0)failed=1;
 snd_seq_close(seq);return failed?1:0;
}
