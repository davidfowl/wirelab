# Did the client get its reply?

A .NET handler prints `complete 1` after reading the last trailer.
[An earlier run](../grace/review.jsonl#L1) printed that line, recorded
a cancelled exchange and left the response unchecked. Can we use the
line to count successful requests during a rollout?

**No.** In [our capture](trials.jsonl) and [an independent repeat](review.jsonl)
all 36 handlers finished reading the second request before the earliest
estimated grace deadline. Only the 12 undelayed clients received a
response. The other 24 cases deliberately delayed work across the grace
callback. These counts test the observer. They say nothing about the
frequency of lost replies in service.

## One request, three outcomes

The [portable schedule](../../../../../conformance/shutdown.py#L321-L357)
opens three connections. The first expires on its own body deadline.
The client then sends the end of the second upload, including its
trailer and a pipelined GET. We expect a single `200` response with
`Connection: close`, a four-byte body containing `done`, then EOF.
The third request should time out when shared grace expires.

Times below are milliseconds from entry to the grace callback. A dash
means the marker never ran. The .NET clock and client monotonic clock
share a Linux time namespace. A read time measures when the client
observed data or EOF. It cannot tell us when the kernel received it.

| Event | [No delay](trials.jsonl#L1) | [Pause handler](trials.jsonl#L2) | [Pause before write](trials.jsonl#L3) |
| --- | ---: | ---: | ---: |
| Handler drained trailers | −634.8 | −447.1 | −456.5 |
| Entered response write with deadline checks | −620.3 | — | +315.6 |
| Write returned successfully | −617.0 | — | — |
| Server recorded exchange outcome | −616.9 | +8.6 | +318.7 |
| Client observed EOF | −613.2 | +470.3 | +319.1 |
| Response on original socket | 200, `done` | Zero bytes | Zero bytes |
| Original portable verdict | Passed | Unexpected failure report | EOF before status |

* **Pause handler.** We delay 750 ms just after `DrainAsync` succeeds.
  Reader three's failure reaches the observer while it expects reader
  two's completion. The server can cancel the exchange before the handler
  returns. We preserve the rejection, collect the remaining reports and
  read the same socket before teardown. That last read is diagnostic.
* **Pause before write.** The observer receives the expected completion
  report first. This time we delay 750 ms before calling the ordinary
  deadline wrapper for the combined response. The portable parser itself
  sees EOF where it expected the status line. Entry to the wrapper
  alone cannot tell us whether the transport attempted a write.

The reports race naturally. We keep the client schedule and the
server's 1,800 ms grace period. The old trace still has no client
observation. We cannot fill it in from a controlled run.

## How to count a completed response

Check the original connection. Record application input, server
outcome, client status, framing, exact body and termination separately.
Keep a failed schedule failed even if later diagnostics recover a valid
response. [A socket test](test_socket.py) queues that exact counterexample.

The [observer](capture.py) records bytes returned by the portable parser's
unbuffered reads. After rejection it can consume the remaining suffix
on that socket. It never retries the request. It waits only within the
existing stop allowance and caps the capture at 1 KiB. This limit fits
the synthetic response and is specific to this test. A timeout during
`readline` can hide a partial line. A timeout, read error, limit or
missing sample cannot count as an empty EOF. [Replay](replay.py)
checks the wire independently of the label, then compares the recorded
order, control and outcome. A different history needs separate review.

## Reproduce

Use Linux with two allowed CPUs, taskset, Python and .NET SDK 11.0.101.
The server sources were at cdbdca5e. We built temporary copies. The first
run preceded two observer safeguards in d49b22ec for an interrupted send
and an invalid descriptor. Neither occurred. The independent run used a
clean archive of d49b22ec. The adapter and library hashes differ between
builds and are recorded in that order. These are separate development
builds, with no claim of binary reproducibility.

Each run uses three blocks of six fresh processes. The observer runs
on one CPU. The server either runs on another CPU or shares the first
with the observer and a competing process. Each mode occupies each
launch position once per placement. CPU affinity does not reserve CPU.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=2
probe=tests.server.shutdown.reader_clock.reports
python -B -m unittest "$probe.test_socket" "$probe.test_replay"
python -B -m "$probe.replay"
python -B -m "$probe.replay" tests/server/shutdown/reader_clock/reports/review.jsonl

# Preserve original errors in the fresh local capture.
python -B -m "$probe.capture" > /tmp/reader-receipts.jsonl
python -B -m "$probe.replay" /tmp/reader-receipts.jsonl
```
