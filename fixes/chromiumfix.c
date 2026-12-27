/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Chromium brings its own malloc and free, and its free aborts on memory it
   did not allocate. box64 runs the native libc for these functions, so what
   they return comes from the native malloc. Here they use the program's.
   Not covered: scandirat. */
typedef __SIZE_TYPE__ size_t;
typedef __PTRDIFF_TYPE__ ssize_t;
typedef __builtin_va_list va_list;
extern void *malloc(size_t);
extern void *realloc(void *, size_t);
extern void free(void *);
extern size_t strlen(const char *);
extern size_t strnlen(const char *, size_t);
extern void *memcpy(void *, const void *, size_t);
extern int vsnprintf(char *, size_t, const char *, va_list);
extern int fgetc(void *);
extern void *dlsym(void *, const char *);
#define NEXT ((void *)-1L)

static char *copy(const char *s, size_t n) {
    char *p = malloc(n + 1);
    if (p) { memcpy(p, s, n); p[n] = 0; }
    return p;
}
char *strdup(const char *s) { return copy(s, strlen(s)); }
char *__strdup(const char *s) { return copy(s, strlen(s)); }
char *strndup(const char *s, size_t n) { return copy(s, strnlen(s, n)); }
char *__strndup(const char *s, size_t n) { return copy(s, strnlen(s, n)); }

void *reallocarray(void *p, size_t count, size_t size) {
    size_t total;
    return __builtin_mul_overflow(count, size, &total) ? 0 : realloc(p, total);
}
__WCHAR_TYPE__ *wcsdup(const __WCHAR_TYPE__ *s) {
    size_t n = 0;
    while (s[n]) n++;
    return (__WCHAR_TYPE__ *)copy((const char *)s, (n + 1) * sizeof *s);
}

int vasprintf(char **out, const char *format, va_list args) {
    va_list again;
    __builtin_va_copy(again, args);
    int n = vsnprintf(0, 0, format, again);
    __builtin_va_end(again);
    *out = n < 0 ? 0 : malloc((size_t)n + 1);
    return *out ? vsnprintf(*out, (size_t)n + 1, format, args) : -1;
}
int __vasprintf_chk(char **out, int flag, const char *format, va_list args) {
    (void)flag;
    return vasprintf(out, format, args);
}
int asprintf(char **out, const char *format, ...) {
    va_list args;
    __builtin_va_start(args, format);
    int n = vasprintf(out, format, args);
    __builtin_va_end(args);
    return n;
}
int __asprintf_chk(char **out, int flag, const char *format, ...) {
    (void)flag;
    va_list args;
    __builtin_va_start(args, format);
    int n = vasprintf(out, format, args);
    __builtin_va_end(args);
    return n;
}

ssize_t getdelim(char **line, size_t *size, int end, void *file) {
    size_t n = 0;
    int c;
    if (!*line) *size = 0;
    while ((c = fgetc(file)) >= 0) {
        if (n + 2 > *size) {
            size_t bigger = *size < 64 ? 128 : *size * 2;
            char *p = realloc(*line, bigger);
            if (!p) return -1;
            *line = p;
            *size = bigger;
        }
        (*line)[n++] = (char)c;
        if (c == end) break;
    }
    if (!n) return -1;
    (*line)[n] = 0;
    return (ssize_t)n;
}
ssize_t __getdelim(char **line, size_t *size, int end, void *file) { return getdelim(line, size, end, file); }
ssize_t getline(char **line, size_t *size, void *file) { return getdelim(line, size, '\n', file); }

char *realpath(const char *path, char *out) {
    static char *(*next)(const char *, char *);
    char b[4096];
    if (!next) next = (char *(*)(const char *, char *))dlsym(NEXT, "realpath");
    if (out) return next(path, out);
    return next(path, b) ? copy(b, strlen(b)) : 0;
}
char *getcwd(char *out, size_t size) {
    static char *(*next)(char *, size_t);
    char b[4096];
    if (!next) next = (char *(*)(char *, size_t))dlsym(NEXT, "getcwd");
    if (out) return next(out, size);
    return next(b, sizeof b) ? copy(b, strlen(b)) : 0;
}
char *get_current_dir_name(void) { return getcwd(0, 0); }
char *canonicalize_file_name(const char *path) { return realpath(path, 0); }

/* struct dirent on x86-64, the same for scandir and scandir64. */
struct entry { unsigned long inode; long offset; unsigned short length; unsigned char type; char name[]; };
extern void *opendir(const char *);
extern struct entry *readdir64(void *);
extern int closedir(void *);
extern void qsort(void *, size_t, size_t, int (*)(const void *, const void *));

