# How often does a paused upload set TCP_NODELAY?

A first POST set it again after **both forced pauses**. The same POST
after a GET never set it again. This identifies repeated work on one
path in [#257](https://github.com/davidfowl/wirelab/issues/257).
Leave the listener unchanged. We have no estimate of how often this
happens during ordinary fixed uploads, the cost per call or any effect
on quiet RSS. Reapplying the option can also flush queued output on
Linux. Check that behavior before removing a call.

## Prediction and check

At e97c1911, [drive_with](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/lib.rs#L1131-L1141)
sets TCP_NODELAY on entry when the number of completed requests is zero.
[Parking a body](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/lib.rs#L1450-L1459)
stores the current request index. [The next worker](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/room.rs#L609-L614)
inherits [that count](https://github.com/davidfowl/wirelab/blob/e97c1911/src/rattle/src/room.rs#L645-L653).
Predict a setting on the upload socket each time the first body resumes
after another client makes progress. A preceding GET raises the count
and should suppress all settings after the first input.

Use the [paused control](../resident_entry/paused.py) with one worker,
a 4 MiB grant pool and a 300,000-byte fixed body. Both orders require
100 Continue, the exact 200 body `300000 3109464606`, two GETs on that
socket, EOF on both sockets and clean drain. One GET always follows the
POST. Move the other before or after it. Both must see 4,194,304 bytes
free. A second socket must see 3,894,304 free after 16,384 and 32,768
bytes of content. The client withholds each next part until it gets
that marker reply. The trace must place the marker reads at those cuts
and the predicted setting after each marker read, before the POST
continues. Both sockets remain open during the upload. This checks
framing and reuse under RFC 9112 §§6.3 and 9.3. TCP_NODELAY is a local choice.

## Native observations

Each list gives the upload socket's cumulative input bytes at every
successful setting. The first two zeroes precede any positive read.
The check allows their count to vary. The extra call at 77 bytes, after
the header, varied even within one pair of runs.

```text
first POST [0, 0, 77, 16461, 32845]
after GET [0, 0]
after GET [0, 0]
first POST [0, 0, 16461, 32845]
```

The initial two-case probe saw five and two. Checking the offsets in
both orders gave the four rows above. Adding the marker-order check
and running both orders again gave the same rows. [Mutations](test_probe.py)
move one setting onto the marker socket or ahead of the marker read,
preserving totals. Both fail. An extra setting before input passes.
Tracing and two 50 ms client pauses affect scheduling. The trace cannot
establish which source call issued a setting, worker latency, CPU cost,
memory recovery or the #257 burst gates. No sustained load was run.

## Reproduce

Linux x86-64, Python 3.12, strace with child tracing enabled and
native Rattle 3237c149. Build `//:soak` in `src/rattle` at e97c1911.
The measured build used the [cached graph and compiler](../fixed_stage/BUILD.md)
audited against Rattle tree `b34a391085288144747cd2b20395ce05a3c06aca`.
The compiler and unchanged component artifacts remain trusted. Fresh
library Interface, Bodies, Contracts, Theorem and Typing and adapter
Bodies, Theorem, Verdict and Publish ran. The executable and verdict
both had SHA-256
`d0a3e646b4650704ef72c3a520ef26dbe0b109998c0bc60a26a582f36498c605`.

From the checkout with this probe, point `app` at that executable
beside `soak.verdict`. Use an isolated loopback where available.
Namespace creation here was denied, so the run used ephemeral ports
under the shared lock.

```bash
m=bench.soak.rattle.worker_recovery.first_nodelay
python -B -m unittest "$m.test_probe"
flock ../scratch/wire/timing.lock python -B -m "$m.probe" "$app"
```

Reviewer `root` rebuilt the pinned native target independently in a
second checkout at d4b0690d using the same audited graph and cached
components. The digest and verdict matched. Both first POSTs gave
`[0, 0, 77, 16461, 32845]`, both after a GET gave `[0, 0]`. The two
mutation tests passed. A repeat after merging 6ab0028d again lacked
the offset 77 call on the last first POST. Only the calls after the
two credit markers were consistent across these first POSTs.
