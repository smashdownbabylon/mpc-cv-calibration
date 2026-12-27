#define _GNU_SOURCE
/* Overlay screen owner: shows the app on a free hardware overlay plane ABOVE the running MPC application.
 *
 *   overlay_owner --overlay MPC_PID SOCKFD STATEFILE
 *       Borrows MPC's own DRM file (pidfd_getfd: the same open file, hence the same DRM master), makes one buffer
 *       at the display's size and prints "READY <width> <height> <fb>". MPC's own plane is never touched.
 *       On SOCKFD (AF_UNIX datagram) it accepts:
 *         CVF1 full frame + 1 fd  (<4sIIIII: magic, version, width, height, stride, bytes) -> "OK <count> <fb>"
 *         CVP1 patch      + 1 fd  (<4s6I:  magic, x, y, width, height, stride, bytes)    -> "PATCH OK"
 *         SHOW (4 bytes, no fd): puts the buffer on the free overlay plane with the highest zpos  -> "SHOWN <plane>"
 *         HIDE (4 bytes, no fd): switches that plane off                                           -> "HIDDEN"
 *       Frames are written straight into the buffer (no display commit). Only SHOW and HIDE commit, and those
 *       commits name the overlay plane alone. While shown, the plane and buffer ids are kept in STATEFILE
 *       ("<pid> <plane> <fb> <handle>") so that --clear can undo a crash.
 *       Exits at once when MPC exits (never holds MPC's display file across an MPC restart), on SIGTERM/SIGINT/
 *       SIGHUP, on socket close, or on a protocol error; it switches its plane off first whenever it can.
 *
 *   overlay_owner --clear STATEFILE
 *       If STATEFILE names the running MPC, switches that plane off when it still shows that buffer, and removes
 *       the buffer. For the app's stop handler, after a crash of the owner. */
#include <xf86drm.h>
#include <xf86drmMode.h>
#include <drm_fourcc.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>
#ifndef SYS_pidfd_getfd
#define SYS_pidfd_getfd 438
#endif

static volatile sig_atomic_t stopping;
static void on_signal(int s) { (void)s; stopping = 1; }

static const char *NAMES[10] = {"FB_ID", "CRTC_ID", "SRC_X", "SRC_Y", "SRC_W", "SRC_H", "CRTC_X", "CRTC_Y", "CRTC_W", "CRTC_H"};

struct ov {
    int fd, pidfd, pid; uint32_t mpc_plane, crtc, crtc_index, w, h, plane, ids[10], fb, handle, pitch; size_t size; uint8_t *map;
    const char *statefile;
};

static uint64_t plane_prop(int fd, uint32_t plane, const char *name, uint32_t *id) {
    uint64_t value = 0; if (id) *id = 0;
    drmModeObjectPropertiesPtr all = drmModeObjectGetProperties(fd, plane, DRM_MODE_OBJECT_PLANE);
    for (uint32_t i = 0; all && i < all->count_props; i++) {
        drmModePropertyPtr p = drmModeGetProperty(fd, all->props[i]);
        if (p && !strcmp(p->name, name)) { value = all->prop_values[i]; if (id) *id = p->prop_id; }
        drmModeFreeProperty(p);
    }
    drmModeFreeObjectProperties(all);
    return value;
}

/* MPC's display file, borrowed. MPC may hold the display more than once (a plugin's UI opens its own): the one
 * to borrow is the DRM master. Each candidate is asked for a master-only operation on plane 0, which does not
 * exist: the master gets ENOENT/EINVAL, any other file EACCES. Nothing is changed on any of them. */
