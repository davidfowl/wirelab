# Should the listener drain a socket that already returned EOF?

[Issue #296](https://github.com/davidfowl/wirelab/issues/296) ·
[Experimental patch](skip.patch) · [Observations](trials.jsonl) ·
[Vigil scenario](../../../../../vigil/models/drain_eof.vigil)

**The listener can avoid setting up a second read after confirmed TCP
EOF in these runs.** The patch leaves the send shutdown in place. In
three groups of 1,000 connections each, the shipping path allocated a
mean 144 bytes per close just to prepare the drain. The experimental
path skipped that setup on every observed client-first close.
The [Native AOT follow-up](native/) found lower allocation during
release but higher resident memory after turnover. The shipping library
is unchanged.

## Which zero did we see?

[HTTP/1.1 teardown](https://www.rfc-editor.org/rfc/rfc9112#section-9.6)
allows the server to shut down its send side before it stops reading.
A client may still be sending when it receives the last response. The
listener normally discards late input under its existing deadline.
A second receive is redundant only if the first receive really ended
the incoming byte stream.

| Observation on the watched socket | What the listener knows | After shutting down sends |
| --- | --- | --- |
| Empty readiness wait completed with zero | A read can be attempted | Keep draining |
| Hangup reported or no bytes currently available | The next receive still matters | Keep draining |
| Successful positive-capacity receive returned zero | The incoming TCP stream reached EOF | May skip the drain |

The [patch](skip.patch) adds a flag to the Linux watched stream. Only
a successful receive into a nonempty destination can set it. The flag
does not change the parser, response writer or connection reuse. The
portable stream keeps the old path.

## What caught the wrong optimization?

Each diagnostic store served two GETs on one socket in each order.
The client read the entire second response. In one case it closed its
sending side first. In the other, it asked for connection close, waited
for the server's FIN and sent ten more bytes in the remaining direction.

| Build | Client closes first | Server closes first | Late bytes read |
| --- | --- | --- | ---: |
| Stock | ready → EOF → FIN → drain | ready → FIN → drain | 10 |
| Patch | ready → EOF → FIN → skip | ready → FIN → drain | 10 |
| Deliberate mistake | ready → EOF → FIN → skip | ready → FIN → skip | 0 |

The mistake also sets the flag on a zero-byte readiness completion.
The [probe](instrument.py) records receive results separately from
the flag. A drain mark is written after the read loop completes and the
rental is returned. The broken server can already have closed before
the late write, so the last zero only counts bytes the server observed.

Vigil checked four scenarios and judged all six recorded sequences.
The stock trace violates only the proposed efficiency target.
The broken build violates the required drain. The replay uses ordinal
ticks and the first readiness mark. It checks order and the choice of
action without inferring the duration. Swapping EOF and FIN preserves
every count but fails the order check. These observations do not cover
every cancellation, transport or scheduling interleaving.

## How much did the setup allocate?

Each stock and candidate diagnostic process served 54,000 GETs in
three fresh groups. The [driver](../../budget26/factors/capacity/)
checked every 1 KiB body and reused every socket before disconnecting.
All 3,000 connections per process recorded positive-capacity EOF before
send shutdown. Stock completed 3,000 drains. The candidate skipped all
3,000. A fresh second run produced the same archive byte for byte.

Stock recorded 144,000 bytes per group between creating the drain's
cancellation source and finishing the pooled buffer rental. Both
thread allocation readings occur before the next await. Skipped setups
contribute zero by construction. An 8 KiB pool lease does not imply a
fresh 8 KiB allocation. The count omits state carried elsewhere,
including any cost of the new field. The [ordinary build comparison](native/)
keeps the same 1,000-socket turnover and times release separately.

The [uninstrumented patch](progress.sh) also passed 64 GETs across
both FIN orders plus the [16-handler progress test](../../accepts/Progress/),
including reuse, refill, a queued connection reaching the replacement
listener and stop. Only the diagnostic build counts late bytes.

## Reproduce

Linux x64 with the watched socket path, .NET SDK 11.0.101, runtime
11.0.1 and Go 1.27.5. From the repository root, replay the archive first.

```bash
set -e
source env.sh
d=bench/deployment/footprint
f=$d/after_drain/eof
m=bench.deployment.footprint.after_drain.eof
bash scripts/ci/vigil.sh
python -B -m "$m.report"
python -B -m unittest "$m.test_report"
```

Use CPUs 0–4 and the loopback port lock. These are .NET 11 JIT
measurements. The client executable in the archive is the previous
turnover driver. A fresh Go build can embed a different build path.

```bash
umask 077
ulimit -c 0
export DOTNET_PROCESSOR_COUNT=3
out=$(mktemp -d)
bash "$d/first_fill/writer/growth/client.sh" "$out"
bash "$f/build.sh" "$out"
taskset -c 0-2 python -B -m "$m.capture" "$out" "$out/trials.jsonl"
python -B -m "$m.report" "$out/trials.jsonl" "$out"
bash "$f/progress.sh" "$out"
taskset -c 0-2 python -B -m "$m.capture" "$out" --plain
```
