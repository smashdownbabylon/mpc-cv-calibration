/* Unit-test-only redirection: never linked in the review-only device binary. */
#include <sys/types.h>
#include <sys/stat.h>
ssize_t mock_readlink(const char *,char *,size_t);
long mock_syscall(long,...);
int mock_fstat(int,struct stat *);
int mock_stat(const char *,struct stat *);
int mock_close(int);
unsigned int mock_alarm(unsigned int);
int mock_ioctl(int,unsigned long,...);
extern __typeof__(drmModeGetResources) mock_drmModeGetResources;
extern __typeof__(drmModeFreeResources) mock_drmModeFreeResources;
extern __typeof__(drmModeGetConnectorCurrent) mock_drmModeGetConnectorCurrent;
extern __typeof__(drmModeFreeConnector) mock_drmModeFreeConnector;
extern __typeof__(drmModeGetPlaneResources) mock_drmModeGetPlaneResources;
extern __typeof__(drmModeFreePlaneResources) mock_drmModeFreePlaneResources;
extern __typeof__(drmModeGetPlane) mock_drmModeGetPlane;
extern __typeof__(drmModeFreePlane) mock_drmModeFreePlane;
extern __typeof__(drmModeObjectGetProperties) mock_drmModeObjectGetProperties;
extern __typeof__(drmModeFreeObjectProperties) mock_drmModeFreeObjectProperties;
extern __typeof__(drmModeGetProperty) mock_drmModeGetProperty;
extern __typeof__(drmModeFreeProperty) mock_drmModeFreeProperty;
void *mock_mmap(void *,size_t,int,int,int,off_t);
int mock_munmap(void *,size_t);
int mock_pause(void);
extern __typeof__(drmModeAddFB2) mock_drmModeAddFB2;
extern __typeof__(drmModeRmFB) mock_drmModeRmFB;
#define mmap mock_mmap
#define munmap mock_munmap
#define pause mock_pause
#define drmModeAddFB2 mock_drmModeAddFB2
#define drmModeRmFB mock_drmModeRmFB
#define readlink mock_readlink
#define syscall mock_syscall
#define fstat mock_fstat
#define stat(...) mock_stat(__VA_ARGS__)
#define close mock_close
#define alarm mock_alarm
#define ioctl mock_ioctl
#define drmModeGetResources mock_drmModeGetResources
#define drmModeFreeResources mock_drmModeFreeResources
#define drmModeGetConnectorCurrent mock_drmModeGetConnectorCurrent
#define drmModeFreeConnector mock_drmModeFreeConnector
#define drmModeGetPlaneResources mock_drmModeGetPlaneResources
#define drmModeFreePlaneResources mock_drmModeFreePlaneResources
#define drmModeGetPlane mock_drmModeGetPlane
#define drmModeFreePlane mock_drmModeFreePlane
#define drmModeObjectGetProperties mock_drmModeObjectGetProperties
#define drmModeFreeObjectProperties mock_drmModeFreeObjectProperties
#define drmModeGetProperty mock_drmModeGetProperty
#define drmModeFreeProperty mock_drmModeFreeProperty
