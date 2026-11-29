#include "optipng.h"
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static void quiet(const char *fmt, ...) { (void)fmt; }
static void control(int code) { (void)code; }
static void progress(unsigned long a, unsigned long b) { (void)a; (void)b; }
static void panic_handler(const char *msg) { fprintf(stderr, "%s\n", msg); abort(); }

long long encode_native(const char *preset, const char *source, const char *dest) {
    struct opng_options options = {0};
    struct opng_ui ui = {quiet, control, progress, panic_handler};
    options.optim_level = atoi(preset);
    options.out_name = dest;
    options.force = options.clobber = 1;
    options.interlace = 0;
    if (opng_initialize(&options, &ui)) return -1;
    uint64_t start = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW);
    int status = opng_optimize(source);
    uint64_t duration = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) - start;
    if (opng_finalize() || status) return -1;
    return (long long)duration;
}
