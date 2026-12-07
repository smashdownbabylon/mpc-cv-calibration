#define _GNU_SOURCE
/* Experimental allocator and in-place patch writer. No atomic commits, event reads or host FB removal.
 * The supervisor MUST keep this process and the host DRM file alive and perform
 * a separately reviewed release after scanout has left the shadow buffer.
 * Patches may race scanout and can produce visible tearing. */
#include "shadow_state.h"
#include <sys/socket.h>
#include <sys/prctl.h>
#include <poll.h>
#include <signal.h>
#include <stdatomic.h>
#include "pidfd_compat.h"
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <drm.h>
#include <drm_mode.h>
#include <drm_fourcc.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <limits.h>
#ifdef C2_MOCK
#include "dynamic_mock_redirect.h"
#endif
static int property(int fd,uint32_t object,uint32_t kind,const char *name,uint32_t *prop,uint64_t *value){drmModeObjectPropertiesPtr all=drmModeObjectGetProperties(fd,object,kind);if(!all)return 0;int count=0;for(uint32_t i=0;i<all->count_props;i++){drmModePropertyPtr p=drmModeGetProperty(fd,all->props[i]);if(!p){drmModeFreeObjectProperties(all);return 0;}if(!strcmp(p->name,name)){*prop=p->prop_id;*value=all->prop_values[i];count++;}drmModeFreeProperty(p);}drmModeFreeObjectProperties(all);return count==1;}
static void close_gem(int fd,uint32_t h){struct drm_gem_close c={.handle=h};if(h&&ioctl(fd,DRM_IOCTL_GEM_CLOSE,&c))perror("GEM_CLOSE");}
int main(int argc,char **argv){
 if(argc!=6||strcmp(argv[1],"--dynamic-shadow-experiment")){fprintf(stderr,"requires --dynamic-shadow-experiment PID DRM_FD SOCKET_FD STATE_FILE; separate approval required\n");return 2;}
 char *end;long sockno=strtol(argv[4],&end,10);if(*end||sockno<0||sockno>INT_MAX)return 2;int sock=(int)sockno;
 pid_t parent=getppid();if(prctl(PR_SET_PDEATHSIG,SIGTERM)||getppid()!=parent)return 2;
 char *a,*b;long pid=strtol(argv[2],&a,10),hostfd=strtol(argv[3],&b,10);if(*a||*b||pid<=1||pid>INT_MAX||hostfd<0||hostfd>INT_MAX)return 2;
 char path[128],exe[PATH_MAX];snprintf(path,sizeof(path),"/proc/%ld/exe",pid);ssize_t n=readlink(path,exe,sizeof(exe)-1);if(n<0)return 3;exe[n]=0;if(strcmp(exe,"/usr/bin/MPC"))return 3;
 int pfd=(int)syscall(SYS_pidfd_open,pid,0);if(pfd<0){perror("pidfd_open");return 4;}int fd=(int)syscall(SYS_pidfd_getfd,pfd,hostfd,0);close(pfd);if(fd<0){perror("pidfd_getfd");return 4;}
 struct stat actual,expected;if(fstat(fd,&actual)||stat("/dev/dri/card0",&expected)||!S_ISCHR(actual.st_mode)||actual.st_rdev!=expected.st_rdev){close(fd);return 5;}
 drmModeResPtr r=drmModeGetResources(fd);if(!r){close(fd);return 6;}uint32_t crtc=0;int nc=0;
 for(int i=0;i<r->count_connectors;i++){drmModeConnectorPtr c=drmModeGetConnectorCurrent(fd,r->connectors[i]);if(!c)continue;if(c->connection==DRM_MODE_CONNECTED&&c->connector_type==DRM_MODE_CONNECTOR_DSI){uint32_t pr=0;uint64_t value=0;if(property(fd,c->connector_id,DRM_MODE_OBJECT_CONNECTOR,"CRTC_ID",&pr,&value)&&value&&value<=UINT32_MAX){crtc=(uint32_t)value;nc++;}}drmModeFreeConnector(c);}drmModeFreeResources(r);if(nc!=1){close(fd);return 7;}
 drmModePlaneResPtr ps=drmModeGetPlaneResources(fd);if(!ps){close(fd);return 8;}uint32_t plane=0,host_fb=0;int active=0;
 for(uint32_t i=0;i<ps->count_planes;i++){drmModePlanePtr p=drmModeGetPlane(fd,ps->planes[i]);if(p){if(p->crtc_id==crtc&&p->fb_id){int supports=0;for(uint32_t k=0;k<p->count_formats;k++)if(p->formats[k]==DRM_FORMAT_XRGB8888)supports=1;if(!supports){fprintf(stderr,"ACTIVE_PLANE_XR24_UNAVAILABLE plane=%u\n",p->plane_id);drmModeFreePlane(p);drmModeFreePlaneResources(ps);close(fd);return 9;}plane=p->plane_id;host_fb=p->fb_id;active++;}drmModeFreePlane(p);}}drmModeFreePlaneResources(ps);
 uint32_t fbprop=0,fence=0,damage=0;uint64_t value=0;if(active!=1||!property(fd,plane,DRM_MODE_OBJECT_PLANE,"FB_ID",&fbprop,&value)||value!=host_fb){fprintf(stderr,"PLANE_NOT_READY active=%d plane=%u host_fb=%u fb_property=%u value=%llu\n",active,plane,host_fb,fbprop,(unsigned long long)value);close(fd);return 9;}
 drmModeObjectPropertiesPtr all=drmModeObjectGetProperties(fd,plane,DRM_MODE_OBJECT_PLANE);if(!all){fprintf(stderr,"PLANE_PROPERTIES_UNAVAILABLE\n");close(fd);return 9;}
 int bad=0;for(uint32_t i=0;i<all->count_props;i++){drmModePropertyPtr p=drmModeGetProperty(fd,all->props[i]);if(!p){bad=1;break;}if(!strcmp(p->name,"IN_FENCE_FD")){if(fence)bad=1;fence=p->prop_id;}if(!strcmp(p->name,"FB_DAMAGE_CLIPS")){if(damage)bad=1;damage=p->prop_id;}drmModeFreeProperty(p);}drmModeFreeObjectProperties(all);if(bad){fprintf(stderr,"PLANE_PROPERTIES_AMBIGUOUS\n");close(fd);return 9;}
 struct drm_mode_fb_cmd2 info={.fb_id=host_fb};if(ioctl(fd,DRM_IOCTL_MODE_GETFB2,&info)){perror("GETFB2");close(fd);return 10;}
 for(unsigned i=0;i<4;i++){int dup=0;for(unsigned j=0;j<i;j++)if(info.handles[j]==info.handles[i])dup=1;if(info.handles[i]&&!dup)close_gem(fd,info.handles[i]);}
 if(!info.width||!info.height||info.width>4096||info.height>4096||info.pixel_format!=DRM_FORMAT_XRGB8888||info.offsets[0]||info.pitches[0]<(uint64_t)info.width*4||info.modifier[0]||info.handles[1]||info.handles[2]||info.handles[3]){fprintf(stderr,"unsupported host framebuffer metadata\n");close(fd);return 11;}
 int statefd=open(argv[5],O_RDWR|O_CLOEXEC|O_NOFOLLOW);struct stat state_stat;
 if(statefd<0||fstat(statefd,&state_stat)||!S_ISREG(state_stat.st_mode)||state_stat.st_uid!=geteuid()||(state_stat.st_mode&077)||state_stat.st_size!=(off_t)sizeof(struct shadow_state)){if(statefd>=0)close(statefd);close(fd);return 12;}
 struct shadow_state *shared=mmap(NULL,sizeof(*shared),PROT_READ|PROT_WRITE,MAP_SHARED,statefd,0);close(statefd);if(shared==MAP_FAILED||shared->magic!=SHADOW_MAGIC){close(fd);return 12;}
 struct owned {uint32_t handle,fb,pitch;void *map;size_t len;} owned[24];memset(owned,0,sizeof(owned));unsigned count=0;int rc=0;
 while(count<24){
  struct pollfd poller={.fd=sock,.events=POLLIN};int ready=poll(&poller,1,1000);
  if(ready<0){if(errno==EINTR)continue;rc=13;break;}if(getppid()!=parent)break;if(!ready)continue;if(poller.revents&(POLLERR|POLLHUP|POLLNVAL))break;
  unsigned char header[28];union {struct cmsghdr align;unsigned char bytes[CMSG_SPACE(sizeof(int)*4)];} control;struct iovec iov={header,sizeof(header)};struct msghdr msg={0};msg.msg_iov=&iov;msg.msg_iovlen=1;msg.msg_control=control.bytes;msg.msg_controllen=sizeof(control.bytes);
  ssize_t received=recvmsg(sock,&msg,MSG_CMSG_CLOEXEC);int fds[4],nfds=0;
  for(struct cmsghdr *c=CMSG_FIRSTHDR(&msg);c;c=CMSG_NXTHDR(&msg,c))if(c->cmsg_level==SOL_SOCKET&&c->cmsg_type==SCM_RIGHTS){size_t bytes=c->cmsg_len>=CMSG_LEN(0)?c->cmsg_len-CMSG_LEN(0):0;size_t n=bytes/sizeof(int);int *f=(int*)CMSG_DATA(c);for(size_t j=0;j<n&&nfds<4;j++)fds[nfds++]=f[j];}
  if(received==28 && !memcmp(header,"CVP1",4) && !(msg.msg_flags&(MSG_TRUNC|MSG_CTRUNC)) && nfds==1){
   int source=fds[0];uint32_t v[6];for(int i=0;i<6;i++){unsigned char *q=header+4+i*4;v[i]=(uint32_t)q[0]|(uint32_t)q[1]<<8|(uint32_t)q[2]<<16|(uint32_t)q[3]<<24;}
   uint32_t x=v[0],y=v[1],w=v[2],h=v[3],pitch=v[4],size=v[5];struct stat st;
   if(!count||!w||!h||x>=info.width||y>=info.height||w>info.width-x||h>info.height-y||pitch<w*4||pitch%4||(uint64_t)pitch*h!=size||size>128u*1024u*1024u||fstat(source,&st)||!S_ISREG(st.st_mode)||st.st_uid!=geteuid()||(st.st_mode&077)||st.st_size!=(off_t)size){close(source);rc=19;break;}
   struct owned *dest=&owned[count-1];int failed=0;
   for(uint32_t row=0;row<h;row++){size_t off=0,need=(size_t)w*4;while(off<need){ssize_t n=pread(source,(unsigned char*)dest->map+(size_t)(y+row)*dest->pitch+(size_t)x*4+off,need-off,(off_t)((uint64_t)row*pitch+off));if(n<0&&errno==EINTR)continue;if(n<=0){failed=1;break;}off+=(size_t)n;}if(failed)break;}
   close(source);if(failed){rc=19;break;}if(send(sock,"PATCH OK\n",9,MSG_NOSIGNAL)!=9){rc=18;break;}continue;
  }
  if(received!=24||(msg.msg_flags&(MSG_TRUNC|MSG_CTRUNC))||nfds!=1){for(int i=0;i<nfds;i++)close(fds[i]);rc=14;break;}
  int source=fds[0];uint32_t field[5];for(int i=0;i<5;i++){unsigned char *q=header+4+i*4;field[i]=(uint32_t)q[0]|(uint32_t)q[1]<<8|(uint32_t)q[2]<<16|(uint32_t)q[3]<<24;}
  struct stat source_stat;uint32_t width=field[1],height=field[2],srcpitch=field[3],bytes=field[4];
  if(memcmp(header,"CVF1",4)||field[0]!=1||width!=info.width||height!=info.height||srcpitch<width*4||srcpitch%4||(uint64_t)srcpitch*height!=bytes||bytes>128u*1024u*1024u||fstat(source,&source_stat)||!S_ISREG(source_stat.st_mode)||source_stat.st_uid!=geteuid()||(source_stat.st_mode&077)||source_stat.st_size!=(off_t)bytes||(count&&atomic_load_explicit(&shared->ready,memory_order_acquire)!=1)){close(source);rc=15;break;}
  struct drm_mode_create_dumb dumb={.width=width,.height=height,.bpp=32};void *map=MAP_FAILED;uint32_t fb=0;
  if(ioctl(fd,DRM_IOCTL_MODE_CREATE_DUMB,&dumb)||!dumb.handle||dumb.pitch<width*4||dumb.size<(uint64_t)dumb.pitch*height||dumb.size>128u*1024u*1024u){close(source);rc=16;break;}
  struct drm_mode_map_dumb m={.handle=dumb.handle};
  if(ioctl(fd,DRM_IOCTL_MODE_MAP_DUMB,&m)||(map=mmap(NULL,(size_t)dumb.size,PROT_READ|PROT_WRITE,MAP_SHARED,fd,(off_t)m.offset))==MAP_FAILED){close(source);struct drm_mode_destroy_dumb z={.handle=dumb.handle};ioctl(fd,DRM_IOCTL_MODE_DESTROY_DUMB,&z);rc=16;break;}
  int badread=0;for(uint32_t y=0;y<height;y++){size_t todo=(size_t)width*4,off=0;while(off<todo){ssize_t k=pread(source,(unsigned char*)map+(size_t)y*dumb.pitch+off,todo-off,(off_t)((uint64_t)y*srcpitch+off));if(k<0&&errno==EINTR)continue;if(k<=0){badread=1;break;}off+=(size_t)k;}if(badread)break;}close(source);
  uint32_t handles[4]={dumb.handle},pitches[4]={dumb.pitch},offsets[4]={0};
  if(badread||drmModeAddFB2(fd,width,height,DRM_FORMAT_XRGB8888,handles,pitches,offsets,&fb,0)||!fb){munmap(map,(size_t)dumb.size);struct drm_mode_destroy_dumb z={.handle=dumb.handle};ioctl(fd,DRM_IOCTL_MODE_DESTROY_DUMB,&z);rc=17;break;}
  owned[count++]=(struct owned){dumb.handle,fb,dumb.pitch,map,(size_t)dumb.size};
  if(count==1){printf("READY plane=%u fb_property=%u fence_property=%u damage_property=%u shadow_fb=%u width=%u height=%u pitch=%u\n",plane,fbprop,fence,damage,fb,width,height,dumb.pitch);fflush(stdout);}
  else atomic_store_explicit(&shared->shadow_fb,fb,memory_order_release);
  char response[80];int n=snprintf(response,sizeof(response),"OK %u %u\n",count,fb);if(n<0||(size_t)n>=sizeof(response)||send(sock,response,(size_t)n,MSG_NOSIGNAL)!=n){rc=18;break;}
 }
 if(count==24)fprintf(stderr,"FRAME_LIMIT_REACHED\n");
 /* Never remove or destroy a registered framebuffer while MPC may scan it out.
  * Closing this duplicate leaves them on the shared host description until the
  * supervised stop-app / stop-owner sequence releases that description. */
 for(unsigned i=0;i<count;i++)munmap(owned[i].map,owned[i].len);
 munmap(shared,sizeof(*shared));close(fd);return rc;
}
