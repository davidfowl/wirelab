# Where can the first worker run?

[FirstAccept.tla](FirstAccept.tla) checks the two signals in the
[experimental `first` build](../../variants.py) for
[#234](https://github.com/davidfowl/wirelab/issues/234).
An inline continuation may take a socket. Application work and host
timer creation must stay off the launcher's call stack. Either can
block publication to the other worker if invoked inline.

## What corresponds to the code?

* `Init` starts after the [registration loop](https://github.com/davidfowl/wirelab/blob/80c1d4a6/src/csharp/Server.cs#L190-L213).
  It retains the successful prefix of zero, one or two workers. Only
  two registrations and a successful `Task.WhenAll` construction permit
  acceptance. The [#233 model](../../../Startup.tla) covers setup and
  joins. This model starts at the outcome of setup.
* `First` permits the first continuation to run inline or be queued.
  `Second` releases the asynchronous follower. The launcher must publish
  the same result twice, including two refusals when rollback has only
  one waiter. A stop between signals cannot revoke the second decision.
* `Resume` combines the [cancellation tests and first accept](https://github.com/davidfowl/wirelab/blob/80c1d4a6/src/csharp/Server.cs#L97-L129)
  into one observation per worker. A pending accept suspends the worker.
  If the first accept completes synchronously, the experiment installs
  socket disposal in `Serve` and yields before processing the peer.
  A synchronous retryable error yields before calling `Task.Delay` with
  the host clock.
* `Dispatch` marks the point where application work or a host timer
  becomes possible. It can run on another stack **before** the launcher
  signals the follower. A timestamp earlier than the second signal
  alone cannot establish an inline callback.

## Check the bounds and controls

From the repository root, set `TLC_JAR` to the pinned TLC 2.19 jar and run

```sh
python -B tests/server/shutdown/slot_start/front/first_accept/model/check.py
```

TLC generated 258 states and visited 127 distinct states. It checked
the launch decision, agreement, absence of inline dispatch and eventual
publication to both gates. Each registered worker eventually exits,
suspends in accept or reaches dispatch in this finite model. Weak
fairness of the combined step excludes indefinite stuttering while a
step is enabled. The runner requires five counterexamples.

| Controlled change | Rejected outcome |
| --- | --- |
| Skip the first yield on socket success | Inline application dispatch |
| Skip the first yield on a retry | Inline host timer creation |
| Omit the second signal on stop | Deadlock with the follower still waiting |
| Treat registration alone as permission | Positive first signal despite aggregate failure |
| Reverse the second refusal after aggregate failure | Workers receive different decisions |

This assumes ordinary thread-pool scheduling where `Task.Yield` posts
work off the current stack. It excludes custom contexts that run posts
inline, failures to queue continuations, later retries, completion of
pending accepts and cancellation inside an accept. A dispatch step says
nothing about handler completion or reply latency. The model cannot
establish compiler behavior, actual scheduling or a startup time bound.