int scandir64(const char *path, struct entry ***out, int (*keep)(const struct entry *),
              int (*compare)(const void *, const void *)) {
    struct entry **list = 0, *e;
    size_t n = 0, room = 0;
    void *dir = opendir(path);
    if (!dir) return -1;
    while ((e = readdir64(dir))) {
        if (keep && !keep(e)) continue;
        if (n == room) {
            struct entry **p = realloc(list, (room = room ? room * 2 : 32) * sizeof *list);
            if (!p) goto failed;
            list = p;
        }
        if (!(list[n] = malloc(e->length))) goto failed;
        memcpy(list[n++], e, e->length);
    }
    closedir(dir);
    if (compare && n) qsort(list, n, sizeof *list, compare);
    *out = list;
    return (int)n;
failed:
    while (n) free(list[--n]);
    free(list);
    closedir(dir);
    return -1;
}
int scandir(const char *path, struct entry ***out, int (*keep)(const struct entry *),
            int (*compare)(const void *, const void *)) {
    return scandir64(path, out, keep, compare);
}

/* The native libc writes in its own buffer; the program gets a copy when it
   flushes or closes the stream. The native buffer is lost: it cannot be freed
   from here, and these streams are few and small. */
static struct stream { void *file; char **out; size_t *size; char *data; size_t length; } streams[32];
static int stream_lock;
static void lock(void) { while (__atomic_exchange_n(&stream_lock, 1, __ATOMIC_ACQUIRE)) __builtin_ia32_pause(); }
static void unlock(void) { __atomic_store_n(&stream_lock, 0, __ATOMIC_RELEASE); }

void *open_memstream(char **out, size_t *size) {
    static void *(*next)(char **, size_t *);
    if (!next) next = (void *(*)(char **, size_t *))dlsym(NEXT, "open_memstream");
    void *file = 0;
    lock();
    for (int i = 0; i < 32 && !file; i++) {
        struct stream *s = &streams[i];
        if (s->file) continue;
        file = next(&s->data, &s->length);
        if (!file) break;
        s->file = file;
        s->out = out;
        s->size = size;
        *out = 0;
        *size = 0;
    }
    unlock();
    return file;
}
static int finish(int (*next)(void *), void *file, int closing) {
    if (!file) return next(file);
    lock();
    struct stream *s = 0;
    for (int i = 0; i < 32; i++)
        if (streams[i].file == file) s = &streams[i];
    if (!s) {
        unlock();
        return next(file);
    }
    int result = next(file);
    if (*s->out) free(*s->out);
    *s->out = s->data ? copy(s->data, s->length) : 0;
    *s->size = s->length;
    if (closing) s->file = 0;
    unlock();
    return result;
}
int fflush(void *file) {
    static int (*next)(void *);
    if (!next) next = (int (*)(void *))dlsym(NEXT, "fflush");
    return finish(next, file, 0);
}
int fclose(void *file) {
    static int (*next)(void *);
    if (!next) next = (int (*)(void *))dlsym(NEXT, "fclose");
    return finish(next, file, 1);
}

/* box64 0.4.4 crashes when asked for a Vulkan function it does not know and the
   driver has. These are the ones in the Vulkan 1.4.370 headers, or asked for by
   Chromium, that its wrapper lacks: here they are reported as not available. */