static int borrow(int pid, int *pidfd_out) {
    char path[64], link[256]; int fds[16], nfds = 0;
    snprintf(path, sizeof path, "/proc/%d/exe", pid);
    ssize_t n = readlink(path, link, sizeof link - 1);
    if (n <= 0 || (link[n] = 0, strcmp(link, "/usr/bin/MPC"))) { fprintf(stderr, "pid %d is not MPC\n", pid); return -1; }
    for (int i = 0; i < 4096 && nfds < 16; i++) {
        snprintf(path, sizeof path, "/proc/%d/fd/%d", pid, i);
        n = readlink(path, link, sizeof link - 1);
        if (n > 0) { link[n] = 0; if (!strcmp(link, "/dev/dri/card0")) fds[nfds++] = i; }
    }
    int pidfd = (int)syscall(SYS_pidfd_open, pid, 0);
    if (pidfd < 0) { perror("pidfd_open"); return -1; }
    int chosen = -1, masters = 0;
    for (int i = 0; i < nfds; i++) {
        int fd = (int)syscall(SYS_pidfd_getfd, pidfd, fds[i], 0);
        if (fd < 0) continue;
        struct drm_mode_set_plane sp = {0};
        int r = ioctl(fd, DRM_IOCTL_MODE_SETPLANE, &sp), e = errno;
        if (r && e != EACCES) { masters++; if (chosen < 0) { chosen = fd; continue; } }
        close(fd);
    }
    if (masters != 1) { fprintf(stderr, "MPC has %d display files, %d of them master\n", nfds, masters); if (chosen >= 0) close(chosen); close(pidfd); return -1; }
    if (drmSetClientCap(chosen, DRM_CLIENT_CAP_ATOMIC, 1)) { perror("atomic cap"); close(chosen); close(pidfd); return -1; }
    *pidfd_out = pidfd;
    return chosen;
}

/* the CRTC MPC shows on: the one its (only) active plane is on */
static int find_crtc(struct ov *o) {
    drmModePlaneResPtr ps = drmModeGetPlaneResources(o->fd); drmModeResPtr res = drmModeGetResources(o->fd);
    int ok = 0;
    for (uint32_t i = 0; ps && i < ps->count_planes; i++) {
        drmModePlanePtr p = drmModeGetPlane(o->fd, ps->planes[i]);
        if (p && p->crtc_id && p->fb_id && !o->crtc) { o->crtc = p->crtc_id; o->mpc_plane = p->plane_id; }
        drmModeFreePlane(p);
    }
    for (int i = 0; res && i < res->count_crtcs; i++) if (res->crtcs[i] == o->crtc) { o->crtc_index = (uint32_t)i; ok = 1; }
    drmModeCrtcPtr c = ok ? drmModeGetCrtc(o->fd, o->crtc) : NULL;
    if (!c || !c->mode_valid) ok = 0; else { o->w = c->mode.hdisplay; o->h = c->mode.vdisplay; }
    drmModeFreeCrtc(c); drmModeFreeResources(res); drmModeFreePlaneResources(ps);
    return ok;
}

/* a plane that is off, can go on MPC's CRTC and takes XRGB8888; the one with the highest zpos */
static uint32_t free_plane(struct ov *o) {
    drmModePlaneResPtr ps = drmModeGetPlaneResources(o->fd); uint32_t best = 0; uint64_t bz = 0;
    for (uint32_t i = 0; ps && i < ps->count_planes; i++) {
        drmModePlanePtr p = drmModeGetPlane(o->fd, ps->planes[i]);
        int fmt = 0;
        for (uint32_t k = 0; p && k < p->count_formats; k++) if (p->formats[k] == DRM_FORMAT_XRGB8888) fmt = 1;
        if (p && fmt && !p->fb_id && !p->crtc_id && (p->possible_crtcs & (1u << o->crtc_index))) {
            uint32_t zid; uint64_t z = plane_prop(o->fd, p->plane_id, "zpos", &zid);
            if (zid && (!best || z >= bz)) { best = p->plane_id; bz = z; }
        }
        drmModeFreePlane(p);
    }
    drmModeFreePlaneResources(ps);
    return best;
}

