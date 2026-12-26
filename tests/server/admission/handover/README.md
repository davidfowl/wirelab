# Does a full listener drop requests it could have served?

It did. The C# listener closed the longest idle connections to make room for
a queued client. A request already on its way to such a connection was lost.
Now a finished reply says `Connection: close` and gives up its slot instead
([#264](https://github.com/davidfowl/wirelab/issues/264),
[policy](../../../../spec/CONNECTIONS.md#can-a-full-listener-warn-a-client-first)).

Each client sends a GET, reads the reply, pauses 30 ms and repeats. One pause
in twenty lasts 100 to 400 ms. Clients honour `Connection: close` and look for
EOF before they send. We count a request as lost if its connection ends before
the first byte of a reply. The server has 128 slots and every packet takes an
extra 10 ms each way. Four runs of five seconds per build, in alternating order.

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

The compiler for another job was running on the same computer. The numbers in
[results.jsonl](results.jsonl) compare `0d00f7e9` with this change. The delay
came from `tc netem` on a private loopback interface. We did not test a real network,
clients that ignore `Connection: close`, or a proxy.

```sh
source env.sh
dotnet build examples/csharp -c Release
app=examples/csharp/bin/Release/net11.0/Example.dll
python -m tests.server.admission.handover.run new=$app --pairs 1 --check
```

The check needs no added delay. It fails on any close that came without a
warning, and the old listener makes about a hundred of those in one run. The
[scripted listener](../../simulation/ListenerSchedules.cs) covers each rule
with an exact order of events and an altered build that breaks it.
