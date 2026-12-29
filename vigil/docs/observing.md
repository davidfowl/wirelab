[Vigil](../README.md) / **Seeing a run**

# Seeing a run

## What can I see of a run?

Everything, exactly. The runtime owns the clock, the scheduler and every resource, so there is nothing to sample and nothing to infer. Each event knows what it was, what it acted on, how long its process had waited, and which earlier event let it go on.

`observe` runs one schedule and accounts for it. This is five 4 ms requests on two cores:

```
$ bin/vigil observe models/os.vigil --scenario 2
the same on two cores: threads queue for a processor · seed 0 · 85 events over 12ms, in ticks of 1ms
  waits: how often, for how long in all, the longest, and what ended them
    Client · part                      5 ×      28ms      8ms   a message 5
    Conn · run_queue                   5 ×       8ms      4ms   getting the resource 5
    Conn · dispatch                    5 ×       0ms      0ms   getting the resource 5
  time spent on purpose
    Conn was computing on a core                      5 ×      20ms      4ms
  pools: the most held, the average, time spent full, and time processes queued for it
    core         2 of 2 at most, 1.6 on average, full for 8ms of 12ms; taken 5 times after 8ms of queueing in all, 4ms at most
    thread       4 of 5 at most, 2.3 on average, full for 0ms of 12ms; taken 5 times after 0ms of queueing in all, 0ms at most
  queues: messages sent and received, the deepest any one got, and how long a message took to be received
    up           5 sent, 5 received, 0 never read; deepest 1; median 0ms, longest 0ms
  received_soon: the slowest was sent(9) at 4ms → received(9) at 12ms, 8ms. Why, from the start:
         4ms  4ms → 8ms      Conn(7, 1) was computing on a core
         4ms  8ms → 12ms     Conn(9, 1) was computing on a core
```

| Section | What it answers |
| --- | --- |
| Waits | For every `wait` in the program: how often it was entered, how long processes spent in it, and what ended it: an event, or its deadline. These are the five answers, as they turned out. |
| Time spent on purpose | Every `sleep`, by the reason it gives |
| Pools | How full each got, for how long it was full, and how long processes queued for it |
| Queues | How deep each got and how long a message sat before it was read |
| Each deadline | The slowest case in the run and the chain of causes behind it |

The last is not an attribution by guesswork. A process that slept or ran out a deadline accounts for that time itself. One that was woken by another process hands the question to that process, through the event that woke it. Above, the last request spent 4 ms behind a request that held the core and 4 ms computing. After a crash and a restart, the same report on [restart.vigil](../models/restart.vigil) reads:

```
  settled_soon: the slowest was asked(1) at 5ms → settled(1) at 39ms, 34ms. Why, from the start:
        30ms  5ms → 35ms     Client(1, 5) waited in reply until its deadline
         4ms  35ms → 39ms    Loop(1) was handling a request
```

`--trace FILE` writes every event as one JSON object a line, with its place in the run and the place of its cause.

```
{"seq":9,"t":5,"who":"Watched(1)","kind":"recv","on":"up[1]","wait":"request","waited":0,"cause":7,"age":0,"text":"request: recv up[1] = \"GET\""}
```

This describes one schedule. `check` covers all of them and `simulate` many, and both report less about each.

## Can I look at a run in a trace viewer?