/* blocking atomic commit naming the overlay plane only; waits out MPC's own flip if one is in flight */
static int commit(struct ov *o, uint32_t plane, uint32_t fb) {
    uint32_t ids[10];
    for (int i = 0; i < 10; i++) { plane_prop(o->fd, plane, NAMES[i], &ids[i]); if (!ids[i]) return -ENOENT; }
    for (int attempt = 0; attempt < 200; attempt++) {
        drmModeAtomicReqPtr r = drmModeAtomicAlloc();
        uint64_t v[10] = {fb, fb ? o->crtc : 0, 0, 0, (uint64_t)o->w << 16, (uint64_t)o->h << 16, 0, 0, o->w, o->h};
        for (int i = 0; i < (fb ? 10 : 2); i++) drmModeAtomicAddProperty(r, plane, ids[i], v[i]);
        int rc = drmModeAtomicCommit(o->fd, r, 0, NULL);
        drmModeAtomicFree(r);
        if (!rc) return 0;
        if (errno != EBUSY && errno != EINTR) return -errno;
        usleep(5000);
    }
    return -EBUSY;
}

static void write_state(struct ov *o) {
    if (!o->statefile) return;
    char tmp[512]; snprintf(tmp, sizeof tmp, "%s.tmp", o->statefile);
    FILE *f = fopen(tmp, "w");
    if (f) { fprintf(f, "%d %u %u %u\n", o->pid, o->plane, o->fb, o->handle); fclose(f); rename(tmp, o->statefile); }
}

static int hide(struct ov *o) {
    if (!o->plane) return 0;
    drmModePlanePtr p = drmModeGetPlane(o->fd, o->plane);
    int ours = p && p->fb_id == o->fb;
    drmModeFreePlane(p);
    int rc = ours ? commit(o, o->plane, 0) : 0;   /* someone else (MPC) took the plane: leave it alone */
    if (!rc) { o->plane = 0; if (o->statefile) unlink(o->statefile); }
    return rc;
}

static int show(struct ov *o) {
    if (o->plane) {
        drmModePlanePtr p = drmModeGetPlane(o->fd, o->plane);
        int still = p && p->fb_id == o->fb; drmModeFreePlane(p);
        if (still) return 0;
        o->plane = 0;
    }
    uint32_t plane = free_plane(o);
    if (!plane) return -ENOSPC;
    o->plane = plane; write_state(o);     /* recorded before the commit, so a crash in between can still be cleared */
    int rc = commit(o, plane, o->fb);
    if (rc) { o->plane = 0; if (o->statefile) unlink(o->statefile); }
    return rc;
}

/* Watching MPC's own screen (read only): when most of it changes while the app is shown, MPC has changed page
 * underneath (Main, Menu or another hardware button): the app is told, and hides itself. */
