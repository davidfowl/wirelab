[Performance experiments](../README.md) / [Socket scheduling](writer_cost)

# What happens when the application blocks a socket thread?

**On Linux, all [288 warmed probes](watch_count/) finished within 500 ms while one callback waited.** The listener [waits for its own connections](../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), and a second thread can take over when a handler blocks. The [#295](https://github.com/davidfowl/wirelab/issues/295) check still requires all eight probes in every case with the default settings and with one inline socket thread. This test excludes new accepts. The rest of this page describes the earlier scheduling experiment.

The [small-response experiment](writer_cost) measured lower CPU with inline completions. A [slow reader](../PRESSURE.md) still let the other connections run. Then we changed who was waiting. We made application code on the server wait for an external signal.

**In every trial with inline completions and a synchronous wait, two of eight unrelated requests stalled until release.** With one socket thread, all eight stalled. This happened both before the handler returned and after the response producer wrote its first byte. With an asynchronous wait, every independent request finished while the first callback was suspended.

## Which requests completed while the callback waited?

Each cell counts complete, validated responses including EOF within 500 ms, across four fresh processes and eight independent clients per process. Every pending probe finished after release. The library and runtime defaults are unchanged.

| Socket dispatch | Callback | Async wait | Sync wait | Yield then sync wait |
| --- | --- | ---: | ---: | ---: |
| default | handler | 32/32 | 32/32 | 32/32 |
| default | producer | 32/32 | 32/32 | 32/32 |
| inline | handler | 32/32 | 24/32 | 32/32 |
| inline | producer | 32/32 | 24/32 | 32/32 |
| single | handler | 32/32 | 0/32 | 32/32 |
| single | producer | 32/32 | 0/32 | 32/32 |

* **default** uses .NET 11's normal socket dispatch.
* **inline** enables `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1`. The [runtime setting](https://learn.microsoft.com/dotnet/core/runtime-config/networking#inline-socket-completions) allows continuations on a socket event thread.
* **single** adds `DOTNET_SYSTEM_NET_SOCKETS_THREAD_COUNT=1` so all the sockets share one event thread. This is a diagnostic control.

The [test application](../../tests/library/csharp/DispatchProbe.cs) uses `SemaphoreSlim.WaitAsync`, `SemaphoreSlim.Wait`, or `await Task.Yield()` followed by `Wait`. The last case isolates the effect of moving a blocking wait away from the socket thread. In this host, all yield cases reported a pool thread. A pool can also run out of workers. Prefer an asynchronous operation throughout the handler and producer. A yield has no general isolation guarantee.

## How we isolated dispatch

1. Open the owner and eight probe connections. Complete one GET on each. Reuse each socket so accept time is outside the observation.
2. Enter the wait either inside the handler or after the producer sends the first of four bytes. Signal entry over stdout. For the producer the client also verifies the response head and first byte.
3. Issue one GET per probe. Collect response bytes and EOF concurrently against one deadline. Require each completed response to carry exactly `ok`. The owner must remain quiet.
4. Release the callback over stdin. This separate path still works if no HTTP request can run. Finish every pending probe, require `done` on the original connection and verify that canceling the listener completes.

[Raw data](dispatch.csv) records 72 processes and 576 probes. The run used .NET 11.0.1 on shared Linux with a four-CPU quota. Order reverses on alternate trials. The thread number is managed and process-local. The pool flag was measured at callback entry. We did not observe individual socket-to-thread assignments. The six-of-eight result is specific to this run. The CPU counter spans the wait window, including runtime activity. A stalled process can consume very little CPU. RSS is sampled before release. These observations cannot rank throughput, establish timing bounds, or verify scheduler fairness.

The [portable admission test](../../conformance#buffered-admission-adapter) deliberately sends the release over HTTP. The [model](../../tla/Dispatch.tla) shows how a synchronous inline wait can strand the request that would release it.

## Reproduce on Linux

From the repository root run the following with the environment variables for socket overrides unset.

```sh
source env.sh
dotnet build tests/library/csharp -c Release
python -m bench.csharp.dispatch --report bench/csharp/dispatch.csv
python -m bench.csharp.dispatch --check --window-ms 2000
out=$(mktemp -d)
python -m bench.csharp.dispatch > "$out/dispatch.csv"
python -m bench.csharp.dispatch --report "$out/dispatch.csv"
```

The regression check uses a longer window. It requires every probe to finish before release, whether the callback blocks or not.
