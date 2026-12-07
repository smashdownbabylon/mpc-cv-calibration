#ifndef CV_MOCK_REDIRECT_H
#define CV_MOCK_REDIRECT_H
#include <glob.h>
#include <sys/types.h>
#include <poll.h>
#include <time.h>
int mock_glob(const char *,int,int(*)(const char *,int),glob_t *);
void mock_globfree(glob_t *);
int mock_open(const char *,int,...);
int mock_ioctl(int,unsigned long,...);
int mock_close(int);
ssize_t mock_read(int,void *,size_t);
int mock_poll(struct pollfd *,nfds_t,int);
int mock_clock_gettime(clockid_t,struct timespec *);
#define glob mock_glob
#define globfree mock_globfree
#define open mock_open
#define ioctl mock_ioctl
#define close mock_close
#define read mock_read
#define poll mock_poll
#define clock_gettime mock_clock_gettime
#endif
