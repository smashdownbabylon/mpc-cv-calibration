/* pidfd syscall numbers for older libc headers (e.g. glibc 2.31). The numbers are the same on all architectures. */
#ifndef PIDFD_COMPAT_H
#define PIDFD_COMPAT_H
#include <sys/syscall.h>
#ifndef SYS_pidfd_open
#define SYS_pidfd_open 434
#endif
#ifndef SYS_pidfd_getfd
#define SYS_pidfd_getfd 438
#endif
#endif
