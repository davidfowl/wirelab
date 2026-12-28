# Does every Linux connection need a waiting writer?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Candidate](lazy.patch) · [Direct socket checks](../../../tests/server/lazy_send/)

The listener opens a nonblocking socket with a read side and a write
side. If the first send takes the whole reply, it never uses the write
side's continuation, cancellation registration or writable notification.
Try allocating that side only on a short send, a blocked send or the
first two-buffer write. Keep it until close once allocated.

**Keep the existing writer.** The candidate saved about 160 bytes of
live managed state per connection. It finished below both copies of
the base server in four of six batches, missing the six-of-six rule.
It stayed above nginx with 1,000 peers in every batch.

## What changed?

Medians across six launches per column from [the recording](trials.jsonl).
The final column compares the candidate to the mean of the two base
launches *within* each batch, then takes the median. Throughput is paced
by the client. These rates do not measure maximum capacity.

| Measure | Base | Candidate | Base copy | nginx ×4 | Paired change |
|---|---:|---:|---:|---:|---:|
| Ready PSS, MiB | 4.71 | 4.70 | 4.72 | 8.16 | −0.08% |
| End PSS, MiB | 17.19 | 15.30 | 16.52 | 8.77 | −9.25% |
| Post-drain PSS, MiB | 17.24 | 15.34 | 16.56 | 8.78 | −9.73% |
| Paced server CPU, µs/GET | 15.43 | 13.58 | 14.72 | 20.34 | −10.64% |
| Whole group server CPU, µs/GET | 17.38 | 14.97 | 16.32 | 20.90 | −9.06% |
| Paced GET/s | 20,139 | 20,141 | 20,136 | 20,112 | +0.012% |
| Client dispatch p99, ms | 30.21 | 28.46 | 26.18 | 38.33 | +0.15% |
| Exchange p99, ms | 45.54 | 33.66 | 26.75 | 29.94 | −15.83% |
| Scheduled p99, ms | 131.11 | 62.28 | 66.82 | 72.42 | −27.90% |

The same base executable differed by up to 16.59% on end PSS, 49.95%
on paced CPU and 162.90% on scheduled p99 within a batch. The candidate
used 3.11% more paced CPU in batch two. Total paced CPU fell 10.19%.
The experiment changed both allocation and the send path. These data
cannot isolate a speedup from removing one allocation.

The two instrumented pairs measured 164,304 and 155,056 fewer managed
bytes after collection with 1,000 peers open. Setup allocated 139 and
140 fewer bytes per peer. That includes a seed PUT, opening connections
and initial GETs. Timed allocation ranged from 409 to 413 bytes per GET
across both builds. The measured heap change is about 0.15 MiB, too
small to explain the process difference by itself. PSS counts the
server processes including shared pages proportionally. It excludes
kernel socket memory and the client.

All 2,744,000 GETs passed across 24 ordinary launches and four probes,
including a final reuse check per connection. Lean matched 2,688 wave
decisions and Vigil checked 2,660 adjacent wave pairs. Each ordinary
C# build also passed 535 EOF cases and 45 field and reuse GETs.

## Decision before timing

Use the existing [1 KiB paced Native AOT comparison](../../deployment/footprint/idle/prompt/)
without changing the client, GC policy or timing code. Its historical
arm names are fixed. Here `direct` and `copy` are the same unmodified
3e615d49 executable. `shipping` means the candidate in this recording.
All three use zero-byte reads. C# and nginx each serve 1,000 clients
with all clients active. Do not combine the separate GC probes with
the uninstrumented launches.

Run all six C# launch permutations. Apply both paired-median and total
CPU checks to paced and whole work. Require lower end and post-drain PSS than both
controls in every batch. Require lower ready and end PSS in every batch
against four-worker nginx. Apply the [paced latency rules](../../deployment/footprint/budget26/paced/)
to this sender count. Compare the candidate to the mean of both controls
per batch, then take the median change across batches. Require no lost
throughput or increase in release p50, release p99, exchange p99 or
scheduled p99. Show dispatch separately. A miss leaves the candidate
out of the library. Passing this screen would still need a separate
four-sender and turnover comparison.

## What could go wrong?

A successful short send has already committed a prefix under
[RFC 9112 §6.3](https://www.rfc-editor.org/rfc/rfc9112#section-6.3).
Retry only its suffix. A blocked send has committed zero bytes.
Publish the writer before registering for writable events. A report can
arrive between the registration and the wait. The old writer already
remembers that report. The candidate reuses it for every subsequent
write on that connection.

The [earlier scalar trial](../scalar_write/) skipped stores to a writer
that already existed. This candidate skips allocating the writer itself.
Like the [pinned Kestrel sender](https://github.com/dotnet/aspnetcore/blob/68976ed62489d225a03ed0e267f56ad306d1e267/src/Servers/Kestrel/Transport.Sockets/src/Internal/SocketSender.cs#L20-L92),
it distinguishes one segment from several. We did not benchmark Kestrel.

* [Lean](../scalar_write/Scalar.lean) proves that reported prefixes and
  the pending suffix reconstruct a stable buffer for every finite list
  of valid send counts. It assumes each count is accurate.
* [Vigil](../../../spec/vigil/lazy_send.vigil) explores a three-byte
  message with zero, one or three bytes accepted initially and at most
  two blocked retries. It assumes successful registration, one report
  per block and eventual acceptance. Five mutants cover duplicate data,
  lost wakeup, pre-cancellation, repeated registration and early allocation.
* The [Linux test](../../../tests/server/lazy_send/Program.cs) checks
  writer identity, actual bytes through EOF, cancellation followed by a
  retry and a two-part write. Its [control](../../../tests/server/lazy_send/check.py)
  removes the suffix advance. These models do not verify emitted machine
  code or guarantee progress against a peer that stops reading.

## Reproduce

Use Linux x64 with the repository toolchains. The recording used server
GC and invariant globalization, CPUs 0–3 for the server, CPU 4 for the
client and a shared four-CPU quota. It reused the earlier client's and
nginx's executables. The replay checks their digests against the prompt
study and checks the [C# builds](builds.sha256) separately. Build paths
can affect fresh digests. For a fresh run the report checks the local
executables against the capture. Reproduce their source with the build
script and pinned revision.

```bash
source env.sh
export DOTNET_PROCESSOR_COUNT=4
scripts/ci/vigil.sh
vigil/bin/vigil mutants spec/vigil/lazy_send.vigil
lean -DwarningAsError=true bench/csharp/scalar_write/Scalar.lean
python -B tests/server/lazy_send/check.py
python -B -m bench.csharp.lazy_send.report
```

For a fresh capture, use a dedicated temporary directory with space for
the compiler intermediates. Run on an otherwise idle machine.

```bash
out=$(mktemp -d)
export TMPDIR="$out"
bash comparison/boundary/build-nginx.sh comparison/sources/nginx "$out/ref"
cp "$out/ref/objs/nginx" "$out/nginx"
bash bench/deployment/footprint/first_fill/writer/growth/client.sh "$out"
bash bench/csharp/lazy_send/build.sh "$out"
taskset -c 0-3 python -B -u -m bench.deployment.footprint.idle.prompt.run "$out"
python -B -m bench.deployment.footprint.idle.prompt.check "$out"
python -B -m bench.csharp.lazy_send.report "$out"
```

Add `--require-targets` to the report to get a nonzero exit on a missed
decision. A successful replay alone means the measurements were consistent.
