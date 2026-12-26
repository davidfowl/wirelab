#include <Python.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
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

// A single descriptor per call refers to the calling thread. Read each
// snapshot from offset zero. Require three complete decimal columns.
static int wait_ns(int fd, int64_t *out) {
    char buf[96];
    ssize_t n;
    do {
        n = pread(fd, buf, sizeof(buf), 0);
    } while (n < 0 && errno == EINTR);
    if (n < 0)
        return errno;
    if (n == 0 || buf[n - 1] != '\n')
        return EIO;
    ssize_t i = 0;
    for (int field = 0; field < 3; ++field) {
        int64_t value = 0;
        if (i >= n || buf[i] < '0' || buf[i] > '9')
            return EIO;
        while (i < n && buf[i] >= '0' && buf[i] <= '9') {
            int digit = buf[i++] - '0';
            if (value > (INT64_MAX - digit) / 10)
                return EOVERFLOW;
            value = value * 10 + digit;
        }
        if (i >= n || buf[i++] != (field == 2 ? '\n' : ' '))
            return EIO;
        if (field == 1)
            *out = value;
        if (field == 2 && !value)
            return ENODATA;  // A thread returning from sleep has switched.
    }
    return i == n ? 0 : EIO;
}

// Called through PyDLL with the GIL. Always reattach before returning to Python.
int measure_pause(int64_t times[8]) {
    int fd = open("/proc/thread-self/schedstat", O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return errno;
    int64_t start = 0, end = 0;
    PyThreadState *state = PyEval_SaveThread();
    int error = pause_until_wake(times);
    if (!error)
        error = sample(CLOCK_MONOTONIC, &times[3]);
    if (!error)
        error = sample(CLOCK_THREAD_CPUTIME_ID, &start);
    if (!error)
        error = wait_ns(fd, &times[6]);
    PyEval_RestoreThread(state);
    if (!error)
        error = wait_ns(fd, &times[7]);
    if (!error)
        error = sample(CLOCK_THREAD_CPUTIME_ID, &end);
    if (!error)
        error = sample(CLOCK_MONOTONIC, &times[4]);
    if (!error)
        times[5] = end - start;
    if (close(fd) != 0 && !error)
        error = errno;
    return error;
}
