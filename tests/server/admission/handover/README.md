# Does a full listener drop requests it could have served?

[Compare six servers at capacity](comparison/). The same client can
receive no reply because it never gets a slot, because its new connection
closes or because a reused connection ends. We count each outcome
separately and show how many clients made progress at least once.

## What changed in WireLab?

All three servers used to drop requests. A full listener closed the longest idle
connections to make room for a queued client. A request already on its way to
such a connection was lost. Now a finished reply says `Connection: close` and gives up its slot instead
([#264](https://github.com/davidfowl/wirelab/issues/264),
[#268](https://github.com/davidfowl/wirelab/issues/268),
[policy](../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)).

**The loss count still depends on scheduling.** In a [later Blood
repeat](clock/) with 16 clients on one CPU, three reused GETs got no
reply and five clients noticed EOF before sending. All eight workers
released their slots before the clients woke. The zeroes below describe
only the runs shown.

A [700 ms experiment](window/) kept all eight controlled reuses and
served the queued client within one second in eight idle trials.
It also raised that client's wait from 147–159 ms to 753–858 ms.
The default listener is unchanged.

Each client sends a GET, reads the reply, pauses 30 ms and repeats. One pause
in twenty lasts 100 to 400 ms. Clients honour `Connection: close` and look for
EOF before they send. We count a request as lost if its connection ends before
the first byte of a reply. Every packet takes an extra 10 ms each way. Four runs
of five seconds per build, in alternating order.

## C#, 128 slots

| Clients | Lost before | Lost now | Longest wait for a slot before | Now |
|---|---|---|---|---|
| 129 | 90 | 0 | 208 to 225 ms | 169 to 192 ms |
| 160 | 109 | 0 | 2,081 to 2,173 ms | 952 to 1,006 ms |
| 256 | 100 | 0 | 5,025 to 5,040 ms | 3,089 to 3,371 ms |

Runs with 256 clients last about as long as the old wait, so the old number is
a floor. With 160 clients the **median** wait rose from about 120 to 675 ms.
Before, most clients got in quickly and a few waited two seconds. Now they
share the wait.

**What does it cost?** With 100 clients and free slots, CPU per request moved
by 0.1% in the median of ten pairs. Two copies of the old build differed by
2.7%, so we cannot see a cost. With 256 clients that never pause, the new build
used about 4% more CPU per request, because clients reconnect more often.

## Blood and Rattle, 8 slots

| Server | Clients | Lost before | Lost now | Longest wait for a slot before | Now |
|---|---|---|---|---|---|
| Blood | 9 | 10 | 0 | 347 to 554 ms | 164 to 169 ms |
| Blood | 12 | 5 | 0 | 801 to 1,106 ms | 316 to 327 ms |
| Blood | 16 | 3 | 0 | 1,139 to 2,135 ms | 497 to 552 ms |
| Rattle | 9 | 6 | 0 | 289 to 592 ms | 164 to 166 ms |
| Rattle | 12 | 1 | 0 | 1,097 to 2,037 ms | 316 to 329 ms |
| Rattle | 16 | 1 | 0 | 1,775 to 3,378 ms | 496 to 559 ms |

The median wait fell too, except in Rattle with 9 clients, where it rose from
about 42 to 67 ms.

**What does it cost?** We ran 6, 8 and 16 clients that never pause, six pairs
each, with no added delay. The median change in CPU per request was -0.3% to
+1.3% in Blood and -1.7% to +0.4% in Rattle. Two copies of the old build
differed by up to 3.5%, so we cannot see a cost. One earlier Rattle series with
16 clients showed +3.1%.

When every connection is idle, a new client now waits about 50 ms longer in
both servers, because an idle peer keeps its slot while a reply may still make
room. We saw 51 to 203 ms for a single client.

## What we ran

Other jobs were running on the same computer. The numbers in
[results.jsonl](results.jsonl) compare `0d00f7e9` (C#) and `f5a2c7f1` (Blood and
native Rattle) with this change. They leave out the throughput runs. The delay
came from `tc netem` on a private loopback interface. We did not test a real
network, clients that ignore `Connection: close`, or a proxy.

```sh
source env.sh
dotnet build examples/csharp -c Release
(cd examples/blood && blood build -o hello)
python -m tests.server.admission.handover.check csharp blood rattle --controls
```

The [check](check.py) needs no added delay and a native Rattle build. It fails
on a close without a warning, a close before 100 ms of service, a close with
nobody waiting and a close ahead of a pipelined request. Five altered Blood
builds and six altered Rattle builds each fail it. For C# the
[scripted listener](../../simulation/ListenerSchedules.cs) covers each rule
with an exact order of events and its own altered builds.
