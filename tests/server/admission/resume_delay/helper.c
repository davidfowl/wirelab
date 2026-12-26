#include <Python.h>
#include <errno.h>
#include <stdint.h>
#include <time.h>

#define NS 1000000000LL
#define PAUSE_NS 30000000LL

static int sample(clockid_t clock, int64_t *ns) {
    struct timespec ts;
    if (clock_gettime(clock, &ts) != 0)
        return errno;
    *ns = ts.tv_sec * NS + ts.tv_nsec;
    return 0;
}

static int pause_until_wake(int64_t *times) {
    int error = sample(CLOCK_MONOTONIC, &times[0]);
    if (error)
        return error;
    times[1] = times[0] + PAUSE_NS;
    const struct timespec deadline = { .tv_sec = times[1] / NS, .tv_nsec = times[1] % NS };
    do {
        error = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &deadline, NULL);
    } while (error == EINTR);
    if (error)
        return error;
    return sample(CLOCK_MONOTONIC, &times[2]);
}

// Called through PyDLL with the GIL. Always reattach before returning to Python.
int measure_pause(int64_t times[6]) {
    int64_t start = 0, end = 0;
    PyThreadState *state = PyEval_SaveThread();
    int error = pause_until_wake(times);
    if (!error)
        error = sample(CLOCK_MONOTONIC, &times[3]);
    if (!error)
        error = sample(CLOCK_THREAD_CPUTIME_ID, &start);
    PyEval_RestoreThread(state);
    if (!error)
        error = sample(CLOCK_THREAD_CPUTIME_ID, &end);
    if (!error)
        error = sample(CLOCK_MONOTONIC, &times[4]);
    if (!error)
        times[5] = end - start;
    return error;
}
