"""Compare the common routes, including a fixed-length echo."""
from bench.representations.once import run
from bench.representations.paths.run import workload as paths


def workload():
    paths()
    run.CASES["fixed"] = b"X-Trace: one\r\nx-trace: two\r\nContent-Length: 3\r\n"


if __name__ == "__main__":
    workload()
    run.main()
