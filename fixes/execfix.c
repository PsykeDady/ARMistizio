/* SPDX-License-Identifier: GPL-3.0-or-later */
/* An AppImage started by an x86 program (a launcher, an updater) cannot run:
   it mounts itself with FUSE, and its first program is a script whose x86
   children nobody can start. Here it goes to "armistizio open", which imports
   it the first time and then starts it. Everything else is left as it is. */
extern char *getenv(const char *);
extern void *dlsym(void *, const char *);
#define NEXT ((void *)-1L)
#define MOST 1000

static long call(long n, long a, long b, long c) {
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c) : "rcx", "r11", "memory");
    return r;
}
/* ELF with the mark of AppImage type 2. Only paths: no search in PATH. */
static int appimage(const char *path) {
    int slash = 0;
    if (!path) return 0;
    for (const char *c = path; *c; c++) slash |= *c == '/';
    if (!slash) return 0;
    long file = call(2, (long)path, 02000000 /* O_CLOEXEC */, 0);
    if (file < 0) return 0;
    unsigned char b[11];
    long n = call(0, file, (long)b, sizeof b);
    call(3, file, 0, 0);
    return n == sizeof b && b[0] == 0x7f && b[1] == 'E' && b[2] == 'L' && b[3] == 'F'
           && b[8] == 'A' && b[9] == 'I' && b[10] == 2;
}
/* The command to run instead, its arguments in out; 0: leave it alone.
   Nothing is allocated: this may run between fork and exec. */
static const char *instead(const char *path, char *const *args, const char **out) {
    const char *command = appimage(path) ? getenv("ARMISTIZIO_COMMAND") : 0;
    if (!command) return 0;
    int n = 0;
    out[n++] = command;
    out[n++] = "open";
    out[n++] = path;
    for (int i = 1; args && args[0] && args[i]; i++) {
        if (n == MOST - 1) return 0;
        out[n++] = args[i];
    }
    out[n] = 0;
    return command;
}

#define EXEC(name, parameters, extra) \
int name parameters { \
    static int (*next) parameters; \
    if (!next) next = (int (*) parameters)dlsym(NEXT, #name); \
    const char *changed[MOST], *command = instead(path, args, changed); \
    if (command) { path = command; args = (char *const *)changed; } \
    return next extra; \
}
EXEC(execve, (const char *path, char *const *args, char *const *env), (path, args, env))
EXEC(execv, (const char *path, char *const *args), (path, args))
EXEC(execvp, (const char *path, char *const *args), (path, args))
EXEC(execvpe, (const char *path, char *const *args, char *const *env), (path, args, env))
EXEC(posix_spawn, (int *pid, const char *path, const void *actions, const void *attributes, char *const *args, char *const *env),
     (pid, path, actions, attributes, args, env))
EXEC(posix_spawnp, (int *pid, const char *path, const void *actions, const void *attributes, char *const *args, char *const *env),
     (pid, path, actions, attributes, args, env))
