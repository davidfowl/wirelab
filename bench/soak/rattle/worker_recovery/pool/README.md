# Can the server reuse a request body after the handler returns?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Patch](pool.patch) · [Model checks](MODEL.md) · [Raw periods](samples.csv) · [Process results](attempts.csv)

**Keep the patch experimental.** Memory missed on 10 of 12 ordinary
starts and 4 of 12 pool starts. Both pool runs passed on full fixed
uploads, full chunked uploads and mixed traffic. Both missed quiet
growth on tiny chunked uploads with or without a large download.

Across 68 periods the driver counted 107,934 checked successes, 701
refusals and zero traffic errors. Every steady client made progress.
Every quiet sample reported all 32 MiB free, two sockets and 67 threads.
The slowest timed small GET took 533.01 ms. The live command exited 1.

## Which workloads benefited?

Each cell gives the two starts for one build in run order. Pair the
first number in each ordinary row with the first number in its pool row,
then the second with the second. The p99 is the worst period for each
process. [Replay](replay.py) prints all trial metrics and clocks.

| Work | Build | Quiet growth (%) | Peak (KiB) | CPU (µs/success) | Small GET p99 (ms) |
| --- | --- | ---: | ---: | ---: | ---: |
| Fixed | Ordinary | 42.9 / 41.1 | 41,572 / 42,076 | 15,089.9 / 16,379.7 | 140.01 / 157.08 |
| Fixed | Pool | 4.4 / 3.8 | 34,188 / 38,248 | 12,521.0 / 10,986.6 | 77.47 / 105.38 |
| Chunks | Ordinary | 29.5 / 42.5 | 45,552 / 33,284 | 12,049.3 / 15,371.1 | 49.32 / 252.65 |
| Chunks | Pool | 4.5 / 4.8 | 34,176 / 34,176 | 11,310.4 / 11,811.2 | 66.79 / 152.24 |
| Tiny | Ordinary | 35.2 / 34.8 | 5,472 / 5,456 | 4,406.2 / 2,714.6 | 138.70 / 49.70 |
| Tiny | Pool | 35.4 / 34.8 | 5,496 / 5,464 | 4,603.9 / 4,102.8 | 101.94 / 76.02 |
| Mixed | Ordinary | 7.7 / 25.7 | 69,048 / 75,004 | 966.8 / 1,732.6 | 70.02 / 141.17 |
| Mixed | Pool | 1.4 / 1.0 | 54,440 / 54,096 | 452.2 / 1,921.6 | 25.61 / 126.25 |
| Echo | Ordinary | 29.4 / 29.6 | 5,016 / 5,032 | 4,921.0 / 1,186.1 | 41.86 / 22.64 |
| Echo | Pool | 29.4 / 29.2 | 5,036 / 5,028 | 2,259.5 / 1,601.8 | 23.96 / 12.20 |
| Reconnect | Ordinary | 0.0 / 0.0 | 4,832 / 4,836 | 319.3 / 427.0 | 19.97 / 24.95 |
| Reconnect | Pool | 0.0 / 0.0 | 4,836 / 4,836 | 460.5 / 351.0 | 41.44 / 24.55 |

* **Fixed work** used less CPU with the pool in both full-size pairs
  for each framing. The first chunked pair had worse p99. In the second
  pair the pool ended 892 KiB higher despite passing the growth check.
* **Mixed traffic** exceeded the ordinary peak plan of 67,092 KiB twice.
  Pool starts completed 51,113 and 12,801 requests against 24,113 and
  13,763 ordinary. CPU per success changed direction. The driver spent
  1.74–2.05 seconds runnable but waiting in each mixed trial. Do not
  infer throughput leadership from these short shared-host windows.
* **Small transfers** still grew from a low initial reading. The GET-only
  control opened 960 connections per start, used no body pool and had
  flat quiet memory. Its CPU and p99 differences reversed between pairs.
  The client counts and work also differ from Echo.

## Does the small-body miss require a buffer checkout?

**No.** A [separate control](small/attempts.csv) repeated the Echo schedule
with the same binaries. Eight chunked grants still exhaust the 32 MiB
budget. The only change to the requests is sending the chunk terminator
immediately instead of sending one data byte first. In the empty case
the callback receives an empty body without a checkout. An extra step
in [the loopback test](routes.py) confirmed that an empty chunked upload
left two available vectors and the hit count unchanged on three starts.

| Upload | Ordinary quiet growth | Pool quiet growth |
| --- | ---: | ---: |
| One byte | 29.6% / 29.4% | 29.5% / 29.5% |
| Empty | 29.6% / 29.2% | 29.4% / 27.8% |

All eight starts missed quiet growth. None exceeded the absolute peak
plan. The [24 periods](small/samples.csv) completed 1,152 checked
requests with 192 required refusals and zero recorded errors. The
largest observed RSS was 5,044 KiB. Reproducing the increase without
any payload leaves the cause open. Next, hold the request schedule
fixed and count how many different workers have served a request by
each quiet sample. That would help distinguish the cost of touching
new workers from repeated work on already active ones.

## Who owns the bytes?

The ordinary buffered handler takes a `Request` by value. It can keep
the vector or move it into a response producer. A library cannot
unconditionally recycle that storage after calling the handler.
This experiment adds a separate method to a disposable native build.

```rust
let pool = std::sync::Arc::new(http11::BodyPool::new(options.max_body_bytes, 2));
let server = Server::bind(address, options)?.graceful(grace)?;
server.serve_borrowing(pool, |request: &Request| {
    Response::text(200, &request.body.len().to_string())
})?;
```

The callback borrows the request until it returns. The response owns
everything it needs after that. The pool holds up to two idle vectors,
8 MiB in this configuration. This is an experiment in bounded reuse.
The public library has no such method.

