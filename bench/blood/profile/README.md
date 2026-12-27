# Where does Blood spend CPU on a reused connection?

**The 64 KiB reply still needs work.** Blood spent more CPU per GET than
four-worker nginx in 8 of 10 pairs and had higher p99 latency in 6.
With 100 open connections and small replies it spent less CPU in all
10 pairs and had lower p99 in 9. These are short loopback measurements.
[Issue #297](https://github.com/davidfowl/wirelab/issues/297) remains open.

## Timings without the profiler

Each entry gives the initial median and the repeat median, five runs
each. Latency columns give medians of per-run percentiles. Rattle is
a **historical native build**. See [build differences](#what-we-measured).

| Reply | Server | CPU µs/GET | Runnable wait µs/GET | p50 µs | p99 µs | GET/s | End PSS KiB |
|---|---|---:|---:|---:|---:|---:|---:|
| 3 B | Blood | 17.34 / 11.84 | 6.99 / 2.04 | 40 / 39 | 835 / 368 | 43,321 / 65,965 | 1,975 / 1,967 |
| 3 B | Rattle | 20.75 / 21.45 | 18.22 / 12.60 | 54 / 51 | 554 / 748 | 45,287 / 40,968 | 1,316 / 1,264 |
| 3 B | nginx ×4 | 17.36 / 28.86 | 1.84 / 4.67 | 55 / 58 | 507 / 1,149 | 47,265 / 30,942 | 8,474 / 8,483 |
| 64 KiB | Blood | 38.68 / 70.47 | 39.71 / 113.65 | 81 / 101 | 1,384 / 2,221 | 23,646 / 13,236 | 2,559 / 2,551 |
| 64 KiB | Rattle | 38.02 / 51.85 | 18.65 / 28.43 | 90 / 110 | 692 / 1,130 | 28,850 / 21,320 | 1,812 / 1,800 |
| 64 KiB | nginx ×4 | 29.09 / 25.22 | 4.50 / 7.76 | 84 / 82 | 1,478 / 790 | 23,914 / 31,127 | 8,490 / 8,483 |
| 100 open | Blood | 14.41 / 12.73 | 4.95 / 2.89 | 32 / 34 | 466 / 440 | 58,932 / 62,611 | 1,979 / 1,967 |
| 100 open | Rattle | 18.18 / 22.05 | 4.50 / 5.82 | 48 / 50 | 733 / 986 | 41,711 / 35,713 | 1,412 / 1,408 |
| 100 open | nginx ×4 | 47.16 / 24.99 | 14.10 / 8.41 | 97 / 67 | 1,751 / 856 | 17,545 / 34,561 | 8,513 / 8,507 |

- **Small reply.** Blood took less CPU than nginx in 9 pairs but its
  median p99 moved from worse to better. Even the same nginx binary
  more than doubled its median p99. This host cannot resolve small wins.
- **64 KiB.** Blood's user/system CPU medians were 14.5/24.0 and
  21.0/49.0 µs per GET. Rattle used 11.0/27.0 and 12.5/39.0.
  nginx used 6.0/23.5 and 6.5/19.5. The combined CPU ranking against
  Rattle reversed by paired ratio (0.90 then 1.46). Against nginx
  the ratio was 1.24 then 2.03. The [older scale run](../../scale/#all-servers)
  shared CPUs with the client and reported lower median Blood CPU than
  nginx here. Keep the original gate and rerun it on a quiet host.
- **100 open.** Blood kept roughly 2 MiB resident. The nginx control's
  CPU dropped nearly in half between series. The direction repeated,
  but the size of the advantage remains uncertain.

## Follow-up experiment

The [Blood store](../../../comparison/boundary/blood/main.blood#L55-L79)
copies the stored value into a response while holding a mutex. The server
can [send the head and body together](../../../src/blood/application.blood#L690-L709).
The pinned [nginx chain](https://github.com/nginx/nginx/blob/52f869bc2629281372a8cf5756881d467afec23b/src/os/unix/ngx_linux_sendfile_chain.c#L160-L206)
sends a file. The [upstream test](https://github.com/nginx/nginx-tests/blob/a4a6bbd1163ea0dc833ef5d22dcbe635c505833b/ssi_delayed.t#L43-L77)
checks completion under a chunk limit. We used the earlier source review
and ran our own verified GETs.

We [compared copies inside and outside a mutex](copy/) with prepared
replies and the mutable store. Only the memory result repeated for large
replies. A mutable store must keep the chosen value alive through
partial writes without holding its lock through socket I/O. The high
runnable delay and synchronization samples justify this comparison.
They cannot identify a particular lock or establish a benefit.

## What we measured

The [first series](windows.jsonl) and [repeat](repeat.jsonl) each use five
shuffled rounds of the same [scale workloads](../../scale/run.py). Every
cell starts a fresh server. Four Go senders check the status, length and
bytes of 40,000 small or 20,000 large GETs after 20,000 or 5,000 warmup
GETs. The 100-open case rotates small GETs through a FIFO. All others
have four open sockets. Timing includes reconnects. Blood and Rattle
default to 100 requests per connection, nginx to 1,000. In the first
small case Blood opened about 400 replacement connections per run,
nginx about 40. This differs from the [200-GET syscall batches](../syscalls/)
that forbid reconnects.

- [Client](build.py) stops after checking and merging samples, before
  sorting and teardown. Latency runs from selecting a socket through
  checking the response. It excludes waiting for a sender and replacing
  the socket. CPU and throughput include replacements. Compare the
  [active wave](../../scale/active/) for client dispatch delay.
- [CPU](clocks.py) sums the process clocks from release to completion,
  including the nginx master and four workers. User and system ticks
  straddle this interval inside an outer CPU bracket. At 100 Hz, allow
  one tick per process per component plus scan skew. Medians of components
  need not add up. Thread `schedstat` gives runnable delay summed across
  matching threads. It excludes blocked I/O and may exceed elapsed time.
  Signed residuals measure CPU outside the matched task sum. Across 90 windows no thread identity change was visible.
  The outer margin stayed under 0.2% of timed CPU. A task that
  starts and exits between scans can escape attribution. PSS divides
  shared memory among processes. Allocation counts remain unknown.
- The first Blood build used just the library and store workspace members.
  Its lint run flagged unused exports. With the full project workspace,
  check and lint passed with advice. The executable digest changed, so
  we kept both series separate. The hosts ran sequentially on a shared
  machine. A difference between series cannot isolate a compiler effect.
- Blood sources are at 0ee516b5. The native Rattle control matches the
  [recorded artifact](../../scale/active/artifacts.sha256) at e31d13b8.
  Nine library files changed since then, including connection scheduling.
  The host lacked space for a fresh verified build. The nginx 1.31.12
  binary matched the same manifest and the build sources matched the
  [pin](../../../comparison/boundary/build-nginx.sh). In the user namespace
  nginx logged that it could not initialize supplementary groups. We
  checked the worker identities and verified all responses.

## Where the profiler interrupted execution

[Separate runs](samples.jsonl), four per cell. Counts are pooled across
rounds, so longer CPU runs have more weight. Each stack contributes to
the [closest recognized operation](stacks.py) from the leaf. Unresolved
frames can inherit a caller's label. For example, the same nginx callback
can have both an event loop and a header parser on the stack while sending.
The send wins. The wait column covers polling paths. These samples cannot
measure sleep duration or assign time inside the kernel.

| Case | Server | Parse | Encode | Send | Receive | Wait | Sync | Store | Other | Total |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 B | Blood | 42 | 27 | 254 | 55 | 137 | 64 | 8 | 105 | 692 |
| 3 B | nginx ×4 | 27 | 45 | 369 | 26 | 68 | 0 | 82 | 76 | 693 |
| 64 KiB | Blood | 22 | 24 | 428 | 42 | 54 | 136 | 72 | 71 | 849 |
| 64 KiB | nginx ×4 | 18 | 24 | 291 | 21 | 96 | 0 | 83 | 77 | 610 |
| 100 open | Blood | 59 | 24 | 277 | 62 | 107 | 90 | 10 | 109 | 738 |
| 100 open | nginx ×4 | 46 | 76 | 724 | 61 | 442 | 0 | 187 | 191 | 1,727 |

Hardware sampling was unavailable. [gperftools](sample.py) requests
500 CPU interrupts per second with a symbol-bearing Blood build whose
text differs from the timed one. Process timers can deliver signals to
a different thread. Native Rattle is static PIE and cannot load this
profiler. There is no Rattle stack attribution here.

The first nginx probe lost a worker when nginx cleared the profiler
settings. Preserving them fixed that. Choosing the busiest worker at
warmup then yielded **zero** samples in one trial. We discarded that
incomplete series and switched to all four workers. Each opens a separate
file before client release. Sequential toggles include small margins.
The master is omitted from stacks. All 60 process counts matched the
profiler logs, including three zeros. We kept only counts and binary
hashes. We also fixed the missing Blood vectored write classification
before the complete run. A test shows that swapping two labels after
aggregation escapes the accounting checks.

## Reproduce

Run the offline checks from the root.

```sh
python -B -m unittest bench.blood.profile.test_clocks bench.blood.profile.test_stacks bench.blood.profile.test_check
python -B -m bench.blood.profile.check
```

Capture used Linux 6.18.64 x86-64, AMD EPYC 9V74, quota four CPUs,
Python 3.12.14, Go 1.27.5, Blood 0.0.19 (5e13f0cd) and Debian
gperftools 2.16-1. Use the [native builds](../../scale/active/#reproduce)
for `rattle` and `nginx`. Set `lib` to libprofiler.so.0 and `pp` to
google-pprof. Reserve cores 0–1 for servers, 2–3 for the client and
4 for control. Serialize runs on a quiet host. This machine permitted
private loopback with `unshare --user --map-root-user --net` before
`python tools/netns.py`.

```sh
source env.sh
job=$(mktemp -d)
python -m bench.blood.profile.build "$job/load"
mkdir -p "$job/mini"
cp --parents src/blood/*.blood comparison/boundary/blood/*.blood "$job/mini"
echo 'Workspace { members: ["src/blood", "comparison/boundary/blood"] }' > "$job/mini/workspace.blood"
(cd "$job/mini/comparison/boundary/blood" && blood check && blood build -o "$job/blood" && blood build --symbols -o "$job/sym")
(cd comparison/boundary/blood && blood check && blood lint && blood build -o "$job/full")
capture_store_profile() {
  python tools/netns.py python -B -m bench.blood.profile.run --nginx "$nginx" --load "$job/load" "$@"
}
capture_store_profile --blood "$job/blood" --rattle "$rattle" > "$job/windows.jsonl"
capture_store_profile --blood "$job/sym" --libprofiler "$lib" --pprof "$pp" > "$job/samples.jsonl"
capture_store_profile --blood "$job/full" --rattle "$rattle" > "$job/repeat.jsonl"
python -m bench.blood.profile.check "$job"
```
