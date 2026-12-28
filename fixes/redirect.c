/* SPDX-License-Identifier: GPL-3.0-or-later */
/* If an absolute /usr or /opt path is missing on the host but exists in the
   folder of an imported program ($ARMISTIZIO_FILES) or in the x86 environment
   ($ARMISTIZIO_ROOT), use the latter. Reads and dlopen only. */
typedef __SIZE_TYPE__ size_t;
extern char *getenv(const char *);
extern void *dlsym(void *, const char *);
#define NEXT ((void *)-1L)
static long sys_access(const char *p) {
    long r; register long r10 __asm__("r10") = 0;
    __asm__ volatile("syscall" : "=a"(r) : "a"(269L), "D"(-100L), "S"(p), "d"(0L), "r"(r10) : "rcx", "r11", "memory");
    return r;
}
static const char *join(const char *r, const char *p, char *b) {
    size_t n = 0;
    for (const char *s = r; *s; s++) { if (n >= 4094) return 0; b[n++] = *s; }
    for (const char *s = p; *s; s++) { if (n >= 4094) return 0; b[n++] = *s; }
    b[n] = 0;
    return b;
}
static int movable(const char *p) {
    return p && p[0] == '/' && ((p[1] == 'u' && p[2] == 's' && p[3] == 'r' && p[4] == '/')
                                || (p[1] == 'o' && p[2] == 'p' && p[3] == 't' && p[4] == '/'));
}
/* The path inside one of the two folders, if it exists there; else 0. */
static const char *inside(const char *p, char *b) {
    const char *r = getenv("ARMISTIZIO_FILES");
    if (r && join(r, p, b) && sys_access(b) == 0) return b;
    r = getenv("ARMISTIZIO_ROOT");
    return r && join(r, p, b) && sys_access(b) == 0 ? b : 0;
}
static const char *fix(const char *p, char *b) {
    if (!movable(p) || sys_access(p) == 0) return p;
    const char *found = inside(p, b);
    return found ? found : p;
}
#define GET(name, T) static T f; if (!f) f = (T)dlsym(NEXT, #name); char b[4096]
#define P1(R, name) R name(const char *p) { typedef R (*T)(const char *); GET(name, T); return f(fix(p, b)); }
#define P2(R, name, A) R name(const char *p, A a) { typedef R (*T)(const char *, A); GET(name, T); return f(fix(p, b), a); }
#define P3(R, name, A, B) R name(const char *p, A a, B c) { typedef R (*T)(const char *, A, B); GET(name, T); return f(fix(p, b), a, c); }
#define AT2(R, name, A, B) R name(int d, const char *p, A a, B c) { typedef R (*T)(int, const char *, A, B); GET(name, T); return f(d, fix(p, b), a, c); }
P3(int, open, int, unsigned) P3(int, open64, int, unsigned)
P2(int, __open_2, int) P2(int, __open64_2, int)
AT2(int, openat, int, unsigned) AT2(int, openat64, int, unsigned)
P2(void *, fopen, const char *) P2(void *, fopen64, const char *)
P2(int, stat, void *) P2(int, stat64, void *) P2(int, lstat, void *) P2(int, lstat64, void *)
AT2(int, fstatat, void *, int) AT2(int, fstatat64, void *, int)
P2(int, access, int) P1(void *, opendir)
/* Translations: libc opens them itself, out of reach of the functions above.
   Those of x86 programs are in the environment, whatever the host has. */
char *bindtextdomain(const char *domain, const char *p) {
    typedef char *(*T)(const char *, const char *);
    GET(bindtextdomain, T);
    const char *found = movable(p) ? inside(p, b) : 0;
    if (found) p = found;
    return f(domain, p);
}
/* Plugins with a fixed path (certificates of p11-kit, WebKit): where the host
   has its own, it is an ARM library and cannot be opened. */
void *dlopen(const char *p, int flags) {
    typedef void *(*T)(const char *, int);
    GET(dlopen, T);
    void *library = f(p, flags);
    const char *found = !library && movable(p) ? inside(p, b) : 0;
    return found ? f(found, flags) : library;
}
int statx(int d, const char *p, int fl, unsigned m, void *s) { typedef int (*T)(int, const char *, int, unsigned, void *); GET(statx, T); return f(d, fix(p, b), fl, m, s); }
