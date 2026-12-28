# How long can an idle read hold an input array?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) · [Raw counts](duration.jsonl) · [Previous heap observations](../../first_fill/writer/reconnect/frames/)

**Two stock waits still had their original 8 KiB input arrays after
three seconds.** In each case the next two GETs on the same socket
succeeded. The [earlier snapshots](../../first_fill/writer/reconnect/frames/)
showed that some idle reads had a destination. These observations put
a lower bound on how long two such waits lasted.

| Library | After first GET | After second GET | After third GET |
| --- | ---: | ---: | ---: |
| Stock | 2 / 10,000 | 0 / 10,000 | 0 / 10,000 |
| Control without the zero-byte wait | 2,000 / 2,000 | 2,000 / 2,000 | 2,000 / 2,000 |

Stock launches 6 and 9 each had one such socket, with observations
spanning at least 3.024 and 3.009 seconds respectively. All 36,000
GETs passed. These are repeated observations on 12,000 connections.
The counts do not estimate a production rate.

The [replay](report.py) exits 1 on this archive because the target
is zero nonempty idle reads. Keep that check and the shipping reader.
The observed difference from zero was one array in each affected
process. There is no evidence here that an extra socket call on
every ordinary GET would pay for itself.

## How did we measure a wait?

The [client](capture.py) opened 1,000 sockets on a listener with 1,024
slots. It sent one complete GET per socket and verified every 1 KiB
response. After at least 200 ms of silence it checked the server's TCP
table and asked the host to inspect the pending receives. The next two
observations came at least one and three seconds after the first
observation finished. The client checked the socket counts again.
It did the same two more times on the **original sockets**. The clock
stops before each inspection request. No HTTP traffic is sent during
the pause.

The [observer](Observation.cs) runs in the comparison application. It
reads the Linux watch table in a Release .NET 11 JIT process. The stock
library uses the [pinned source](https://github.com/davidfowl/wirelab/blob/90329ad4a6529c8af811299b0943bd151653144e/src/csharp/Wire.cs#L60-L114)
unchanged. The other two launches bracket the ten stock launches.
In those private controls we remove the empty readiness wait for
WatchedStream. Positive reads then wait with a destination on every
socket. The replay requires this positive control to succeed.

* Each inspection requires 1,000 distinct waiting readers, no queued
  socket bytes and no pending writer. Nonempty windows must point to
  distinct whole 8 KiB arrays. An empty window must have no backing object.
* Each repeat inspection compares the reader, operation version and
  destination with the first observation. A weak reference lets us
  compare an array without keeping it alive between samples. A new GET
  must advance every reader to a different pending operation.
* The [side implementation](https://github.com/davidfowl/wirelab/blob/90329ad4a6529c8af811299b0943bd151653144e/src/csharp/SocketWatch.cs#L280-L357)
  resets a 16-bit version when an asynchronous operation begins. Matching
  versions identify the same pending operation assuming coherent reads,
  one outstanding read per side and no wraparound. A retry can re-enter
  Waiting with the same version. The watch lock protects membership.
  It does not freeze the whole server.

The observations establish identity at the samples. They cannot show
every intermediate state, the cause of a nonempty wait, its full duration
or memory retained elsewhere. Reflection and taking the watch lock can
affect timing. This is a count of receive destinations. For process
memory, heap and CPU, see the [footprint studies](../../).

## Reproduce

From the repository root on Linux x64 with SDK 11.0.101 and runtime
11.0.1, use four available CPUs and a private temporary directory.
The replay without a directory reads the stored samples. Supplying one
checks the freshly built DLL hashes against its own capture.

```bash
source env.sh
m=bench.deployment.footprint.idle.duration
python -B -m unittest "$m.test_report"
python -B -m "$m.report"
```

```bash
export DOTNET_PROCESSOR_COUNT=4
work=$(mktemp -d)
bash bench/deployment/footprint/idle/duration/build.sh "$work"
taskset -c 0-3 python -B -m "$m.capture" "$work"
python -B -m "$m.report" "$work"
```

The [socket watch suite](../../../../../tests/library/csharp/WatchChecks.cs)
also passed with the same stock DLL in both watch and portable modes.
Only the Linux watch was used for the idle counts. The suite exercises connection
progress, large transfers and graceful stop. The test project built
with 20 CS8632 nullable annotation warnings.

```bash
tree="$work/tree-stock"
git archive 90329ad4a6529c8af811299b0943bd151653144e tests/library/csharp tests/server/simulation | tar -xC "$tree"
dotnet build "$tree/tests/library/csharp" -c Release --disable-build-servers -p:TreatWarningsAsErrors=false
tests="$tree/tests/library/csharp/bin/Release/net11.0"
cmp "$tests/Http11.dll" "$work/stock/Http11.dll" && dotnet "$tests/Checks.dll" watch
dotnet "$tests/Checks.dll" watch portable
```

In a fresh archive of [64063b96](https://github.com/davidfowl/wirelab/commit/64063b96),
`async_inspect_review` reproduced all nine test passes and the failing
retention check. An independent recount confirmed both lower bounds
and the counts in all three sweeps. The reviewer replayed the stored
observations without rerunning the hosts.
