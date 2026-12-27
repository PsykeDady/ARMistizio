/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Programs that load libX11 while running and give up if one function is
   missing (Rust's x11-dl, used by winit: egui, iced, Slint...). box64 0.4.4
   lacks some old functions of libX11 and libXcursor that those programs never
   call: here they exist. XGetPixel, XPutPixel and XSubImage really work, the
   others return 0 (failure). */
#define NEXT ((void *)-1L)
extern void *dlvsym(void *, const char *, const char *);

/* The functions an XImage carries, at their place in Xlib.h. */
#define METHOD(type, image, offset) (*(type *)((char *)(image) + (offset)))
typedef unsigned long (*getter)(void *, int, int);
typedef int (*putter)(void *, int, int, unsigned long);
typedef void *(*cutter)(void *, int, int, unsigned, unsigned);
static unsigned long get_pixel(void *i, int x, int y) { return METHOD(getter, i, 104)(i, x, y); }
static int put_pixel(void *i, int x, int y, unsigned long p) { return METHOD(putter, i, 112)(i, x, y, p); }
static void *sub_image(void *i, int x, int y, unsigned w, unsigned h) { return METHOD(cutter, i, 120)(i, x, y, w, h); }
static long nothing(void) { return 0; }

static int same(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}
static int starts(const char *text, const char *with) {
    while (*with) if (*text++ != *with++) return 0;
    return 1;
}

typedef void *(*lookup)(void *, const char *);
void *dlsym(void *library, const char *name) {
    static lookup next;
    if (!next) next = (lookup)dlvsym(NEXT, "dlsym", "GLIBC_2.2.5");
    /* RTLD_NEXT depends on who calls: leave the caller's address in place. */
    if (library == NEXT || !name || name[0] != 'X') __attribute__((musttail)) return next(library, name);
    void *found = next(library, name);
    if (found) return found;
    if (same(name, "XGetPixel")) return (void *)get_pixel;
    if (same(name, "XPutPixel")) return (void *)put_pixel;
    if (same(name, "XSubImage")) return (void *)sub_image;
    if (starts(name, "Xcms") || starts(name, "XESet") || same(name, "XEHeadOfExtensionList")
        || same(name, "XkbSetAtomFuncs") || same(name, "XrmEnumerateDatabase")
        || same(name, "XcursorImageHash") || same(name, "XcursorNoticePutBitmap"))
        return (void *)nothing;
    return found;
}