1. Keep the existing 32 MiB admission budget, reserved before Continue
   and held through output. A declared 4 MiB upload and any chunked
   upload each need a full grant. Smaller fixed uploads still grow
   incrementally. GETs never take a vector.
2. On the first positive slice under a full grant, pop an idle vector
   or allocate one outside the lock. Subsequent slices append to it.
   An empty upload can finish without a checkout.
3. Only an exact 4 MiB length **and** capacity can return to the pool.
   Reset the logical length and insert only if fewer than two are idle.
   Short uploads drop their vector even when taken from the pool.
   The mutex protects the idle list and hit count. The server never
   holds it while waiting for the socket or running application code.

One cost of the design is that a one-byte chunked upload can still
request a 4 MiB vector. The [previous candidate](../fixed_length/)
avoided that reservation but missed quiet growth in 16 of 20 starts.
[Unconditional allocator cleanup](../) increased CPU on reconnects.
[Go's server](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L995-L1017)
reuses eligible I/O buffers. Its
[cleanup](https://github.com/golang/go/blob/e580d345730fd53d8e8a2c660a9b8b91a781632a/src/net/http/server.go#L1874-L1895)
separates the connection from its buffers. We used this ownership
distinction when choosing the callback boundary. This is a source
comparison. We did not run Go in this experiment.

## Can we observe reuse?

The [native check](routes.py) granted three full fixed uploads before
finishing any. On each callback it checked the checksum and used a marker
request to wait for output completion. Idle counts were **1, 2, 2** with
zero hits. [TLC](MODEL.md) produces 1, 2, 3 if the cap is removed.
The next Continue left the two vectors idle with 4 MiB already charged.
A full fixed upload, a full chunked upload and a tiny chunked upload each
hit the pool once. The short fixed upload left it alone. One idle vector
remained. For the fourth hit we uploaded 4 MiB and paused after reading
16 KiB of a 16 MiB reply. The pool already held the vector and the
ledger still charged 4 MiB. We checked every remaining block, verified
the next marker on the same socket and observed all credit free. Three
fresh processes passed this extended control. All three initial markers
also had to use their original connections. Both builds
also passed [delayed uploads](../fixed_length/routes.py) and graceful stop.

The diagnostic endpoint reads counters on the candidate only. A counter
probe and a credit probe are separate requests. The markers establish
ordering on the observed socket. They cannot show the exact instant
when a concurrent write released credit. [Lean](Pool.lean) counts full
vectors in use and idle separately from charges. The model starts empty with one listener and two idle slots. Sharing a pool
across listeners or changing the slot count needs a separate argument.
It excludes small
allocations, allocator caches and resident memory. Neither the Lean nor
the TLC model proves the running code implements its transitions.

## What do the measurements include?

The [driver](measure.py) starts the ordinary build, pool, pool and ordinary
build for each workload. Use all four starts. The [first five workloads](../fixed_length/#what-did-we-hold-constant)
keep the same work and limits. The sixth sends 16 verified GETs per
client over 20 clients, opening a new connection for every GET. Run
three rounds per process, except for mixed traffic's two five-second
arrival windows. There is no warmup removal. Mixed completions vary.

Count every observed RSS excess including in-flight readings.
Growth compares the maximum later quiet reading with the first.
Check the original 10% limit before rounding, the startup plus 64 MiB
peak plan and the two-second small GET limit separately. CPU per checked
success covers the whole server process through shutdown. The driver
records active wall time, server and client CPU, observer CPU and
Linux driver thread execution and run-queue time separately. Only the
first short GET in each Echo pair is timed. No sampling interval can
capture every peak. The builds differ in ownership, allocation timing,
the pool and its diagnostic counter. This comparison cannot isolate the
effect of any one of them or count allocator calls.

## Reproduce

Run the [offline proofs and models](MODEL.md), then from the root run

```sh
source env.sh
dir=bench/soak/rattle/worker_recovery/pool
pkg=bench.soak.rattle.worker_recovery.pool
python -B -m unittest "$pkg.test_replay"
python -B -m "$pkg.replay" "$dir"
python -B -m "$pkg.replay" "$dir" --small
```

To repeat on Linux use fresh sibling worktrees alongside the pinned tools.

```sh
git worktree add --detach ../pool-base 5104d581
git worktree add --detach ../pool-candidate 5104d581
git -C ../pool-candidate apply "$PWD/$dir/pool.patch"
(cd ../pool-base/src/rattle && bazel build --lockfile_mode=error :soak)
(cd ../pool-candidate/src/rattle && bazel build --lockfile_mode=error :soak)
base=../pool-base/src/rattle/bazel-bin/soak
pool=../pool-candidate/src/rattle/bazel-bin/soak
python -B tools/netns.py python -B -m bench.soak.rattle.worker_recovery.fixed_length.routes "$base" "$pool"
python -B tools/netns.py python -B -m "$pkg.routes" "$pool"
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$pool" ../pool-results
python -B -m "$pkg.replay" ../pool-results
python -B tools/netns.py python -B -m "$pkg.measure" "$base" "$pool" ../pool-results/small --small
python -B -m "$pkg.replay" ../pool-results --small
```

The live driver exits with failure on any miss. Replay verifies internal
consistency regardless of that verdict. The measured binaries came from
[5104d581](https://github.com/davidfowl/wirelab/commit/5104d581) and the
same sources with the patch. We audited the Bazel graph and replayed its
actions on memory-backed storage, building eight common components once
and each library and adapter separately with the pinned compiler and
cached standard library. Both binaries matched their respective verdicts.
The baseline hash matched the previous comparison. These were short
loopback tests on shared Linux with a four-CPU quota.
