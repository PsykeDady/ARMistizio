/* SPDX-License-Identifier: GPL-3.0-or-later */
/* x86-64 replacements for libc functions that box64 0.4.4 lacks or handles
   wrongly. Loaded before every program (BOX64_LD_PRELOAD). */
typedef __SIZE_TYPE__ size_t;
extern void *malloc(size_t);
extern void free(void *);
extern int pthread_key_create(unsigned *, void (*)(void *));
extern int pthread_key_delete(unsigned);
extern void *pthread_getspecific(unsigned);
extern int pthread_setspecific(unsigned, const void *);

/* C23 sized deallocation: missing. */
void free_sized(void *p, size_t n) { (void)n; free(p); }
void free_aligned_sized(void *p, size_t a, size_t n) { (void)a; (void)n; free(p); }

/* Destructors of thread-local objects. box64 keeps them in one list shared by
   all threads, without a lock (memory corruption), and does not run them when
   the thread ends. Here: one list per thread, run at its end, last first. As
   with any pthread key, those of the main thread do not run at exit. */
struct item { void (*run)(void *); void *object; struct item *next; };
static int key = -1;

static void run_all(void *list) {
    struct item *i = list;
    while (i) {
        /* A destructor may register others: they go first. */
        pthread_setspecific(key, i->next);
        i->run(i->object);
        free(i);
        i = pthread_getspecific(key);
    }
}

int __cxa_thread_atexit_impl(void (*run)(void *), void *object, void *dso) {
    (void)dso;
    int k = __atomic_load_n(&key, __ATOMIC_ACQUIRE);
    if (k < 0) {
        unsigned made;
        if (pthread_key_create(&made, run_all)) return -1;
        if (__atomic_compare_exchange_n(&key, &k, (int)made, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE))
            k = (int)made;
        else
            pthread_key_delete(made); /* another thread was first: k is its key */
    }
    struct item *i = malloc(sizeof *i);
    if (!i) return -1;
    i->run = run;
    i->object = object;
    i->next = pthread_getspecific(k);
    return pthread_setspecific(k, i);
}
