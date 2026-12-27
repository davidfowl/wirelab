[Performance experiments](../../README.md) / [Socket scheduling](../writer_cost)

# Where does C# spend twice Go's CPU?

> These numbers led to [#295](https://github.com/davidfowl/wirelab/issues/295). The listener now [waits for its own connections on Linux](../../../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection), so neither setting is needed there. [Current numbers](../../scale/README.md).

**In .NET's hand-off between threads, not in our library.** By default the runtime reads a socket event on one thread and continues the request on a thread pool thread. Pool threads also spin for a while before they sleep. Two runtime settings change that. Each used less CPU than the default in all 16 pairs, and the CPU ranges do not overlap.

Eight rounds at 11d9a87, 32,768 warmup and 32,768 measured GETs per server and trial, medians:

| Clients | Setting | CPU µs per GET [range] | Req/s | p99 µs |
|---:|---|---:|---:|---:|
| 1 | default | 113 [107–119] | 17,062 | 126 |
| 1 | no spinning | 51 [47–54] | 14,366 | 127 |
| 1 | inline completions | 44 [36–44] | 19,484 | 122 |
| 4 | default | 51 [47–53] | 34,680 | 482 |
| 4 | no spinning | 41 [40–42] | 35,914 | 266 |
| 4 | inline completions | 30 [26–32] | 54,546 | 258 |

Blood and Rattle ignore these settings and ran in every trial as controls. Their medians moved by 3.2% at most.

## Which one should an application use?

| Setting | Environment variable | Use it when |
|---|---|---|
| default | | A client mostly waits for one reply at a time and latency matters more than CPU |
| no spinning | `DOTNET_ThreadPool_UnfairSemaphoreSpinLimit=0` | CPU matters. It cost 16% of throughput with one client and nothing measurable with four. |
| inline completions | `DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS=1` | **No handler ever blocks a thread.** [One that does stalls unrelated connections](../DISPATCH.md). |

Both apply to the whole process, so the library cannot choose for its host and does not. Our defaults and our other benchmarks are unchanged.

## What this does not show

- One tiny reply on loopback, with the clients on the same four CPUs.
- Kestrel runs on the same thread pool. We did not measure it with these settings, so do not compare a tuned C# with a default Kestrel.
- No allocation, no slow handler and no large number of connections was measured here.
- Other tests of ours may have overlapped the first two rounds. Without them the result is the same.

[Every trial](trials.csv) · [How to run it](run.sh)