#define GX 100
#define GY 160
struct view { uint32_t fb, handle, pitch, w, h; size_t len; const uint8_t *map; };
static struct view views[4]; static int watch_ok = 1;
static const struct view *mpc_view(struct ov *o) {
    drmModePlanePtr p = drmModeGetPlane(o->fd, o->mpc_plane); uint32_t fb = p ? p->fb_id : 0; drmModeFreePlane(p);
    if (!fb) return NULL;
    for (int i = 0; i < 4; i++) if (views[i].fb == fb && views[i].map) return &views[i];
    int slot = -1; for (int i = 0; i < 4; i++) if (!views[i].map) { slot = i; break; }
    if (slot < 0) { watch_ok = 0; return NULL; }      /* MPC uses more buffers than expected: stop watching */
    struct drm_mode_fb_cmd2 info = {.fb_id = fb};
    if (drmIoctl(o->fd, DRM_IOCTL_MODE_GETFB2, &info) || !info.handles[0] || (info.pixel_format != DRM_FORMAT_XRGB8888 && info.pixel_format != DRM_FORMAT_ARGB8888)) { watch_ok = 0; return NULL; }
    struct drm_mode_map_dumb md = {.handle = info.handles[0]};
    size_t len = (size_t)info.pitches[0] * info.height;
    const uint8_t *m = drmIoctl(o->fd, DRM_IOCTL_MODE_MAP_DUMB, &md) ? MAP_FAILED : mmap(NULL, len, PROT_READ, MAP_SHARED, o->fd, (off_t)md.offset);
    if (m == MAP_FAILED) { struct drm_gem_close gc = {.handle = info.handles[0]}; drmIoctl(o->fd, DRM_IOCTL_GEM_CLOSE, &gc); watch_ok = 0; return NULL; }
    views[slot] = (struct view){fb, info.handles[0], info.pitches[0], info.width, info.height, len, m};
    return &views[slot];
}
static void unwatch(struct ov *o) {
    for (int i = 0; i < 4; i++) if (views[i].map) {
        munmap((void *)views[i].map, views[i].len);
        struct drm_gem_close gc = {.handle = views[i].handle}; drmIoctl(o->fd, DRM_IOCTL_GEM_CLOSE, &gc);
        views[i] = (struct view){0};
    }
}
static int sample(struct ov *o, uint32_t *out) {
    const struct view *v = watch_ok ? mpc_view(o) : NULL;
    if (!v) return 0;
    for (int gy = 0; gy < GY; gy++) for (int gx = 0; gx < GX; gx++)
        out[gy * GX + gx] = ((const uint32_t *)(v->map + (size_t)(gy * v->h / GY) * v->pitch))[gx * v->w / GX] & 0xffffff;
    return 1;
}
static int changed_pct(const uint32_t *a, const uint32_t *b) {
    int n = 0;
    for (int i = 0; i < GX * GY; i++) {
        int dr = (int)(a[i] >> 16 & 255) - (int)(b[i] >> 16 & 255), dg = (int)(a[i] >> 8 & 255) - (int)(b[i] >> 8 & 255), db = (int)(a[i] & 255) - (int)(b[i] & 255);
        if (abs(dr) + abs(dg) + abs(db) > 48) n++;
    }
    return n * 100 / (GX * GY);
}

static int reply(int sock, const char *m) { return send(sock, m, strlen(m), MSG_NOSIGNAL) == (ssize_t)strlen(m) ? 0 : -1; }

static int clear(const char *statefile) {
    FILE *f = fopen(statefile, "r"); int pid = 0; unsigned plane = 0, fb = 0, handle = 0;
    if (!f) return 0;
    int n = fscanf(f, "%d %u %u %u", &pid, &plane, &fb, &handle); fclose(f);
    if (n != 4 || pid <= 1 || !plane || !fb) { unlink(statefile); return 0; }
    struct ov o = {0}; o.pid = pid;
    o.fd = borrow(pid, &o.pidfd);
    if (o.fd < 0) { unlink(statefile); return 0; }      /* that MPC is gone: its planes went with it */
    int rc = 0;
    if (find_crtc(&o)) {
        drmModePlanePtr p = drmModeGetPlane(o.fd, plane);
        if (p && p->fb_id == fb) rc = commit(&o, plane, 0);
        drmModeFreePlane(p);
    }
    drmModeRmFB(o.fd, fb);
    if (handle) { struct drm_mode_destroy_dumb z = {.handle = handle}; drmIoctl(o.fd, DRM_IOCTL_MODE_DESTROY_DUMB, &z); }
    printf("CLEARED plane=%u fb=%u rc=%d\n", plane, fb, rc);
    unlink(statefile); close(o.fd); close(o.pidfd);
    return rc ? 1 : 0;
}

