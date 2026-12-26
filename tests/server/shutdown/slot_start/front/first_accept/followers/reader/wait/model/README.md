# What does waiting for the reader establish?

[ReaderWait.tla](ReaderWait.tla) checks one launch and its front reply.
`gets` groups all queued requests. In [exchange](../../../../../placement.py)
the ordinary reader sends `armed` before marking receive. In the
[waiting arm](../capture.py), `Gate.response` signals the helper before
calling `recv(MSG_WAITALL)`. The helper writes the actual line after
observing Linux state `S` followed by syscall 45 (recvfrom on x86-64). The [listener](../../../../../Listener.cs.in)
waits for that line before launch.

The two observations are separate. The waiting model assumes the
observed receive is the front read. A task state alone cannot identify
a syscall. The model separates the Python
marker, socket entry, sleep and helper observation. Its events record
history. They cannot show that the thread stayed asleep until data arrived.

Run from the root with the pinned TLC jar in `TLC_JAR`.

```sh
python -B -m tests.server.shutdown.slot_start.front.first_accept.followers.reader.wait.model.check
```

TLC checked 34 distinct ordinary states and 15 waiting states. Both
finish. The [runner](check.py) requires these counterexamples.

* In each arm, full receipt can precede the [write resumption
  stamp](../../../../../variants.py). Resumption and readable bytes can
  also precede receipt.
* Ordinary resumption can precede even the reader's marker.
* Releasing at the marker can miss socket entry. Accepting an unrelated
  sleep after the marker can do so even with an `S` observation.
* Requiring write start before release deadlocks. Launch needs the line.

Assume successful I/O, eventual observation of the blocking sleep and
weak fairness of finite steps. The real helper unblocks the reader on
timeout and propagates failure. The model excludes that error path,
follower timing, interrupted reads and scheduler costs.
