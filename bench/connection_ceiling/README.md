[Performance experiments](../README.md) / [Memory rules](../../spec/CONNECTIONS.md#what-can-a-connection-hold-besides-its-body)

# How much memory can one connection hold?

`run.py` opens 32 connections, brings every one to the same state and reads the server's RSS. It repeats with 160 in a new process. The difference divided by 128 is the cost of one connection, without the fixed cost of the process.

| State | What each connection has done |
| --- | --- |
| `idle` | Finished one small request, then stayed open |
| `downloaded` | Finished a 1 MiB response, then stayed open |
| `uploaded` | Finished a 16 MiB upload, one connection at a time, then stayed open |
| `head` | Sent a request head of exactly 65,536 bytes. The handler is waiting |
| `trailers` | Sent a small head and exactly 65,536 bytes of trailers. The handler is waiting |
| `full` | Sent both, received a 63 KiB response head and one byte. The producer is waiting |

The states with fields run twice, with 96 short fields and with 15 long ones. `head` and `trailers` first check that one more byte is refused, so the test cannot stop short of the limit. The driver asks the server how many exchanges it holds before it reads the memory. For C# it then forces a collection and reads the heap and RSS again.

[results.csv](results.csv) has five trials on a shared four-CPU Linux machine with glibc 2.39. `--report bench/connection_ceiling/results.csv` prints the medians.

Two results led to other work. A Blood worker kept its largest body until [#39](https://github.com/davidfowl/http11/issues/39). It still keeps 1.1 MiB in `downloaded`, because the handler builds that body itself. The run stops at 160 connections because Blood [refuses more than 190 workers](../../src/blood/README.md#how-many-workers-can-i-ask-for) on this machine. Every connection has received a reply or reached its handler before we measure, so none is still waiting to be accepted.

```sh
source env.sh
dotnet build bench/connection_ceiling/csharp -c Release
(cd bench/connection_ceiling/blood && blood build -o ceiling)
python -m bench.connection_ceiling.run --csv scratch.csv
```
