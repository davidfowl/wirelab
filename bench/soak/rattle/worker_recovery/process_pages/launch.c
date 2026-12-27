/* Run only the requested listener with Linux THP disabled or inherited. */
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>
#include <unistd.h>

int main(int argc, char *argv[])
{
    if (argc < 3 || (strcmp(argv[1], "inherit") && strcmp(argv[1], "disable")))
        return 2;
    int disable = !strcmp(argv[1], "disable");
    if (prctl(PR_GET_THP_DISABLE, 0L, 0L, 0L, 0L) != 0) {
        fputs("expected THP eligibility at launch\n", stderr);
        return 3;
    }
    if (disable && prctl(PR_SET_THP_DISABLE, 1L, 0L, 0L, 0L) != 0) {
        perror("PR_SET_THP_DISABLE");
        return 4;
    }
    if (prctl(PR_GET_THP_DISABLE, 0L, 0L, 0L, 0L) != disable)
        return 5;
    execv(argv[2], argv + 2);
    perror("execv");
    return 6;
}
