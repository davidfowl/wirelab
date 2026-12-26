# C# line reader under controlled input splits

Use a Linux x64 host with .NET 11 and Python 3.10 or newer. From the repository
root, set `before` to a checkout of `004050a` and `after` to the checkout being
tested. Use a fresh scratch directory. Pick a CPU available to the process.

```sh
source env.sh
python bench/representations/segments/reader/run.py \
    "$before" "$after" "$(mktemp -d)" /tmp/reader.csv --cpu 1
```

[inline.csv](inline.csv) compares the original reader with `Wire.cs` blob
`8834361` on CPU 2. It keeps the bulk copy in the async method.
[results.csv](results.csv) compares the same baseline with `ba6e101` on
CPU 1. That version returns an already-buffered line synchronously.
[repeat.csv](repeat.csv) reuses the same binaries on CPU 2.
Compare each candidate with its paired control on the same CPU.

To summarize a recording from this directory, run

```sh
python -c 'from run import report; report("results.csv")'
```

The report requires exactly six alternating rounds, both builds in each
round and all seven workloads with the documented counts and read patterns.

The driver builds each production `Http11.csproj` in Release. A fresh process
loads one assembly and binds a delegate to `Wire.ReadLineBytes` before timing.
Each of six pairs alternates which build runs first. Tiered compilation is
disabled to avoid changing code tiers mid-sample. The stream completes reads
synchronously so thread CPU time includes checking and copying the bytes,
without network latency or scheduling a continuation.

Each operation consumes a 4-byte or 4,096-byte line followed by `Y: next`.
The final read of the first line includes the full second line. We check both
borrowed byte sequences before the next read, and the refill count per batch.
One case delivers a complete pair. Others split the first line in half, into
64-byte segments, between CR and LF or at every byte through LF. The last
64-byte segment includes the terminator and suffix.

Each case uses a separate connection, warmed with one eighth as many operations
as the measured batch. `pairs` counts measured operations. The CSV records
batch totals for thread CPU (Linux `CLOCK_THREAD_CPUTIME_ID`), wall time and
managed allocations on the executing thread. The report divides each by
`pairs` and gives the median of the six within-pair timing changes. Compare
the controls too. CPU frequency and competing work can vary on a shared host.

`input_bytes` and `split_bytes` record actual rented array lengths after
warmup, confirmed again after timing. They count pooled payload capacity held
by the connection until disposal. They exclude array headers and idle capacity
in the shared pool. This component cannot establish socket throughput or
memory use for suspended reads.
