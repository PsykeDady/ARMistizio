/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Chromium draws its windows with the emulated processor: a full screen of a
   dense display is too many pixels for a video. While one of its windows is
   full screen, this tells it that the display has a lower scale: it draws
   fewer pixels and the desktop enlarges them with the GPU. Other windows keep
   the real scale.

   Chromium has its own copy of libwayland, so this reads the messages of the
   connection, and adds events wp_fractional_scale_v1.preferred_scale.
   ARMISTIZIO_FULLSCREEN_SCALE: the scale, in 120ths; without it nothing is done. */
typedef __SIZE_TYPE__ size_t;
typedef __PTRDIFF_TYPE__ ssize_t;
typedef unsigned int u32;
extern void *memcpy(void *, const void *, size_t);
extern int memcmp(const void *, const void *, size_t);
extern char *getenv(const char *);
extern void *dlsym(void *, const char *);
#define NEXT ((void *)-1L)
#define COUNT(a) (sizeof(a) / sizeof *(a))

struct part { unsigned char *data; size_t size; };
struct message { void *name; u32 name_size; struct part *parts; size_t count; void *control; size_t control_size; int flags; };
typedef ssize_t (*transfer)(int, struct message *, int);

struct stream { unsigned char data[4096]; u32 have; };  /* a message not yet complete */
struct window { u32 surface, fraction, shell, top, real; int full, lowered; };
static struct connection {
    int fd, used;
    u32 fractions[4], shells[4];  /* the managers bound */
    struct stream in, out;
    struct window windows[64];
} connections[4];

static int busy;
static void lock(void) { while (__atomic_exchange_n(&busy, 1, __ATOMIC_ACQUIRE)) ; }
static void unlock(void) { __atomic_store_n(&busy, 0, __ATOMIC_RELEASE); }

static u32 wanted(void) {
    static int value = -1;
    if (value < 0) {
        int n = 0;
        const char *s = getenv("ARMISTIZIO_FULLSCREEN_SCALE");
        while (s && *s >= '0' && *s <= '9' && n < 10000) n = n * 10 + *s++ - '0';
        value = n;
    }
    return (u32)value;
}

static struct connection *find(int fd) {
    for (size_t i = 0; i < COUNT(connections); i++)
        if (connections[i].used && connections[i].fd == fd) return &connections[i];
    return 0;
}

static struct window *window_of(struct connection *c, size_t field, u32 id) {
    if (id)
        for (size_t i = 0; i < COUNT(c->windows); i++)
            if (*(u32 *)((char *)&c->windows[i] + field) == id) return &c->windows[i];
    return 0;
}
#define WINDOW(field, id) window_of(c, __builtin_offsetof(struct window, field), id)

static struct window *of_surface(struct connection *c, u32 surface) {
    struct window *w = WINDOW(surface, surface);
    if (w) return w;
    for (size_t i = 0; i < COUNT(c->windows); i++) {
        w = &c->windows[i];
        if (!w->fraction && !w->top && !w->shell) {
            *w = (struct window){.surface = surface};
            return w;
        }
    }
    return 0;
}

static int has(const u32 *list, u32 id) {
    for (int i = 0; i < 4; i++) if (id && list[i] == id) return 1;
    return 0;
}
static void add(u32 *list, u32 id) {
    for (int i = 3; i > 0; i--) list[i] = list[i - 1];
    list[0] = id;
}

/* What the program asks for: m[0] object, op, then the arguments. */
static void request(struct connection *c, const u32 *m, u32 op, u32 words) {
    static const char fraction[] = "wp_fractional_scale_manager_v1", shell[] = "xdg_wm_base";
    struct window *w;
    if (op == 0 && words >= 8 && m[3] == sizeof fraction && words == 6 + (sizeof fraction + 3) / 4
        && !memcmp(m + 4, fraction, sizeof fraction)) add(c->fractions, m[words - 1]);
    else if (op == 0 && words == 6 + (sizeof shell + 3) / 4 && m[3] == sizeof shell
             && !memcmp(m + 4, shell, sizeof shell)) add(c->shells, m[words - 1]);
    else if (op == 1 && words == 4 && has(c->fractions, m[0])) {
        if ((w = of_surface(c, m[3]))) w->fraction = m[2], w->real = 0, w->lowered = 0;
    } else if (op == 2 && words == 4 && has(c->shells, m[0])) {
        if ((w = of_surface(c, m[3]))) w->shell = m[2], w->top = 0, w->full = 0;
    } else if (op == 1 && words == 3 && (w = WINDOW(shell, m[0]))) w->top = m[2], w->full = 0;
    else if (op == 0 && words == 2) {  /* destroy */
        if ((w = WINDOW(fraction, m[0]))) w->fraction = 0;
        else if ((w = WINDOW(top, m[0]))) w->top = 0, w->full = 0;
        else if ((w = WINDOW(shell, m[0]))) w->shell = 0;
    }
}

