# Did the server see the next GET?

[Listener traces](../) · [Six-server comparison](../../) · [Experiment #309](https://github.com/davidfowl/wirelab/issues/309)

**All 100 client runs got a first reply. Seven requests still fell
short.** Native Rattle completed 4,771 of 4,778 GETs with eight slots
and 10 ms of Linux packet delay each way. Two of 4,013 attempts to
reuse a connection got no response bytes. Five fresh requests were
still waiting for replies when observation stopped.

## Two ways to get an empty read

The [independent run](review.jsonl.gz) caught both on the original
sockets. Times are milliseconds since each trial began.

| Peer | Client chose reuse | Write due | Write started | Local drain | Server retired | Empty read observed |
|---|---:|---:|---:|---:|---:|---:|
| 8, round 2, nine clients | 906.510 | 906.598 | 907.110 | 909.118 | **628.509** | 917.343 |
| 29, round 1, sixteen clients | 3,209.703 | 3,209.725 | 3,209.811 | 3,209.889 | **3,210.915** | 3,222.717 |

Peer 8 was already retired when the client chose reuse. Peer 29
drained locally 1.026 ms before the server decided to retire it.
Neither GET reached a recorded dispatch. Did the second GET arrive
before retirement? The [Lean result](../Timeline.lean) leaves both
orders possible given these clocks. Calibration cannot supply a
delivery timestamp for an individual TCP segment.

[RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
allows idle closure. Keeping a socket longer can protect a returning
client while making the next client wait. In the [earlier comparison](../../)
nginx served all sixteen clients within 52 ms but had 57 empty reuses.
Capped Go and Kestrel had no empty reuses but served only eight clients
per trial. Those runs simulated travel. Their numbers cannot rank
servers against this guest. The two original Rattle misses in
[488 reuses](../../trials.jsonl) still lack server timestamps.

## Where did the other five requests wait?

Each trial starts a new instrumented native hello process. Clients issue
one GET at a time for five seconds with up to one more second to observe
a result. A checked reply has the expected status, framing and complete
12-byte body, including when it announces close. First success includes
retries. Client lag measures how late the driver ran after a write came
due, excluding connection setup. All times below are milliseconds.

| Capture | Round | Clients | Checked / attempted | Empty / reused | Pending replies | Last first success | Max client lag |
|---|---:|---:|---:|---:|---:|---:|---:|
| [Primary](packets.jsonl.gz) | 1 | 9 | 583 / 583 | 0 / 528 | 0 | 172.65 | 1.32 |
| Primary | 1 | 16 | 615 / 616 | 0 / 487 | 1 | 570.27 | 5.78 |
| Primary | 2 | 9 | 603 / 603 | 0 / 540 | 0 | 179.25 | 3.31 |
| Primary | 2 | 16 | 694 / 694 | 0 / 550 | 0 | 614.43 | 5.39 |
| [Independent](review.jsonl.gz) | 1 | 9 | 602 / 602 | 0 / 541 | 0 | 189.55 | 2.57 |
| Independent | 1 | 16 | 593 / 596 | 1 / 464 | 2 | 552.06 | 4.03 |
| Independent | 2 | 9 | 443 / 444 | 1 / 394 | 0 | 189.19 | 6.80 |
| Independent | 2 | 16 | 638 / 640 | 0 / 509 | 2 | 602.61 | 18.97 |

All five pending GETs connected and drained. Three had an accept
followed by a wait for a worker. Two had no recorded accept. None
had a recorded dispatch. For example, primary round 1 client 7 had
already succeeded earlier. Its last request followed this timeline.

```text
4,967.459   client starts a new connection
4,988.926   write due
4,989.165   client starts write
4,989.313   local drain completes
5,906.639   listener accepts the connection
5,906.677   listener holds it for a slot
6,002.055   client stops waiting
```

The 917 ms between drain and accept spans network and listener activity.
It cannot all be charged to worker scheduling. A later dispatch or a
successful retry would still leave this attempt pending at cutoff.
The next listener change should preserve these cases and measure both
reuse and first replies. Short traces of a static handler cannot establish
sustained progress, memory recovery or a production latency bound.

## Why keep a rejected run?

Before the [driver correction](../../run.py), the trace and first-reply
summary sampled completion separately. The [first capture](original.jsonl.gz)
passed replay with 2,452 of 2,454 replies checked and two pending.
In the [independent repeat](rejected.jsonl.gz), round 1 with sixteen
clients reported 85.01 ms for one first success and recorded 88.138 ms
in the trace. Replay rejected the 3.13 ms discrepancy. Three other rows
passed individually, including two empty reuses and two pending replies
in round 2 with sixteen clients. Both earlier captures are excluded
from the table. The driver now shares one clock sample. The original
1 ms tolerance remains. The [regression tests](test_replay.py) require
the rejection and simulate a scheduler pause between clock reads.

## Replay without a guest

```sh
source env.sh
t=tests/server/admission/handover/comparison/trace
m=tests.server.admission.handover.comparison.trace
v=$m.network
python -m "$v.replay"
python -m "$v.replay" "$t/network/original.jsonl.gz"
python -m unittest "$v.test_calibrate" "$v.test_replay"
lean -DwarningAsError=true "$t/Timeline.lean"
```

[Replay](replay.py) checks build identity, trial order, calibration,
queue settings and packet counts before reconciling attempts against
the [native events](../replay.py). The pending timelines include clients
who succeeded on previous requests. Each archive has a control record
and four trials. The independent repeat used an archive of 62c49302
and the same binary and Debian packages on the same host.

## Repeat with real packet delay

Use Debian 13 x86-64, system Python 3.13, iproute2, ldd and a host
that allows User Mode Linux to trace its own children. Use an executable
temporary filesystem with room for a 512 MiB guest and the staged tools.
A 176 MiB preflight failed during startup with a 268,562,432-byte
allocation request. A reservation alone says little about resident memory.

Build the [instrumented executable](../#replay-or-capture) in
`$job/rattle` first. The recorded build used the native library
at 31166ce9. A clean compiler bootstrap remains separate. The commands
below use the same shell variables as replay and an absolute job path.
Use the corresponding Debian archive if the package versions have rotated.

```sh
(cd "$job" && apt-get download user-mode-linux=6.12um1+b22 busybox-static=1:1.37.0-6+b9)
for deb in "$job"/user-mode-linux_*.deb "$job"/busybox-static_*.deb
do
    dpkg-deb -x "$deb" "$job/pkgs"
done
/usr/bin/python3 -B -m "$v.boot" "$job/pkgs" "$job/rattle" "$job/packets.jsonl.gz"
python -m "$v.replay" --native "$(sha256sum "$job/rattle" | cut -d' ' -f1)" "$job/packets.jsonl.gz"
```

[Boot](boot.py) creates a disposable Linux guest with only loopback.
[Capture](capture.py) applies netem inside that guest with 10 ms
delay, zero configured jitter and a 1,000-packet limit. No application
travel sleeps are used. The recorded kernel was 6.12.113. Both captures
recorded zero queue drops.

[Calibration](calibrate.py) sends 12 UDP datagrams each way before
enabling delay and again before and after every trial. It checks
kernel receive timestamps separately from application wakeups.
Undelayed directional medians must be below 5 ms. Each delayed sample
must take at least 9 ms and each median at most 20 ms. In the corrected
runs control medians were below 0.1 ms and delayed medians ranged
from 10.13 to 10.66 ms. These checks cover loopback in a single-CPU
guest. Virtualization, shared host scheduling and logging affect timing.
