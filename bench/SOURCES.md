# Cost of a client upload

How much CPU and resident memory does a fresh client use to produce a single request? The [driver](sources.py) starts the public library test adapter and checks the exact request head on loopback. It samples RSS and starts the client process CPU clock just before sending 100 Continue. After reading and checking the entire body, including framing, it samples CPU and memory again. Only then does it return a two-byte response and check the application result.

Each row reports the median of five fresh processes per client, with client order rotated. Each cell gives **CPU milliseconds** and **RSS in MiB before → after**. [All 60 observations](sources.csv) include the process high-water mark at the second sample.

| Body | Framing | .NET 11 | Blood | Native Rattle |
|---|---|---:|---:|---:|
| 64 KiB | Fixed | 32.04 · 29.62 → 31.09 | 2.02 · 1.35 → 1.74 | 0.19 · 1.05 → 1.08 |
| 64 KiB | Chunked | 40.19 · 29.52 → 30.99 | 1.71 · 1.35 → 1.74 | 0.16 · 1.05 → 1.07 |
| 4 MiB | Fixed | 65.05 · 29.55 → 31.00 | 15.82 · 1.36 → 1.75 | 11.32 · 1.05 → 1.07 |
| 4 MiB | Chunked | 79.51 · 29.65 → 31.04 | 21.99 · 1.35 → 1.74 | 15.71 · 1.05 → 1.07 |

Going from 64 KiB to 4 MiB changed the final median RSS by less than 0.1 MiB for each client under each framing choice. Two samples can miss temporary allocations. RSS includes the runtime and shared pages. The process clock includes all client threads, pattern generation, startup work still in progress and any JIT compilation. The Python peer takes time to check bytes and can affect socket scheduling. These numbers cannot establish throughput, a memory bound or which implementation is fastest under sustained load.

## Replay

Build the [three test adapters](../tests/library#client-and-server-pairs) on Linux. Each source generates at most 4,093 bytes per callback. The upload budget equals the payload size, so chunked sends exercise the [EOF probe](../spec/UPLOAD-SOURCE.md).

```sh
source env.sh
python -m bench.sources --trials 5 > /tmp/sources.csv
```

This run used a four-CPU quota and a 16 GiB memory limit, .NET SDK 11.0.101 Release, Blood 0.0.19 and the [native Rattle build](../evidence/NATIVE.md). The driver prints executable SHA-256 hashes to stderr and checks that the Rattle program matches its verdict.

```text
b8100ef86fa4ea7b6b165fa576f2fcbe094b19c353d1d4e9144b1e5c7b2fd6c0 tests/library/csharp/bin/Release/net11.0/Checks.dll
ca50dbdec3f5b7102b35048368e4f994fddc2583df0d9a0bbf3639de411f23c6 tests/library/blood/checks
456d8e0cad10da1b33bd7aed8c5da2cbdb81634cb78898f9e4888276b4d7dcf9 src/rattle/bazel-bin/handler_checks
09f0d34b178de7aa9ea2a5f90ccf67f0de51a9b88c1b9a36617f918e0c4dde77 tests/library/csharp/bin/Release/net11.0/Http11.dll
```