static const char *const unknown_to_box64[] = {
    "vkCmdBeginConditionalRendering2EXT", "vkCmdBeginCustomResolveEXT", "vkCmdBeginGpaSampleAMD",
    "vkCmdBeginGpaSessionAMD", "vkCmdBeginPerTileExecutionQCOM", "vkCmdBeginTransformFeedback2EXT",
    "vkCmdBindIndexBuffer3KHR", "vkCmdBindTileMemoryQCOM", "vkCmdBindTransformFeedbackBuffers2EXT",
    "vkCmdBindVertexBuffers3KHR", "vkCmdBuildClusterAccelerationStructureIndirectNV",
    "vkCmdBuildPartitionedAccelerationStructuresNV", "vkCmdConvertCooperativeVectorMatrixEXT",
    "vkCmdCopyGpaSessionResultsAMD", "vkCmdCopyImageToMemoryKHR", "vkCmdCopyMemoryIndirectKHR",
    "vkCmdCopyMemoryKHR", "vkCmdCopyMemoryToImageIndirectKHR", "vkCmdCopyMemoryToImageKHR",
    "vkCmdCopyQueryPoolResultsToMemoryKHR", "vkCmdDecompressMemoryEXT",
    "vkCmdDecompressMemoryIndirectCountEXT", "vkCmdDispatchIndirect2KHR", "vkCmdDispatchTileQCOM",
    "vkCmdDrawIndexedIndirect2KHR", "vkCmdDrawIndexedIndirectCount2KHR", "vkCmdDrawIndirect2KHR",
    "vkCmdDrawIndirectByteCount2EXT", "vkCmdDrawIndirectCount2KHR",
    "vkCmdDrawMeshTasksIndirect2EXT", "vkCmdDrawMeshTasksIndirectCount2EXT", "vkCmdEndGpaSampleAMD",
    "vkCmdEndGpaSessionAMD", "vkCmdEndPerTileExecutionQCOM", "vkCmdEndTransformFeedback2EXT",
    "vkCmdFillMemoryKHR", "vkCmdSetComputeOccupancyPriorityNV", "vkCmdSetDispatchParametersARM",
    "vkCmdSetPrimitiveRestartIndexEXT", "vkCmdUpdateMemoryKHR", "vkCmdWriteMarkerToMemoryAMD",
    "vkConvertCooperativeVectorMatrixEXT", "vkCreateAccelerationStructure2KHR",
    "vkCreateExternalComputeQueueNV", "vkCreateGpaSessionAMD", "vkDestroyExternalComputeQueueNV",
    "vkDestroyGpaSessionAMD", "vkGetClusterAccelerationStructureBuildSizesNV",
    "vkGetCommandBufferInternalHandleNV", "vkGetDeviceFaultDebugInfoKHR",
    "vkGetDeviceFaultReportsKHR", "vkGetDeviceInternalHandleNV", "vkGetExternalComputeQueueDataNV",
    "vkGetGpaDeviceClockInfoAMD", "vkGetGpaSessionResultsAMD", "vkGetGpaSessionStatusAMD",
    "vkGetHostPointerPropertiesEXT", "vkGetLatencyTimingsLegacyNV",
    "vkGetPartitionedAccelerationStructuresBuildSizesNV",
    "vkGetPhysicalDeviceCooperativeMatrixProperties2EXT",
    "vkGetPhysicalDeviceCooperativeVectorPropertiesEXT", "vkGetPhysicalDeviceInternalHandleNV",
    "vkGetQueueInternalHandleNV", "vkGetSleepStatusLegacyNV", "vkLatencySleepLegacyNV",
    "vkQueueNotifyOutOfBandLegacyNV", "vkQueueSetPerfHintQCOM", "vkResetGpaSessionAMD",
    "vkSetGpaDeviceClockModeAMD", "vkSetLatencyMarkerLegacyNV", "vkSetLatencySleepModeLegacyNV",
    "vkShutdownLatencyDeviceLegacyNV",
};
static int same(const char *a, const char *b) {
    while (*a && *a == *b) a++, b++;
    return *a == *b;
}
static int unknown(const char *name) {
    for (size_t i = 0; i < sizeof unknown_to_box64 / sizeof *unknown_to_box64; i++)
        if (same(name, unknown_to_box64[i])) return 1;
    return 0;
}
typedef void *(*lookup)(void *, const char *);
static lookup instance_lookup, device_lookup;

void *vkGetDeviceProcAddr(void *device, const char *name) {
    return !device_lookup || unknown(name) ? 0 : device_lookup(device, name);
}
void *vkGetInstanceProcAddr(void *instance, const char *name) {
    if (!instance_lookup || unknown(name)) return 0;
    if (same(name, "vkGetInstanceProcAddr")) return (void *)vkGetInstanceProcAddr;
    void *found = instance_lookup(instance, name);
    if (found && same(name, "vkGetDeviceProcAddr")) {
        device_lookup = (lookup)found;
        return (void *)vkGetDeviceProcAddr;
    }
    return found;
}

static int starts(const char *s, const char *with) {
    while (*with && *s == *with) s++, with++;
    return !*with;
}
void *dlopen(const char *name, int flags) {
    static void *(*next)(const char *, int);
    if (!next) next = (void *(*)(const char *, int))dlsym(NEXT, "dlopen");
    if (!name) return next(name, flags);
    const char *file = name;
    for (const char *c = name; *c; c++)
        if (*c == '/') file = c + 1;
    /* libpci ends the whole process when there is no PCI bus, as on Android:
       the GPU process could never start. Without libpci it goes on. */
    if (starts(file, "libpci.so")) return 0;
    void *library = next(name, flags);
    if (library && starts(file, "libvulkan.so")) {
        instance_lookup = (lookup)dlsym(library, "vkGetInstanceProcAddr");
        /* This library, already loaded: the program finds the functions above. */
        void *self = instance_lookup ? next("libchromiumfix.so", flags) : 0;
        if (self) return self;
    }
    return library;
}