int main(int argc, char **argv) {
    if (argc == 3 && !strcmp(argv[1], "--clear")) return clear(argv[2]);
    if (argc != 5 || strcmp(argv[1], "--overlay")) { fprintf(stderr, "usage: overlay_owner --overlay MPC_PID SOCKFD STATEFILE | --clear STATEFILE\n"); return 2; }
    struct ov o = {0}; o.pid = atoi(argv[2]); int sock = atoi(argv[3]); o.statefile = argv[4];
    struct stat sst; if (o.pid <= 1 || sock < 0 || fstat(sock, &sst) || !S_ISSOCK(sst.st_mode)) { fprintf(stderr, "bad arguments\n"); return 2; }
    struct sigaction sa = {0}; sa.sa_handler = on_signal; sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, NULL); sigaction(SIGINT, &sa, NULL); sigaction(SIGHUP, &sa, NULL); signal(SIGPIPE, SIG_IGN);
    if ((o.fd = borrow(o.pid, &o.pidfd)) < 0) return 3;
    if (!find_crtc(&o)) { fprintf(stderr, "MPC's display not found\n"); return 4; }
    struct drm_mode_create_dumb cd = {.width = o.w, .height = o.h, .bpp = 32};
    if (drmIoctl(o.fd, DRM_IOCTL_MODE_CREATE_DUMB, &cd)) { perror("CREATE_DUMB"); return 5; }
    o.handle = cd.handle; o.pitch = cd.pitch; o.size = cd.size;
    struct drm_mode_map_dumb md = {.handle = o.handle};
    uint32_t handles[4] = {o.handle}, pitches[4] = {o.pitch}, offsets[4] = {0};
    if (drmIoctl(o.fd, DRM_IOCTL_MODE_MAP_DUMB, &md) || (o.map = mmap(NULL, o.size, PROT_READ | PROT_WRITE, MAP_SHARED, o.fd, (off_t)md.offset)) == MAP_FAILED
        || drmModeAddFB2(o.fd, o.w, o.h, DRM_FORMAT_XRGB8888, handles, pitches, offsets, &o.fb, 0)) { perror("buffer"); return 5; }
    memset(o.map, 0, o.size);
    printf("READY %u %u %u\n", o.w, o.h, o.fb); fflush(stdout);

    unsigned count = 0; int rc = 0;
    static uint32_t base[GX * GY], prev[GX * GY], cur[GX * GY];
    int watching = 0, have_base = 0, have_prev = 0, over = 0; struct timespec shown_at = {0};
    int threshold = getenv("CVCAL_CHANGE_PCT") ? atoi(getenv("CVCAL_CHANGE_PCT")) : 30;
    while (!stopping) {
        struct pollfd pf[2] = {{.fd = sock, .events = POLLIN}, {.fd = o.pidfd, .events = POLLIN}};
        int r = poll(pf, 2, watching ? 150 : 500);
        if (r < 0) { if (errno == EINTR) continue; rc = 1; break; }
        if (pf[1].revents) { fprintf(stderr, "MPC exited\n"); rc = 3; break; }
        if (watching && o.plane && sample(&o, cur)) {
            struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
            double age = (t.tv_sec - shown_at.tv_sec) + (t.tv_nsec - shown_at.tv_nsec) / 1e9;
            if (!have_base) {                     /* settle first: MPC may still be closing its menu after the tap */
                if (age > 1.0 && have_prev && changed_pct(cur, prev) < 3) { memcpy(base, cur, sizeof base); have_base = 1; printf("WATCHING\n"); fflush(stdout); }
                memcpy(prev, cur, sizeof prev); have_prev = 1;
            } else {
                int pct = changed_pct(cur, base);
                over = pct >= threshold ? over + 1 : 0;
                if (over >= 2) { printf("MPC_SCREEN_CHANGED %d\n", pct); fflush(stdout); watching = 0; }
            }
        }
        if (!r) continue;
        if (pf[0].revents & (POLLERR | POLLHUP | POLLNVAL)) break;
        unsigned char hdr[64]; char cbuf[CMSG_SPACE(sizeof(int) * 4)]; struct iovec iov = {hdr, sizeof hdr};
        struct msghdr mh = {.msg_iov = &iov, .msg_iovlen = 1, .msg_control = cbuf, .msg_controllen = sizeof cbuf};
        ssize_t n = recvmsg(sock, &mh, MSG_CMSG_CLOEXEC);
        if (n < 0) { if (errno == EINTR) continue; rc = 1; break; }
        if (n == 0) break;
        int fd = -1, nfd = 0;
        for (struct cmsghdr *c = CMSG_FIRSTHDR(&mh); c; c = CMSG_NXTHDR(&mh, c))
            if (c->cmsg_level == SOL_SOCKET && c->cmsg_type == SCM_RIGHTS) {
                nfd = (int)((c->cmsg_len - CMSG_LEN(0)) / sizeof(int));
                for (int k = 0; k < nfd; k++) { int x; memcpy(&x, CMSG_DATA(c) + k * sizeof(int), sizeof x); if (!k) fd = x; else close(x); }
            }
        if (mh.msg_flags & (MSG_TRUNC | MSG_CTRUNC)) { if (fd >= 0) close(fd); rc = 1; break; }
        if (n == 4 && nfd == 0 && (!memcmp(hdr, "SHOW", 4) || !memcmp(hdr, "HIDE", 4))) {
            int e = hdr[0] == 'S' ? show(&o) : hide(&o);
            watching = !e && hdr[0] == 'S' && o.mpc_plane; have_base = have_prev = over = 0; clock_gettime(CLOCK_MONOTONIC, &shown_at);
            char line[64];
            if (e) snprintf(line, sizeof line, "ERR %s\n", strerror(-e));
            else if (hdr[0] == 'S') snprintf(line, sizeof line, "SHOWN %u\n", o.plane);
            else snprintf(line, sizeof line, "HIDDEN\n");
            if (reply(sock, line)) { rc = 1; break; }
            continue;
        }
        int full = n == 24 && !memcmp(hdr, "CVF1", 4), patch = n == 28 && !memcmp(hdr, "CVP1", 4);
        if ((!full && !patch) || nfd != 1 || fd < 0) { fprintf(stderr, "bad message\n"); if (fd >= 0) close(fd); rc = 1; break; }
        uint32_t v[6]; memcpy(v, hdr + 4, full ? 20 : 24);
        uint32_t x, y, w, h, stride, bytes;
        if (full) { if (v[0] != 1) { close(fd); rc = 1; break; } x = 0; y = 0; w = v[1]; h = v[2]; stride = v[3]; bytes = v[4]; }
        else { x = v[0]; y = v[1]; w = v[2]; h = v[3]; stride = v[4]; bytes = v[5]; }
        struct stat st;
        if (!w || !h || x + w > o.w || y + h > o.h || x + w < x || y + h < y || stride < w * 4 || stride % 4 || (uint64_t)stride * h != bytes
            || bytes > 64u * 1024 * 1024 || (full && (w != o.w || h != o.h)) || fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_size != (off_t)bytes) {
            fprintf(stderr, "frame does not fit the display (%ux%u at %u,%u on %ux%u)\n", w, h, x, y, o.w, o.h); close(fd); rc = 1; break;
        }
        uint8_t *src = mmap(NULL, bytes, PROT_READ, MAP_SHARED, fd, 0); close(fd);
        if (src == MAP_FAILED) { rc = 1; break; }
        for (uint32_t row = 0; row < h; row++) memcpy(o.map + (size_t)(y + row) * o.pitch + (size_t)x * 4, src + (size_t)row * stride, (size_t)w * 4);
        munmap(src, bytes);
        char line[64];
        if (full) snprintf(line, sizeof line, "OK %u %u\n", ++count, o.fb); else snprintf(line, sizeof line, "PATCH OK\n");
        if (reply(sock, line)) { rc = 1; break; }
    }
    unwatch(&o);
    if (rc != 3) hide(&o);                       /* MPC gone (rc 3): its display file, planes and our buffer go with it */
    else if (o.statefile) unlink(o.statefile);
    munmap(o.map, o.size);
    if (rc != 3) { drmModeRmFB(o.fd, o.fb); struct drm_mode_destroy_dumb z = {.handle = o.handle}; drmIoctl(o.fd, DRM_IOCTL_MODE_DESTROY_DUMB, &z); }
    close(o.fd); close(o.pidfd);
    return rc;
}
