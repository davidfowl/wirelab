# Stop the 1% sample even when every client gets 200

**One dead origin, one fallback, then zero more attempts** for each of
C#, Blood and native Rattle in this [loopback run](results.jsonl).
The original [manual trial](../) returned the expected body even while
nginx recorded 59 upstream failures. Client status alone would have kept
the sample running.

[What if the monitor itself dies?](#what-if-the-monitor-itself-dies)
The switch now has an independent expiry process.

[Check a running application without stopping it](#try-a-sample-without-stopping-the-application).
The command also catches wrong bytes and slow bodies on direct probes.

## What if the rehearsal stops early?

After the first 2,000 replies the driver checks the origin and monitor
before stopping the origin. An `EarlyStop` fails the rehearsal. Its JSON records
`origin_exit` (null if still running) and `monitor` (pending, a stop
reason such as fallback, or an exception class). Both can have finished.
The two observations cannot tell which finished first. The older
`unexpected early stop` message alone leaves both outcomes unknown.

### Why did it stop early with nothing wrong?

The monitor used to take half a line for a bad one. nginx writes each
record at once, but Linux makes a write visible page by page. A reader
can therefore see the first part of a record that crosses a 4,096-byte
boundary. We caught two, `l` ending at byte 4,096 and `local 0` ending
at 28,672. The monitor called them invalid and turned the sample off.

| Native Rattle at f3ab9f60, nginx 1.31.12, two CPUs | Runs | Stopped early |
| --- | ---: | ---: |
| Before | 230 | 5 |
| Now | 700 | 0 |

The origin was running in all five. We recorded the rejected line in two of
them, the ones above. In the other three we saw all 2,000 lines in the log and
no fallback among the last. The monitor now waits up to 250 ms for the rest of a record, then still calls it invalid.
The [recount](observe.py) after a sample had the same fault and waits too.
[Tests](test_watch.py) write records in two parts, and fail on the old
monitor. This was our mistake, not nginx's or the application's.

## What triggered rollback?

[Run the three examples](run.py) one at a time behind the same
[nginx template](../nginx.conf.in). After 2,000 requests, stop the origin.
Continue sending GETs while an independent thread watches the edge log.
In one of the controlled tests nginx wrote these three decisions in
completion order. Timing and size columns are omitted here.

| Route | Selected | Upstream | Client | What happened |
| --- | ---: | ---: | ---: | --- |
| fallback | 1 | 503 | 200 | A second client gets the local body. The monitor removes the flag. |
| local | 1 | – | 200 | That client reuses its connection after rollback. No forward. |
| candidate | 1 | 200 | 200 | The first client's previously forwarded GET completes. |

This [held-response control](test_edge.py) forces selection and uses a
recording origin. The three real examples below use the 1% random sample
and a stopped process, which produces an upstream 502.

| Example | Healthy forwards | GETs during outage phase | Fallbacks | First failed GET start to switch off | Selected after stop | Forwarded after stop |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| C# .NET 11 | 14 | 23 | 1 | 0.94 ms | 12 | 0 |
| Blood | 21 | 196 | 1 | 4.47 ms | 20 | 0 |
| Native Rattle | 24 | 43 | 1 | 3.62 ms | 28 | 0 |

All 12,262 replies had HTTP/1.1 status 200 and the exact 12 bytes.
Each final phase starts with a GET on the original connection and
continues with 1,999 fresh connections. All 60 requests selected
after the stop stayed local. The delay column starts when the client
begins the first request that encounters a fallback and ends when the
monitor returns. Waiting for a random selection after process exit can
take much longer. These are three observations from a sequential driver.
Neither one fallback nor a five millisecond reaction time is guaranteed.

Codex reviewer `allocation_review` repeated the experiment in a fresh
archive at 123ecee5 with the same six hashes. All 17 tests and 12,445
replies passed. The three servers had 21, 18 and 16 healthy forwards,
then **three, one and one** fallbacks. The measured intervals were
3.51, 1.96 and **8.28 ms**. All 52 selected requests in the next
6,000 stayed local. This repeat shows why the polling interval cannot
serve as a rollback deadline.

## What if the monitor itself dies?

At [68b06f3b](https://github.com/davidfowl/wirelab/tree/68b06f3b/bench/rollout/canary/automatic),
a GET on the original connection still reached Blood 250 ms after
killing the monitor. Stopping the monitor without killing it also
left sampling on past the window.

Now the monitor waits for a [helper](lease.py) to start before
publishing the switch. The helper has the same monotonic deadline
and a pipe from the monitor. Killing the monitor closes the last
writer. Pausing it leaves the helper free to enforce the deadline.

The [loss test](loss.py) keeps nginx and the application healthy and
forces selection for **every** GET. The same socket first reaches
the example, then receives local replies after the flag disappears.
Each trial alternates 32 reused and 32 new connections. After a pause,
the original socket also sends a final GET after the monitor resumes.

| [Observed from signal to flag absence](loss.jsonl) | SIGKILL, 30 s window | SIGSTOP, 1 s window | Attempts after disarm |
| --- | ---: | ---: | ---: |
| C# | 1.30 ms | 974.25 ms | 0 of 129 |
| Blood | 2.30 ms | 965.83 ms | 0 of 129 |
| Native Rattle | 1.18 ms | 970.46 ms | 0 of 129 |

Time spent starting the helper and checking the first GET comes out
of the original window. No requests are issued during the wait for
the flag to disappear. The timings include client scheduling and
polling. Under the ordinary [1% workload](guarded.jsonl), all 12,700
replies passed. The driver observed the switch off 3.19–5.74 ms after
starting the first failed GET. The monitor returned after 19.83–21.41 ms
because it also waited for helper exit. The driver kept sending
requests during cleanup and checked for attempts after the earlier
observation. All 57 selections among 6,000 subsequent GETs stayed local.

Codex reviewer `allocation_review` replayed 68f8580f from a separate
archive with matching artifact hashes. All 21 tests and the TLC check
passed. The first capture omitted some logs. A complete rerun
showed zero forwards in another 387 forced selections. Kill intervals
were 1.22–3.40 ms and pause intervals were 959–968 ms.

**Order matters.** The monitor creates a hard link from a temporary
name to `enabled`. Removing only `enabled` would let a monitor paused
before the link publish it after cleanup. The helper first withdraws
the temporary name. [TLC found the reversed-order trace](model/) and
the [Python regression](test_lease.py) replays it against the actual
filesystem operations. A delayed link can still succeed before the
helper runs. The check establishes no upper bound on that delay.

## Try a sample without stopping the application

[Observe](observe.py) leaves the example and nginx running.
Use the [loopback setup](../#try-the-switch) through starting nginx
in a **fresh dedicated prefix**. Stop before the first curl. Check
that the origin port matches `proxy_pass` and that `attempts.log` is
empty. Keep a single operator in control. The example must serve
exactly `Hello World!` at `/`.

```sh
python -B -m bench.rollout.canary.automatic.observe "$dir" \
  --origin 8080 --window 30 --interval 0.5 --budget-ms 200 --arm > "$dir/observation.json"
```

These are example timings for local use. Omit `--arm` and the command
refuses to start. Leave the flag to the monitor. Use Ctrl-C to stop
early. From a second shell, once the flag exists, send a local burst.

```sh
awk 'BEGIN { for (i=0; i<1000; i++) print "url = http://127.0.0.1:18080/wirelab/hello" }' |
    curl -fsS --http1.1 --config - >/dev/null
```

Check that `enabled` disappeared and subsequent GETs stay local.

* **Before activation**, the monitor checks a direct HTTP/1.1 GET on
  loopback with the same fixed Host as nginx. An unavailable origin,
  wrong status, wrong bytes or a missed budget leaves sampling off.
* **During the window**, direct checks run one at a time in parallel
  with the [log watcher](watch.py). The budget covers scheduling,
  connect, headers and body. The interval starts after completion.
  A failed check requests rollback. Polling and scheduling add delay.
  The [independent expiry](#what-if-the-monitor-itself-dies) still applies.
* **After disarm**, the command finishes the last check and counts a
  snapshot of the dedicated log. `candidate` counts successful forwards,
  `fallback` counts masked failures, and `local` counts local replies.
  `checks` includes the direct preflight. Direct probes bypass nginx.
  A clean deadline with a candidate reply and a successful follow-up
  probe yields `sampled`. Manual stop or insufficient evidence yields
  `inconclusive`. Only `sampled` exits zero.

The monitor sees status and length for edge traffic. It checks actual
bytes only on direct probes. A response between probes can differ.
Late log records can arrive after the snapshot. [Reconcile the final
log](#did-any-upstream-replies-finish-late) after in-flight requests finish. A failed run may have partial
counts. The command assumes the dedicated template, origin and prefix
are correctly paired. It cannot establish that an external proxy or
real users see the same responses.

### Did requests actually reach the examples?

[Loopback capture](observations.jsonl) with the same six hashes as
[the previous rehearsal](guarded.jsonl). The [driver](examples.py)
checks every reply, keeps one connection across expiry and opens fresh
connections for the rest. Each run uses 2,000 GETs during a 2.5 s
window and 2,000 more after disarm. Direct checks use a 100 ms
interval and a 200 ms budget.

| Server | Direct checks | Forwarded | Fallbacks | Selected after stop | Forwarded after stop |
| --- | ---: | ---: | ---: | ---: | ---: |
| C# .NET 11 | 24 | 21 | 0 | 26 | 0 |
| Blood | 25 | 22 | 0 | 27 | 0 |
| Native Rattle | 24 | 23 | 0 | 23 | 0 |

All 12,000 edge replies matched. In a [separate control](test_observe.py)
the origin changed its last byte from `!` to `?`. The command disarmed
even though the length stayed at 12. The next GET on the same nginx
connection stayed local. A second control delivered headers on time
and held the body past the check budget.

Codex reviewer `admission_gap_reviewer` repeated f6a52726 from a
fresh archive on the same host with all six hashes unchanged.
All 32 tests and 12,000 edge replies passed. nginx forwarded 21,
22 and 16 requests respectively, with zero fallbacks. All 56
requests selected after expiry stayed local.

For a disposable local repeat use the build instructions below and
replace `"$m.run"` with
`"$m.examples"`. The driver owns its temporary processes and stops
them at cleanup. Use `observe` for an already running application.

### Did any upstream replies finish late?

A client can receive the expected `200 Hello World!` even when nginx
has just handled an upstream 503. If nginx finishes that request after
the observer reads the log, the first count can show zero fallbacks.
Treat `sampled` from `observe` as provisional.

Save the operator command's stdout to `"$dir/observation.json"` as
shown above. After disarm, stop sending traffic to the dedicated route
and wait for **all** in-flight replies to finish logging. Leave the
log in place. For the example burst of exactly 1,000 edge GETs, run

```sh
python -B -m bench.rollout.canary.automatic.reconcile \
  "$dir" "$dir/observation.json" --drained --expected 1000
```

Use the actual independent count for the whole log, including requests
after disarm. Exclude probes sent directly to the origin. Without
`--expected`, a missing complete record at the end may go undetected.
`--drained` is the operator's confirmation. The tool has no way to
tell whether another record will arrive after it exits.

The [recount](reconcile.py) never changes the flag, application or log.
It checks the file identity, length, SHA-256 and counts for the original
prefix. It rejects a changed prefix, incomplete line, replaced log,
observed activity during the recount or a flag still on. Treat an absent
snapshot as a failed check. Keep both outputs in the private trial
directory. This assumes one owner, a trusted observation and an
append-only log.

* `before` counts records in the observer's snapshot. The observer
  finishes its last direct check before taking the snapshot. It still
  rejects selected local replies in that prefix because it cannot
  place them relative to disarm.
* `late` counts records appended **after the snapshot**. A candidate
  here may have started before disarm. A selected request served
  locally after disarm counts as local.
* `total` adds the two. Any fallback fails the run. A late success
  cannot upgrade a failed or inconclusive observation. Only a sampled
  final result exits zero.

The [delayed upstream test](test_late.py) sends two requests through
real nginx. It holds the second reply until the flag is off and the
first candidate is counted. The client gets a 200 in both variants.
A late 200 yields two candidates. A late 503 yields one candidate and
one fallback, reversing the provisional success. The control supplies
the direct-check metadata and moves the switch by hand. The
[direct-check test](test_observe.py) separately holds a probe across
expiry and checks that a wrong reply still fails the run.

### How did the three builds compare after drain?

[Four attempts](drained.jsonl) with the same 2.5 s window, 200 ms
direct-check budget and 2,000 edge GETs per phase. The third used fresh
builds of `9e2bc5b6`. Native Rattle used cached dependencies and an
audited Bazel action graph. We reran the library and hello actions and
compared the executable with the verdict. The others used the six
artifact hashes from [#346](observations.jsonl).

| Attempt | C# forwarded | Blood forwarded | Rattle forwarded | Result |
| --- | ---: | ---: | ---: | --- |
| 1 | Incomplete | Skipped | Skipped | C# driver missed the window during a concurrent build |
| 2 | 22 | 20 | Skipped | Blood direct check reached 221.34 ms and stopped the run |
| 3 | 17 | 17 | 19 | All 12,000 edge replies matched |
| 4 | 15 | 20 | 19 | All 12,000 edge replies matched |

The first two rows retain the exception details from the driver.
The probe budget includes scheduling, connection setup and response
delivery. These results cannot attribute the delay to the server.
One early test saw the last direct GET arrive after expiry. It passed
alone. The test now checks launch and arrival separately and allows
only the last in-flight check to cross expiry, after a successful
active follow-up. The time budgets are unchanged.

Across the two completed attempts, all 12,000 post-disarm GETs
stayed local, including 113 that nginx selected. The driver kept
one connection open across each switch. No real traffic was routed.

Codex reviewer `admission_gap_reviewer` repeated 8faa425d from a
clean archive on the same host using the third attempt's binaries.
All 47 tests and 12,000 GETs passed. There were 60 forwards, zero
fallbacks and zero forwards among the 6,000 post-disarm requests.

## Reproduce

Use the [toolchain and example builds](../#repeat-all-three). From the
repository root with the same nginx executable, run the following.
The recorded Linux run reused all six artifact hashes from #343, including
the native Rattle executable and verdict. Server and example sources
were unchanged from 426c7185 to 123ecee5.

```sh
source env.sh
export DOTNET_PROCESSOR_COUNT=4
export WIRELAB_NGINX=$(command -v nginx)
m=bench.rollout.canary.automatic
python -B -m unittest "$m.test_watch" "$m.test_edge" "$m.test_account" "$m.test_lease" \
  "$m.test_observe" "$m.test_late" "$m.test_reconcile" bench.rollout.canary.test_route
python -B -m "$m.run" "$WIRELAB_NGINX" \
  examples/csharp/bin/Release/net11.0/Example.dll examples/blood/hello \
  src/rattle/bazel-bin/hello src/rattle/bazel-bin/hello.verdict
```

For the six loss trials, repeat the command with `"$m.loss"` in
place of `"$m.run"`. Run on Linux with a local filesystem supporting
hard links and an init process that reaps orphaned children. The test
kills or suspends only the monitor it launched. The [TLC replay](model/)
is separate.

## Use the switch by hand

Follow the [edge setup](../#try-the-switch) through starting nginx.
Use a fresh private directory, one owner and an empty attempts.log.
**Before sending any GETs**, arm the [monitor](watch.py) from that
same shell. It creates the flag. Do not touch it to rearm.

```sh
python -B -m bench.rollout.canary.automatic.watch "$dir" --window 30 &
monitor=$!
```

Drive the route from a second shell. To stop early, send
`kill -TERM "$monitor"` from the original shell. Use `wait "$monitor"`
and check that `"$dir/enabled"` is absent. A manual stop or expiry
returns zero. A fallback, invalid record, deleted or replaced log,
observed truncation or read error stops the sample with a nonzero exit.
A [termination test](test_watch.py) initially left the flag behind.
The CLI now handles TERM, INT and HUP through the usual cleanup path.

The watcher reads unbuffered access records and sleeps up to 5 ms
between empty reads. A slow or stalled log can delay detection until
the window expires. The helper needs CPU time and working filesystem
operations. Losing or freezing both processes can leave forwarding
on. Keep the directory single-owner until cleanup finishes. The
identity check and unlink are separate operations. Do not concurrently
replace the flag or reuse the directory. A request already routed can
still complete. A same-size wrong body is invisible to the log.
The driver checks content separately. This is a local rehearsal only.
