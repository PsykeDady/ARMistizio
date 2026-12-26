/* SPDX-License-Identifier: GPL-3.0-or-later */
/* box64 takes the first argument, the Display, for a callback and passes
   libX11 a wrong pointer: GTK 3 crashes as soon as it uses this (menus). Same
   code as libX11's; the offset is part of its ABI (compiled into GTK too). */
struct async { struct async *next; void *handler; void *data; };
#define ASYNC_HANDLERS 0x958

void _XDeqAsyncHandler(void *display, struct async *handler) {
    struct async **p = (struct async **)((char *)display + ASYNC_HANDLERS);
    while (*p && *p != handler) p = &(*p)->next;
    if (*p) *p = handler->next;
}
