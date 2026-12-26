"""Exercise an exact-path hit and three misses with different storage costs."""
from bench.representations.once import run


def workload():
    run.CASES["many"] = b"X-Trace: abcdefghijklmnop\r\n" * 32
    run.CASES["wide"] = b"X-Trace: " + b"x" * 4096 + b"\r\n"
    run.CASES["echo"] = (b"X-Trace: one\r\nx-trace: two\r\n"
                         b"Transfer-Encoding: chunked\r\nTrailer: X-Note\r\n")


if __name__ == "__main__":
    workload()
    run.main()
