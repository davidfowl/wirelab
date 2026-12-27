# Two segments per large response

## Decision before measuring

On Linux x64 the .NET 11 watcher sends a large response head and
array-backed body together. The connection keeps a two-item segment
array after the first such response. Test replacing that array and
the wrapper's repeated list marshalling with two stack iovecs for
one synchronous nonblocking sendmsg call. No change to the portable
path, request processing, scheduling or application in this experiment.

RFC 9112 §§6.3 and 9.3.2 require the entire response in order. For
each positive result discard exactly that many bytes from head ++
body. On EAGAIN keep both suffixes. No pointer may outlive a call.
Check a nonzero body offset and deterministic short sends on both
sides of the head boundary. Reject a shifted body. Check the storage
retained by each writer separately from process memory.

Six shuffled rounds, two copies per mode on each stock Go scale
workload (3 B unused path and 64 KiB, four senders). Keep the earlier
10% CPU rule from [the fixed replies](../../scale/kestrel/fields/replies/).
In **every** round the slower candidate must cost at least 10% less
than the faster stock copy, by more than the stock spread. Keep
client CPU, server CPU, latency, throughput and PSS separate. A loss
or unstable effect argues against the extra platform-specific code.
