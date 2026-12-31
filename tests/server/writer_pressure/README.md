# Can a slow reader delay another response?

[Portable adapter](../../../conformance/README.md#pause-a-streaming-response-while-another-connection-runs) · [Live check](check.py) · [Recorded observations](../../../spec/vigil/traces/writer_pressure.jsonl) · [Issue 391](https://github.com/davidfowl/wirelab/issues/391)

**All three listeners served a second connection during the pause.**
The original [soak test](../../../bench/soak/run.py) disconnects a
stalled reader after three seconds. This check keeps the connection
open to see what the writer actually delivered.

1. Request 16 MiB with another GET already queued on the same socket.
   Pause after the first head. The original server send queue must be
   nonempty both before and after an independent GET.
2. Resume. Check every byte, the second reply and EOF. Open a fresh
   connection to verify recovery.
3. Repeat without reading until the server starts closing. Require
   an exact nonempty prefix, EOF without any second reply bytes and a
   successful fresh GET. Only then ask the same listener to drain.

Every live check uses two workers or slots. All six independent GETs
and six recovery GETs completed within the one-second limit. The reader
saw 16,777,216 correct bytes on every resume and 4,030,464 bytes on
every expiry. The latter count depends on kernel buffering. Any strict
nonempty prefix is eligible.

| Listener | Last queued ESTABLISHED sample from request send | FIN_WAIT1 observed from response head |
| --- | ---: | ---: |
| [Blood](../../../bench/soak/blood/main.blood) | 2,001 ms | 2,014 ms |
| [Native Rattle](../../../src/rattle/checks/soak.rs) | 2,021 ms | 2,040 ms |
| [.NET 11](../../../bench/soak/csharp/Program.cs) | 2,122 ms | 2,137 ms |

The clocks have different origins. The first column must be at least
1,950 ms and the second at most 2,700 ms. The writer budget is two
seconds. These are observer bounds on a local run. They do not measure
the exact instant that an application saw cancellation.

## Can an upload progress with two downloads paused?

[Run the mixed workload](mixed/). Blood and native Rattle can give pending
replies their own allowance. The test holds all upload credit, checks a
competing refusal and then reuses that credit before reading either
download. C# runs the same wire sequence using its async writer.

## How can the check fail?

The first version of the observer ran out of expected pattern bytes
at offset 655,360 on all three servers. The [regression](test_driver.py)
now checks all 251 possible starting offsets of a 64 KiB read.
Controls reject incomplete resumes, extra bytes, reordered or missing
events, an early close and a late close. [Vigil](../../../spec/vigil/writer_pressure.vigil)
checks the order of the observed events. Its ticks are ordinal.
Python checks the bytes and clock bounds. The observer cannot establish
continuous blockage, absence of internal handler calls or full capacity
recovery. See [writer retries](../../library/writer_retry/) for callback
state and [shutdown](../shutdown/) for host cancellation.

The Blood and C# soak apps used to print `stopped` even when shutdown
reported `TimedOut`. Both now require `Drained`, as Rattle already did.
In temporary builds, change only shutdown grace to 20 ms, hold the same
download open with output queued and close stdin. Both adapters exited
with status 1 and no success line. The nightly CSV, workload and budgets
are unchanged. The dashboard records the stricter hosts separately.

## Reproduce on Linux

```sh
source env.sh
bash scripts/ci/vigil.sh
vigil/bin/vigil mutants spec/vigil/writer_pressure.vigil
dotnet build bench/soak/csharp -c Release
(cd bench/soak/blood && blood build -o soak)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :soak)
python -B -m unittest tests.server.writer_pressure.test_driver
python -B -u -m tests.server.writer_pressure.check
```

The recorded native Rattle run replayed the audited Bazel actions
for the library and soak executable with cached dependencies. The
published executable matched its adjacent verdict. The run does not
qualify a cache-free build. The standalone observer needs only Python
and the adapter. It ships in `conformance/check.py --export`.

## Do both writers give up their places?

[Issue 392](https://github.com/davidfowl/wirelab/issues/392) · [Driver](producer.py) · [Vigil model](../../../spec/vigil/producer_exit.vigil) · [Live observations](../../../spec/vigil/traces/producer_exit.jsonl)

One successful GET can hide a lost worker. Give each listener two
workers and pause two chunked responses after the first payload byte.
Check both TCP send queues. Each producer must see a write fail, then
see both an empty write and a data write fail. It deliberately returns
success. The server must still report the original outcome twice.
On both sockets the reader must get an exact prefix of the fixture's
64 KiB chunks, without a last chunk or a second reply
(RFC 9112 §§7.1, 8 and 9.3). Then C# and Rattle must
[reset the connection](../../../spec/TEARDOWN.md#what-if-we-give-up-on-a-reply). Blood must
close in the ordinary way, until it can reset.

* With a two-second write budget, require two response timeouts.
  While the old clients are **still paused**, make two new requests.
  Both handlers must enter within one second of the final report.
  Only then release them, check both replies and require a clean drain.
* On a new listener with a 20-second write budget, stop with 300 ms
  of grace. Require two cancellations, a timed-out stop and process exit.
  Both runs check every outcome counter, including the zeros.

[RC6 results](../../../evidence/server_build/1b9c934e/producers/) include
the [C# test host](csharp/Program.cs). It samples counters every 5 ms.
A sample can precede a producer's retry report. Vigil allows that order
only for this host. Both failure and refusal pairs and both counts must
arrive before recovery or the final stop report.

The original [#392 recordings](../../../spec/vigil/traces/producer_exit.jsonl)
covered the following native hosts.

| Listener | Both timeouts observed | Both replacements entered | Stop finished |
| --- | ---: | ---: | ---: |
| Blood | 2,004 ms | 7 ms | 302 ms |
| Native Rattle, streaming input | 2,031 ms | 103 ms | 302 ms |
| Native Rattle, buffered input | 2,016 ms | 109 ms | 301 ms |

The first through last reports must fall within 1,950–2,700 ms of
sending the first request. In the stop case the window runs from
250 to 1,300 ms after requesting shutdown and includes process exit.
The clocks include observer scheduling. Vigil checks event order at
two workers. Retry reports identify the producer. Terminal outcomes
are counts. These checks leave individual timer accuracy, arbitrary
worker counts and general callback lifetime proofs open.

Run from the root on Linux with Vigil built as above.

```sh
(cd tests/library/blood && blood build -o checks)
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
dotnet build tests/server/writer_pressure/csharp -c Release
python -B -u -m tests.server.writer_pressure.producer
vigil/bin/vigil mutants spec/vigil/producer_exit.vigil
```

Both live drivers require a matching native verdict for Rattle by
default. Passing `--mode compat` exercises Blood and C# in both drivers.
