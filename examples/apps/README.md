[Examples](../README.md) / [Application checks](https://github.com/davidfowl/wirelab/issues/84)

# Two applications on one HTTP/1.1 listener

Try a **task board** where two editors compete to save the same draft, then a **job monitor** where one client watches another upload a batch. Each host runs both apps. They share a port and have separate state. Routing, validators, record counting and progress notifications all live in the examples.

| Follow a request | Listener and routes | Task board | Job monitor |
| --- | --- | --- | --- |
| .NET 11 | [Program.cs](csharp/Program.cs) | [TaskBoard.cs](csharp/TaskBoard.cs) | [LiveJob.cs](csharp/LiveJob.cs) |
| Blood | [main.blood](blood/main.blood) | [tasks.blood](blood/tasks.blood) | [jobs.blood](blood/jobs.blood) |
| Native Rattle | [apps.rs](../../src/rattle/examples/apps.rs) | [apps_board.rs](../../src/rattle/examples/apps_board.rs) | [apps_jobs.rs](../../src/rattle/examples/apps_jobs.rs) |

## Start one host

On Linux, use the [repository toolchains](../../scripts/setup-toolchains.sh) and run `source env.sh` from the repository root. Pick one block. Each program listens on 127.0.0.1 and takes an optional port, default 8080. Stop it with Ctrl+C before switching languages.

**C#**

```sh
dotnet build examples/apps/csharp -c Release
dotnet examples/apps/csharp/bin/Release/net11.0/Apps.dll 8080
```

**Blood**

```sh
(cd examples/apps/blood && mkdir -p bin && blood check && blood lint && blood build -o bin/apps)
examples/apps/blood/bin/apps 8080
```

**Native Rattle**

```sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :apps)
src/rattle/bazel-bin/apps 8080
```

## Save a draft without overwriting another editor

Use a fresh process. The commands below use the first two tags it issues. In an application, keep the returned ETag, including the quotes. Treat the value as opaque.

```sh
root=http://127.0.0.1:8080
curl -i -X PUT -H 'If-None-Match: *' --data-binary draft "$root/tasks/1"
curl -I "$root/tasks/1"
curl -i -H 'If-None-Match: "1"' "$root/tasks/1"
```

The create returns 201 with `ETag: "1"`. HEAD reports five bytes without sending the draft. The conditional GET returns 304, so an editor can keep its cached copy.

```sh
curl -i -X PUT -H 'If-Match: "1"' --data-binary ship "$root/tasks/1"
curl -i -X PUT -H 'If-Match: "1"' --data-binary hold "$root/tasks/1"
curl -i "$root/tasks/1"
```

The first reader to save gets 204 with `ETag: "2"`. The second gets 412. Fetching the current draft returns `ship`. Review the winning change before submitting a merged version. A blind retry with a fresh tag would defeat the point.

```sh
curl -i -X PUT -H 'If-Match: "2"' --data-binary merged "$root/tasks/1"
curl -i -X DELETE -H 'If-Match: "3"' "$root/tasks/1"
```

Both return 204. Recreating the task gives it a fresh tag. The counter survives deletion **within one process**. Restarting loses all tasks and can reissue old tags. Discard cached state when restarting this demo. A durable service needs durable version identities, storage and access control.

[HTTP preconditions](https://www.rfc-editor.org/rfc/rfc9110#section-13) define how to compare validators. This app requires one for every write (428 with `Cache-Control: no-store`). It offers nine slots, 1 through 9, and accepts 1–1,024 bytes per PUT. It accepts a single quoted strong ASCII tag for replacement and deletion, or `If-None-Match: *` for creation. Reads accept one tag or a wildcard in If-None-Match. Weak tags, lists and combined conditions are outside the example and return 400.

The handlers read the body first. They compare the tag and change the entry under one lock, then release it before sending bytes. [TaskBoard.lean](TaskBoard.lean) proves that one of two saves wins and that deletion cannot revive an old tag, assuming an atomic update and an unbounded counter. It also gives counterexamples for splitting the check from the write and for resetting the counter. Those proofs assume the synchronization the code must supply.

## Watch an upload while it is still running

In a second terminal, send two records with a pause. The pipe and `-T -` let curl start the HTTP/1.1 request before the second record exists.

```sh
root=http://127.0.0.1:8080
{ printf 'first\n'; sleep 8; printf 'second\n'; } | curl --http1.1 -sS -T - -X POST "$root/jobs"
```

During that pause, use a third terminal.

```sh
root=http://127.0.0.1:8080
curl -sS "$root/jobs"
curl -NsS "$root/jobs/events"
```

The snapshot should say `running 1`. The event stream should include the following messages, possibly with a `running 2` update between them.

```text
data: running 1

data: done 2

```

The producer gets `done 2`. A late subscriber gets the current snapshot and exits if the job is already over. Start another upload and interrupt the producer during the pause to see `aborted 1`. Disconnecting a watcher leaves the upload running. A competing producer receives 409.

Each LF ends one record. A trailing fragment contributes no record. The body limit is 1 MiB after decoding. [Chunked framing](https://www.rfc-editor.org/rfc/rfc9112#section-7.1) requires a complete trailer section before the job can finish. A visible count of two alone says nothing about whether the sender finished correctly.

The monitor retains the latest count and coalesces changes. Readers can miss intermediate events. C# uses pooled input and async writes with a response deadline. Blood uses eight workers and ends a quiet subscription after ten seconds. Rattle uses sixteen workers and limits the event loop to twenty seconds. A worker can be occupied by a watcher. A timeout or a new job can end a subscription. Read the snapshot again if the stream ends without a terminal event. There is no replay log.

## Check the same workflows on all three hosts

Build the hosts above. The [TCP checks](check.py) launch their own processes on temporary loopback ports. Pass one or more of `csharp blood rattle` to select a subset. Set `RATTLE_APPS` to use an existing native executable.

```sh
python examples/apps/check.py
python -m examples.apps.control
lean examples/apps/TaskBoard.lean
```

The checks race two editors over separate connections, verify the winner's bytes and tag, then retry with the current tag. They exercise both size boundaries with fixed and chunked input. The [control](control.py) removes the stale PUT comparison in a temporary C# build and requires the race to catch two successful saves.

The upload check observes progress before sending the rest, withholds the trailer terminator, interrupts uploads, checks recovery and reuses the upload connection. It also pauses a reader while the producer sends 524,288 records, then checks that delivered counts never decrease and that the final count is exact. This exercises a paused reader. TCP buffers may absorb all outstanding events. The check does not measure peak memory or establish performance under sustained backpressure.

### What does repeating the upload cost?

The [Linux sampler](measure.py) runs both workflows to warm up each server. Each measured cycle then uploads 1 MiB with a paused reader, fetches the status, reads the events, checks a rejected oversized request and fetches the status again. Clients run in a separate process.

```sh
python -m examples.apps.measure
python -m examples.apps.measure --host csharp --jobs 2000
```

| [200 cycles](jobs.csv) | Server CPU | RSS after warm-up | RSS at 200 |
| --- | ---: | ---: | ---: |
| C# | 2,770 ms | 40,312 KiB | 52,168 KiB |
| Blood | 1,280 ms | 2,336 KiB | 2,460 KiB |
| Native Rattle | 1,010 ms | 1,740 KiB | 1,812 KiB |

C# RSS was still increasing after 200 cycles. In a [separate longer run](csharp-long.csv), it reached 76,016 KiB at 500 and ended at 76,096 KiB at 2,000. Determining what remains live would need allocation and heap measurements.

These are single runs on shared Linux x86-64. CPU is cumulative server user and system time since warm-up, sampled in 10 ms ticks. RSS and the kernel's high-water reading cover the process including runtime and workers. They exclude socket buffers. Worker counts, scheduling, runtime warm-up and the number of intermediate events differ. Use this to investigate memory growth under repeated work. It cannot establish a memory ceiling or rank server throughput.

The recorded builds used .NET 11.0.1, native Blood and the native Rattle compiler. We replayed the Rattle example's Bodies, Theorem and Verdict actions with the app sources and cached unchanged HTTP library artifacts. The executable SHA-256 was `9d9ef1ed1f5b9ff1d174ab6f28a40c11874387e72240a210510dc5dbd2cbcb2d`. A clean Bazel build of the new target remains to be checked.
