/* SPDX-License-Identifier: GPL-3.0-or-later */
/* For programs that show web pages with WebKitGTK.
   1. pthread_getattr_np() on ANOTHER thread: box64 (0.4.5) gives its native
      stack, not the emulated one. WebKit asks this for each thread it creates,
      and JavaScript in a worker then writes outside its stack: the page
      disappears. Here every new thread writes down its own stack.
   2. The process that draws the page stops for minutes, the first time, while
      GStreamer tries all its plugins: there it gets none (no audio and video). */
typedef unsigned long thread;
extern void *dlsym(void *, const char *);
extern void *malloc(unsigned long);
extern void free(void *);
extern thread pthread_self(void);
extern int sched_yield(void);
extern int setenv(const char *, const char *, int);
extern int pthread_attr_destroy(void *);
extern int pthread_attr_getstack(const void *, void **, unsigned long *);
extern int pthread_attr_setstack(void *, void *, unsigned long);
extern int open(const char *, int, ...), close(int);
extern long read(int, void *, unsigned long);
#define NEXT ((void *)-1L)
#define MOST 4096 /* a power of 2 */

/* Never emptied: a new thread with the id of an ended one replaces its entry. */
static struct { thread id; void *stack; unsigned long size; } known[MOST];

/* The entry of a thread, a free one when add is set, or -1. */
static int find(thread id, int add) {
    unsigned at = (id >> 12) & (MOST - 1);
    for (int i = 0; i < MOST; i++, at = (at + 1) & (MOST - 1)) {
        thread there = __atomic_load_n(&known[at].id, __ATOMIC_ACQUIRE);
        if (there == id) return at;
        if (!there) {
            if (!add) return -1;
            if (__atomic_compare_exchange_n(&known[at].id, &there, id, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return at;
            if (there == id) return at;
        }
    }
    return -1;
}

static int next_getattr(thread id, void *attr) {
    static int (*next)(thread, void *);
    if (!next) next = (int (*)(thread, void *))dlsym(NEXT, "pthread_getattr_np");
    return next(id, attr);
}

struct start { void *(*run)(void *); void *arg; int *ready; };

static void *begin(void *data) {
    struct start s = *(struct start *)data;
    free(data);
    long attr[8]; /* pthread_attr_t: 56 bytes */
    void *stack;
    unsigned long size;
    if (next_getattr(pthread_self(), attr) == 0) {
        int at = pthread_attr_getstack(attr, &stack, &size) == 0 ? find(pthread_self(), 1) : -1;
        if (at >= 0) {
            known[at].stack = stack;
            known[at].size = size;
        }
        pthread_attr_destroy(attr);
    }
    __atomic_store_n(s.ready, 1, __ATOMIC_RELEASE);
    return s.run(s.arg);
}

int pthread_create(thread *id, const void *attr, void *(*run)(void *), void *arg) {
    static int (*next)(thread *, const void *, void *(*)(void *), void *);
    if (!next) next = (int (*)(thread *, const void *, void *(*)(void *), void *))dlsym(NEXT, "pthread_create");
    struct start *s = malloc(sizeof *s);
    if (!s) return 11; /* EAGAIN */
    int ready = 0;
    s->run = run;
    s->arg = arg;
    s->ready = &ready;
    int error = next(id, attr, begin, s);
    if (error) free(s);
    /* Whoever has the id must find the right stack. */
    else while (!__atomic_load_n(&ready, __ATOMIC_ACQUIRE)) sched_yield();
    return error;
}

int pthread_getattr_np(thread id, void *attr) {
    int error = next_getattr(id, attr);
    int at = error || id == pthread_self() ? -1 : find(id, 0);
    if (at >= 0) pthread_attr_setstack(attr, known[at].stack, known[at].size);
    return error;
}

__attribute__((constructor)) static void no_plugins(void) {
    static const char web[] = "/WebKitWebProcess";
    char line[4096]; /* the first argument is the program */
    int file = open("/proc/self/cmdline", 02000000 /* O_CLOEXEC */);
    long n = file < 0 ? 0 : read(file, line, sizeof line);
    if (file >= 0) close(file);
    for (long i = 0; i + (long)sizeof web <= n && line[i]; i++) {
        unsigned long k = 0;
        while (k < sizeof web && line[i + k] == web[k]) k++;
        if (k == sizeof web) setenv("GST_PLUGIN_SYSTEM_PATH_1_0", "/nonexistent", 0);
    }
}
