# Stop the 1% sample even when every client gets 200

**One dead origin, one fallback, then zero more attempts** for each of
C#, Blood and native Rattle in this [loopback run](results.jsonl).
The original [manual trial](../) returned the expected body even while
nginx recorded 59 upstream failures. Client status alone would have kept
the sample running.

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
python -B -m unittest "$m.test_watch" "$m.test_edge" "$m.test_account" bench.rollout.canary.test_route
python -B -m "$m.run" "$WIRELAB_NGINX" \
  examples/csharp/bin/Release/net11.0/Example.dll examples/blood/hello \
  src/rattle/bazel-bin/hello src/rattle/bazel-bin/hello.verdict
```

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
the window expires. A crash, SIGKILL or a stalled monitor can leave
the flag in place. A live deployment needs an independent way to
disable forwarding. Requests already routed can still complete, and
a same-size wrong body is invisible to the log. The driver checks
content separately. This is a local rehearsal only.