Yes. `observe` can write the run as OpenTelemetry data in the OTLP JSON format: `--otlp FILE` for spans and `--otlp-metrics FILE` for metrics. Vigil only writes the files, so it stays hermetic; you send them to whatever takes OTLP over HTTP. [aspire.sh](../aspire.sh) does that for the [Aspire dashboard](https://aspire.dev/dashboard/overview/):

```sh
docker run -d -p 18888:18888 -p 4318:18890 -e ASPIRE_DASHBOARD_UNSECURED_ALLOW_ANONYMOUS=true \
    mcr.microsoft.com/aspire/dashboard:latest
./aspire.sh models/os.vigil 2              # FILE [SCENARIO [SEED]]
# then open http://localhost:18888/traces
```

![The slow request in the Aspire dashboard: a failed 8 ms span, with a 4 ms wait for a core and 4 ms of computing beneath it](aspire-trace.png)

That is the request that missed its deadline in the report above: 4 ms in the run queue, then 4 ms on a core.

| In the run | In the trace |
| --- | --- |
| A `deadline` | A span from its first mark to its second, on the process that made the first. It has an error status if late, unfinished or early under an exact deadline. These are the roots. |
| A `wait` or a `sleep` | A span for the time spent in it. One that ran out its deadline has an error status. |
| A `mark` | An event on the span its process is working under |
| A message | Carries its sender's span to the receiver, as a `traceparent` header would |
| A spawned process | Starts under the span that spawned it |
| A pool handed from one process to another | A link from the taker's wait to the span of whoever gave it up |
| A proc | A resource: `service.name` is the proc, and `service.instance.id` is the run, such as `os#2` for the second scenario of `os.vigil`. Each span says which process it was in `vigil.process`. |

| Metric | What it is |
| --- | --- |
| `vigil.pool.held` | Units of each pool held, at every change |
| `vigil.pool.capacity` | Units each pool has |
| `vigil.queue.depth` | Messages sent on each chan and not yet received, at every change |
| `vigil.deadline` | A histogram of how long each deadline's cases took, in milliseconds |

![Pool occupancy in the Aspire dashboard for the 200-client workload on four places](aspire-metrics.png)

Time needs one decision. By default a run is placed at 1 January 2026, so the same run always writes the same bytes. A dashboard charts metrics over the last few minutes of real time and would show nothing, so `--epoch SECONDS` says when the run began, and `aspire.sh` passes a minute ago. Ids begin with a number made from the file, the scenario and the seed, so several runs can sit in one viewer.

Tried end to end against Aspire dashboard 17.0.1 with six scenarios loaded together:

| Scenario | Spans | Traces | Failed spans |
| --- | --- | --- | --- |
| [os](../models/os.vigil): two cores | 18 | 9 | 1 |
| [designs](../models/designs.vigil): a heavy request on an event loop | 14 | 8 | 5 |
| [restart](../models/restart.vigil): crash, restart, ask again | 15 | 4 | 1 |
| [crash](../models/crash.vigil): a stranded thread | 3 | 2 | 0 |
| [continue](../models/continue.vigil): neither side sends the next byte | 1 | 1 | 1 |
| [workload](../models/workload.vigil): 200 clients on four places | 3,913 | 821 | 352 |

The dashboard answered `200` to all twelve files, and its own API then reported 3,964 spans in 845 traces, which is the sum, from 20 sources, with metrics for all six runs. The trace and metric pages above are screenshots from it. An earlier form of the export, with a source for every process, was accepted with the same counts by 13.6.5, which is what the image's old name, `mcr.microsoft.com/dotnet/aspire-dashboard`, still gives. The files were also read with the official OTLP protobuf definitions.

What to expect:

- A run of a few simulated seconds is a narrow spike on a metrics chart whose shortest window is a minute. The table view and `observe`'s own report give the exact numbers.
- The metrics chart adds the pools together unless you filter by `pool`.
- The dashboard lists a proc once per run, as `Client-os#2`, and not each process. With every process as its own source, the 200-client workload filled the list with 400 of them.
- A wait that took no time is not a span. Most waits in a simulated run take none.
- It is one schedule: the run a seed picks.

## How do I simulate a workload?

[workload.vigil](../models/workload.vigil) has 200 keep-alive clients. Each picks when to connect, how many requests to make, how long to think before each, and whether to send its head in two writes. The listener has 32 places, 8 workers, an idle timeout and a head timeout. That is far too many schedules to enumerate, so each scenario says `sample 20` and `check` runs 20 seeds of it. `simulate --seeds N` runs more.

```
$ bin/vigil simulate models/workload.vigil --seeds 20
ok   200 clients, 32 places, 8 workers
     20 seeds from 0: 20 with every property holding; expected to hold
     up to 400 processes and 2270ms of simulated time per seed; 109997 steps and 55528 marks in all
     admitted: 4000 waits; median 0ms, p90 0ms, p99 0ms, longest 0ms; 50ms allowed
     answered: 11882 waits; median 5ms, p90 8ms, p99 27ms, longest 28ms; 100ms allowed
     pool place: at most 20 of 32 held
     pool worker: at most 6 of 8 held
ok   the same clients on 4 places
     admitted: 4000 waits; median 484ms, p90 855ms, p99 1028ms, longest 1116ms; 50ms allowed
   ✗ admitted (as expected) in 20 of 20 seeds; first in seed 0: connect(112) at 127ms → accepted(112) must take at most 50ms; it took 58ms
       replay: vigil run models/workload.vigil --scenario 2 --seed 0
```

A seed fixes every arrival, choice, delivery delay, scheduler lag and order of execution. The same seed gives the same run on any machine, and `run --seed` prints it as a timeline. Twenty seeds of the three scenarios take about four seconds.

The third scenario lets clients think for up to 250 ms against a 200 ms idle timeout. In every seed some request crosses the server's close on the wire and is never answered. That is the keep-alive race in [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5).

### A failing seed is a long story. Is there a short one?

A sampled run is whatever its seed made it: 200 clients and hundreds of choices, most of them beside the point. `run --shrink` looks for a simpler run that fails the same way. It first leaves out processes the scenario starts, by halves and then singly, for as long as the same property still breaks. Then it takes the first alternative at as many choices as it can, keeping a change only when the run still fails and is shorter.

```
$ bin/vigil run models/workload.vigil --scenario 1 --seed 3 --broken keep_worker --shrink
200 clients, 32 places, 8 workers · the simplest run found that breaks holds
   seed 3: 200 processes started, 323 events, 501 choices
   this run: 1 started, 38 events, 32 choices; 36 runs were tried
   started: Client(200)
   ...
   ✗ holds: Conn(200) reaches wait request (line 61) holding place, worker; the wait says place
   replay: vigil run models/workload.vigil --scenario 1 --only 200 --broken keep_worker --picks 0,811,0,0,3,9,21,...
```

One client is enough to show a worker that is never given back. The last line replays that run exactly: `--only` names which of the scenario's processes to start, and `--picks` the choices to make.

It is a search with a budget, not a proof of the smallest. It keeps a smaller scenario when the same property breaks, which is not always for the same reason, so read the run it prints. An explored scenario needs none of this: its counterexample is already a shortest one.

