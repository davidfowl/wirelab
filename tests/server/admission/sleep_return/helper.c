#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <stdint.h>
#include <time.h>

#define NS 1000000000LL
#define PAUSE_NS 30000000LL
#define HOLD_NS 120000000LL

static int sample(int64_t *ns) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return errno;
    *ns = ts.tv_sec * NS + ts.tv_nsec;
    return 0;
}

static int sleep_until(int64_t ns) {
    const struct timespec target = { .tv_sec = ns / NS, .tv_nsec = ns % NS };
    int error;
    do {
        // clock_nanosleep returns an error number directly. Keep the same
        // absolute deadline across interruptions.
        error = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &target, NULL);
    } while (error == EINTR);
    return error;
}

static int hold(void) {
    int64_t start = 0;
    int error = sample(&start);
    return error ? error : sleep_until(start + HOLD_NS);
}

// All state belongs to this invocation. The normal caller always passes 0.
// Controls deliberately separate the sample from the syscall or return to Python.
int measure_pause(int64_t times[3], int control) {
    if (control < 0 || control > 2)
        return EINVAL;
    int error = sample(&times[0]);
    if (error)
        return error;
    times[1] = times[0] + PAUSE_NS;
    error = sleep_until(times[1]);
    if (error)
        return error;
    if (control == 1 && (error = hold()) != 0)
        return error;
    error = sample(&times[2]);
    if (error)
        return error;
    return control == 2 ? hold() : 0;
}