static void event(struct connection *c, const u32 *m, u32 op, u32 words) {
    struct window *w;
    if (op) return;
    if (words == 3 && (w = WINDOW(fraction, m[0]))) w->real = m[2], w->lowered = 0;
    else if (words >= 5 && (w = WINDOW(top, m[0]))) {  /* configure: width, height, states */
        w->full = 0;
        for (u32 i = 0; i < m[4] / 4 && 5 + i < words; i++) if (m[5 + i] == 2) w->full = 1;
    }
}

/* Take some bytes of a stream; 0 when they are not of Wayland. */
static int feed(struct connection *c, struct stream *s, const unsigned char *data, size_t size,
                void (*handle)(struct connection *, const u32 *, u32, u32)) {
    while (size) {
        u32 head[2], need = 8;
        if (s->have >= 8) {
            memcpy(head, s->data, 8);
            need = head[1] >> 16;
            if (need < 8 || need % 4 || need > sizeof s->data) return 0;
        }
        if (s->have < need) {
            size_t n = need - s->have < size ? need - s->have : size;
            memcpy(s->data + s->have, data, n);
            s->have += (u32)n, data += n, size -= n;
        }
        if (s->have < 8) return 1;
        memcpy(head, s->data, 8);
        need = head[1] >> 16;
        if (need < 8 || need % 4 || need > sizeof s->data) return 0;
        if (s->have == need) {
            handle(c, (const u32 *)(void *)s->data, head[1] & 0xffff, need / 4);
            s->have = 0;
        }
    }
    return 1;
}

static int feed_parts(struct connection *c, struct stream *s, const struct message *m, size_t size,
                      void (*handle)(struct connection *, const u32 *, u32, u32)) {
    for (size_t i = 0; i < m->count && size; i++) {
        size_t n = m->parts[i].size < size ? m->parts[i].size : size;
        if (!feed(c, s, m->parts[i].data, n, handle)) return 0;
        size -= n;
    }
    return 1;
}

ssize_t sendmsg(int fd, const struct message *m, int flags) {
    static transfer next;
    static const u32 registry[2] = {1, 12 << 16 | 1};  /* how every connection begins */
    if (!next) next = (transfer)dlsym(NEXT, "sendmsg");
    if (!wanted()) return next(fd, (struct message *)m, flags);
    int first = m && m->count && m->parts[0].size >= 12 && !memcmp(m->parts[0].data, registry, 8);
    if (!first && !find(fd)) return next(fd, (struct message *)m, flags);
    lock();  /* also while sending: the answer must not be read before */
    struct connection *c = find(fd);
    for (size_t i = 0; !c && first && i < COUNT(connections); i++)
        if (!connections[i].used) {
            c = &connections[i];
            *c = (struct connection){.fd = fd, .used = 1};
        }
    ssize_t sent = next(fd, (struct message *)m, flags);
    if (c && sent > 0 && !feed_parts(c, &c->out, m, (size_t)sent, request)) c->used = 0;
    unlock();
    return sent;
}

ssize_t recvmsg(int fd, struct message *m, int flags) {
    static transfer next;
    if (!next) next = (transfer)dlsym(NEXT, "recvmsg");
    ssize_t got = next(fd, m, flags);
    if (got <= 0 || flags & 2 /* MSG_PEEK */ || !wanted() || !find(fd)) return got;
    lock();
    struct connection *c = find(fd);
    if (c && !feed_parts(c, &c->in, m, (size_t)got, event)) c->used = 0;
    else if (c && !c->in.have) {  /* between two messages: here one can be added */
        size_t room = 0;
        for (size_t i = 0; i < m->count; i++) room += m->parts[i].size;
        for (size_t i = 0; i < COUNT(c->windows); i++) {
            struct window *w = &c->windows[i];
            int low = w->full && w->real > wanted();
            if (!w->fraction || !w->real || low == w->lowered || room - (size_t)got < 12) continue;
            u32 text[3] = {w->fraction, 12 << 16, low ? wanted() : w->real};
            size_t at = (size_t)got, part = 0;
            for (size_t k = 0; k < sizeof text; k++, at++) {
                size_t before = 0;
                for (part = 0; at - before >= m->parts[part].size; part++) before += m->parts[part].size;
                m->parts[part].data[at - before] = ((unsigned char *)text)[k];
            }
            got += sizeof text;
            w->lowered = low;
        }
    }
    unlock();
    return got;
}
