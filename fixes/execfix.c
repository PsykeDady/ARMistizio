/* SPDX-License-Identifier: GPL-3.0-or-later */
/* An AppImage started by an x86 program (a launcher, an updater) cannot run:
   it mounts itself with FUSE, and its first program is a script whose x86
   children nobody can start. Here it goes to "armistizio open", which imports
   it the first time and then starts it.
   A helper program with a fixed /usr path that the host does not have is taken
   from the x86 environment ($ARMISTIZIO_ROOT).
   The processes of WebKit that load and draw web pages are the ARM ones of the
   host when they are of the same version as the x86 library, as they must be:
   emulated, a page takes seconds for each key. Else those of the environment.
   An ARM program, or a script that an ARM one runs, does not get PYTHONHOME and
   GI_TYPELIB_PATH of the x86 environment: the ARM Python would load its modules
   and stop ("zlib not available"; umu-run started by Lutris).
   Everything else is left as it is. */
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
static int starts(const char *s, const char *with) {
    while (*with) if (*s++ != *with++) return 0;
    return 1;
}
/* The helper program to run instead of path, written in b; else path. */
static const char *helper(const char *path, char *b) {
    const char *root = getenv("ARMISTIZIO_ROOT");
    if (!path || !root || !starts(path, "/usr/")) return path;
    if (!starts(path, "/usr/lib/webkit") && call(21 /* access */, (long)path, 0, 0) == 0) return path;
    int n = 0;
    for (const char *c = root; *c; c++) { if (n == 4095) return path; b[n++] = *c; }
    for (const char *c = path; *c; c++) { if (n == 4095) return path; b[n++] = *c; }
    b[n] = 0;
    return call(21, (long)b, 1 /* X_OK */, 0) == 0 ? b : path;
}
/* Whether the host has the same release of WebKit as the environment: the full
   names of the two libraries, which change with each one, are equal.
   path: /usr/lib/webkit2gtk-4.1/PROGRAM, library: libwebkit2gtk-4.1.so.0 */
static int same_webkit(const char *path) {
    const char *root = getenv("ARMISTIZIO_ROOT"), *numbers = "04";
    if (!root || !starts(path, "/usr/lib/webkit") || call(21, (long)path, 1, 0)) return 0;
    for (; *numbers; numbers++) {
        char name[2][256], file[4096];
        long size[2];
        for (int i = 0; i < 2; i++) {
            int n = 0;
            for (const char *c = i ? root : ""; *c; c++) { if (n == 3800) return 0; file[n++] = *c; }
            for (const char *c = "/usr/lib/lib"; *c; c++) file[n++] = *c;
            for (const char *c = path + 9; *c && *c != '/'; c++) { if (n == 4000) return 0; file[n++] = *c; }
            for (const char *c = ".so."; *c; c++) file[n++] = *c;
            file[n++] = *numbers;
            file[n] = 0;
            size[i] = call(89 /* readlink */, (long)file, (long)name[i], sizeof name[i]);
        }
        if (size[0] <= 0 || size[0] != size[1]) continue;
        long k = 0;
        while (k < size[0] && name[0][k] == name[1][k]) k++;
        if (k == size[0]) return 1;
    }
    return 0;
}
/* The ARM program without the variables meant for the x86 one. */
static const char *native(const char *path, char *const *args, const char **out) {
    static const char *const without[] = {"/usr/bin/env", "-u", "Malloc", "-u", "JSC_useJIT", "-u", "GIO_MODULE_DIR",
                                          "-u", "GTK_PATH", "-u", "GST_PLUGIN_SYSTEM_PATH_1_0"};
    int n = 0;
    for (; n < (int)(sizeof without / sizeof *without); n++) out[n] = without[n];
    out[n++] = path;
    for (int i = 1; args && args[0] && args[i]; i++) {
        if (n == MOST - 1) return 0;
        out[n++] = args[i];
    }
    out[n] = 0;
    return out[0];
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

/* What runs a file: 1 the ARM system, 0 box64 or unknown. */
static int arm_file(const char *path, int depth) {
    long file = call(2, (long)path, 02000000, 0);
    if (file < 0) return 0;
    char b[256];
    long n = call(0, file, (long)b, sizeof b - 1);
    call(3, file, 0, 0);
    if (n > 20 && b[0] == 0x7f && b[1] == 'E' && b[2] == 'L' && b[3] == 'F') return (unsigned char)b[18] == 183 && !b[19];
    if (n < 4 || b[0] != '#' || b[1] != '!' || depth) return 0;
    b[n] = 0;
    char *start = b + 2;
    while (*start == ' ' || *start == '\t') start++;
    char *end = start;
    while (*end && *end != ' ' && *end != '\t' && *end != '\n') end++;
    *end = 0;
    return arm_file(start, 1);
}
/* The same for a command, searched in PATH when it has no slash. */
static int arm(const char *path) {
    for (const char *c = path; *c; c++) if (*c == '/') return arm_file(path, 0);
    const char *folder = getenv("PATH");
    while (folder && *folder) {
        char b[4096];
        int n = 0;
        while (*folder && *folder != ':' && n < 3000) b[n++] = *folder++;
        while (*folder && *folder != ':') folder++;
        if (*folder) folder++;
        b[n++] = '/';
        for (const char *c = path; *c && n < 4095; c++) b[n++] = *c;
        b[n] = 0;
        if (call(21, (long)b, 1, 0) == 0) return arm_file(b, 0);
    }
    return 0;
}
/* An ARM program goes through "env", which drops the two variables. Not a copy
   of the environment without them: box64 replaces the one of the program, when
   it recognises its address, with an up-to-date one. */
static const char *through_env(const char *path, char *const *args, const char **out) {
    const char *root = getenv("ARMISTIZIO_ROOT"), *home = getenv("PYTHONHOME"), *types = getenv("GI_TYPELIB_PATH");
    if (!path || !root || !*root || !((home && starts(home, root)) || (types && starts(types, root))) || !arm(path)) return 0;
    for (const char *c = path; *c; c++) if (*c == '=') return 0;  /* "env" would take it for a variable */
    int n = 0;
    out[n++] = "/usr/bin/env";
    if (home && starts(home, root)) { out[n++] = "-u"; out[n++] = "PYTHONHOME"; }
    if (types && starts(types, root)) { out[n++] = "-u"; out[n++] = "GI_TYPELIB_PATH"; }
    out[n++] = path;
    for (int i = 1; args && args[0] && args[i]; i++) {
        if (n == MOST - 1) return 0;
        out[n++] = args[i];
    }
    out[n] = 0;
    return out[0];
}

#define EXEC(name, parameters, extra) \
int name parameters { \
    static int (*next) parameters; \
    if (!next) next = (int (*) parameters)dlsym(NEXT, #name); \
    char moved[4096]; \
    const char *changed[MOST], *kept[MOST], *command; \
    if (path && same_webkit(path)) command = native(path, args, changed); \
    else { path = helper(path, moved); command = instead(path, args, changed); } \
    if (command) { path = command; args = (char *const *)changed; } \
    if ((command = through_env(path, args, kept))) { path = command; args = (char *const *)kept; } \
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
