# Vigil: what does a waiting request promise?

Vigil is a small language for the part of an HTTP server that the RFCs leave to us and that prose keeps getting wrong: what happens while something waits. It is an experiment that follows from [the 27 December report](../docs/reports/2026-12-27/README.md), which ends with five questions about every request.

A Vigil program is a set of processes. The only way a process can block is a `wait`, and a `wait` has to answer all five.

```
wait rest_of_head
  owner  listener                  -- 1. who owns it
  holds  place                     -- 2. what it holds while it waits
  on recv up[id] as rest           -- 3. which events can advance it
  within head_budget               -- 4. when one of them must happen
    mark head_timeout(id)          -- 5. what follows if none does
    break
```

The compiler rejects a wait that leaves one out. It then runs the program on a virtual clock under **every** schedule the scenario allows and checks named properties. A violation comes with a timeline and an account of where the time went.

The same program runs three ways.

| Command | What runs | Use it for |
| --- | --- | --- |
| `check` | Every schedule of a small scenario | Finding the one order of events that breaks a rule |
| `simulate` | Many seeded schedules of a large one | A workload: hundreds of clients, distributions of waits |
| `drive` | The model's clients against a real server | Asking the same question of WireLab, Go, nginx or Kestrel |

Vigil is one program, about 3,300 lines of [Blood](src) plus tests, with no packages beyond Blood's standard library. It knows no protocol. HTTP is [a module written in Vigil](models/http.vigil) that other files `use`. Nothing in this folder reads a file outside it.

```sh
cd vigil
blood test src/vigil_tests.blood   # 37 tests
blood build -o bin/vigil
bin/vigil check models/*.vigil models/classics/*.vigil    # 17 models, 50 scenarios, about 6 s
./check-servers.sh                 # real servers; needs Go
```

## What does a whole program look like?

This is [models/classics/detector.vigil](models/classics/detector.vigil) in full, apart from its header comment.

```
tick 1ms

policy timeout  = 5ms
policy attempts = 2

chan ping[] delay 0ms..2ms
chan pong[] delay 0ms..2ms

proc Node(id) daemon
  loop
    wait request
      owner node
      holds nothing
      on recv ping[id] as n
        send pong[id] <- n
      forever "a node serves pings for as long as it lives"

proc Detector(id)
  for n in 1..attempts
    send ping[id] <- n
    asked = now
    loop
      wait answer
        owner detector
        holds nothing
        on recv pong[id] as got
          if got == n
            mark alive(id)
            done
        within timeout since asked       -- a stale answer does not extend the wait
          break
  mark suspected(id)

finally a_live_node_is_not_suspected: count(suspected) == 0

scenario "timeout above the slowest round trip"
  spawn Node(1)
  spawn Detector(1)
  expect holds

scenario "timeout below it"
  let timeout = 3ms
  spawn Node(1)
  spawn Detector(1)
  expect violates a_live_node_is_not_suspected
```

| Line | Meaning |
| --- | --- |
| `policy` | A decision HTTP leaves to the server, with a name. A scenario overrides it with `let`. |
| `chan ... delay 0ms..2ms` | Every message takes 0, 1 or 2 ms. All are tried. |
| `proc` | A process. `daemon` means it may still be waiting when the run ends. |
| `wait` | The only blocking construct. Arms are tried top to bottom. |
| `mark` | A named, timestamped event, recorded by the process that ran it. |
| `finally` | A property of the quiet state at the end. |
| `scenario` | Who takes part, which policies change, and the expected verdict. |

## What does it look like when something goes wrong?

[ninth.vigil](models/ninth.vigil) puts three clients on a three-place listener from the HTTP module. Each has sent the first byte of its next GET and paused. A fourth client arrives with a complete GET.

```
ok   as many places as workers: the newcomer waits outside
     124 states, 1 final states; expected to violate admitted, first_reply
     dispatched: worst case 0ms of 1ms allowed
     admitted: worst case 111ms of 10ms allowed
     first_reply: worst case 111ms of 100ms allowed
ok   more workers do not help
     admitted: worst case 111ms of 10ms allowed
ok   one spare place, same workers
     admitted: worst case 0ms of 10ms allowed
```

`dispatched` never moves. The wait is outside the listener, and five more workers leave it where it was. With the measured sizes (`-D places=8 -D workers=8 -D owners=8 -D rounds=41`) the model's wait is 1,221 ms without a spare place and 0 ms with one. The [Blood measurement](../tests/server/admission/handover/window/first_accept/README.md) found over a second and under 7 ms.

[continue.vigil](models/continue.vigil) has a server that reads the body before granting `100 Continue`.

```
✗ stuck: Client(1, false) still waiting and nothing can ever happen again
   Server(1) in wait body_unbounded: owner worker; holds worker; advanced by recv up[1]; deadline never
   Client(1, false) in wait permission_unbounded: owner client; holds nothing; advanced by recv down[1]; deadline never
   each waits for the next: Server(1) → Client(1, false) → Server(1)
```

The same broken server passes the scenario where the client sends everything in one write.

## Which lesson does each model cover?

| Report lesson | Model | What the scenarios show |
| --- | --- | --- |
| 1. Multiple clocks | [clocks.vigil](models/clocks.vigil) | A late server timer and a paused observer both break the end-to-end deadline by 400 ms. Two single-clock deadlines tell them apart. |
| 2. Several dimensions | [ninth.vigil](models/ninth.vigil), [turns.vigil](models/turns.vigil) | Every reply is correct and one client waits 111 ms outside. A busy client keeps the only worker while another is overtaken. |
| 3. Unspecified policy | every `policy` line | Places, budgets, who is evicted and how long a worker stays are named values. A scenario changes one and reruns. |
| 4. Keep-alive | [reuse.vigil](models/reuse.vigil), [slow.vigil](models/slow.vigil) | Three broken builds pass identical GETs. Each is caught by exactly one changed field or write boundary. Reversed eviction passes a count of survivors and fails on who survived. |
| 5. Ownership | [credit.vigil](models/credit.vigil) | All upload credit is back while resident memory is over the ceiling. Gating on resident memory fixes that and makes the next upload wait 190 ms. |
| 6. Verification limits | [continue.vigil](models/continue.vigil) | Neither side sends the next byte. With a client that gives up after a second, the exchange completes and still misses its deadline tenfold. |

Two things came out of the tool that we did not put in. The first draft of the `100 Continue` client waited only for `100`, so a `408` left it waiting forever, and the check said so. In `turns.vigil`, limiting a worker to two requests per connection did not stop the overtaking: the busy connection handed the worker back and took it again before the waiting one ran. It needed the pool to serve waiters in arrival order (`fifo`).

## How does it run?

[tour.vigil](models/tour.vigil) has one worker and two clients, and each of its four scenarios switches on one more source of nondeterminism: time alone, a race, network delay, scheduler lag. `bin/vigil run models/tour.vigil --scenario 2 --seed 4` prints one schedule as a timeline, and another seed picks another.

- **Time is virtual and discrete.** `tick 1ms` sets the unit. Nothing takes time unless the program says so with `sleep`, a deadline, a delivery delay or scheduler lag.
- **A step is atomic.** A process runs from one wait to the next. Processes that can run at the same instant run in every order. `yield` adds an interleaving point.
- **Scheduler lag.** `lag Reader 0ms | 400ms` lets the scheduler run a `Reader` at once or 400 ms after its event arrived, each time it wakes. This is the "waiting for a thread to run" segment of the report's first diagram. A process that reaches a wait whose event is already there continues without lag.
- **Delivery delay.** `chan down[] delay 0ms | 2ms` tries both for every message, and `0ms..2ms` tries every tick between. A channel keeps its order.
- **Arms are tried top to bottom.** When a process wakes late and both its data and its deadline are ready, the first one listed wins. That ordering is a policy, and here it is written down.
- **Resources are counted.** A process takes from a `pool` only in a wait and must `give` back what it took. At every wait the tool compares what the process holds with what the wait declares. Ending with something in hand is a `leak`.
- **`check` is exhaustive within the scenario.** It explores breadth first, so a counterexample is a shortest one. `run --seed N` follows one sampled schedule instead. A scenario that says `sample N` is too large to explore, and `check` runs `N` seeds of it.
- **Exhaustive search does not scale with symmetric clients.** A hundred processes that can all run at the same instant have too many orders. `simulate` handles 400 processes; `check` is for a handful.

## What does the runtime simulate of the operating system?

| Concept | In Vigil | What it stands for |
| --- | --- | --- |
| Time | A virtual clock in ticks; `sleep`, `within`, `now` | Elapsed time, timers, deadlines |
| Scheduling | Every order of processes that can run at one instant; `lag PROC ...` | A thread that is ready and has not been run yet |
| Threads and cores | `pool core = N` and `work D` | A thread needs a processor for `D`. With fewer cores than threads it waits in a run queue. |
| Socket buffers | `chan NAME[] cap N` and `on send` | A writer blocks when its peer has stopped reading |
| The network | `chan ... delay LO..HI` | Delivery takes time, and order on one connection is kept |
| Counted resources | `pool`, `take`, `give`, `fifo` | Connection slots, worker threads, descriptors, memory credit |
| Queues with no deadline | a `wait ... forever` on a pool | The accept backlog |
| Reclaimed memory | a process that returns units after a delay | Pages freed by the program and still resident |

[os.vigil](models/os.vigil) has five threads and a 4 ms request.

```
ok   five requests a millisecond apart, five threads, five cores
     received_soon: worst case 4ms of 7ms allowed
ok   the same on two cores: threads queue for a processor
     received_soon: worst case 8ms of 7ms allowed
   ✗ received_soon: sent(9) at 4ms → received(9) must take at most 7ms; it had not happened 8ms later
    where the time went:
           3ms  Conn(7, 1) was computing on a core
           3ms  Conn(9, 1) was computing on a core
ok   one thread, and a reader that takes 30 ms a part
     started_soon: worst case 119ms of 5ms allowed
ok   a socket buffer that holds the whole reply frees the thread
     started_soon: worst case 3ms of 5ms allowed
```

In the third scenario a client reads one part every 30 ms from a socket that holds two. The thread writing to it blocks, and a second client waits 119 ms for that thread. With a buffer that holds all six parts the thread is free after 4 ms.

Not simulated: preemption and time slices (`work` runs to completion on its core), priorities, a crash or restart of a process, lost or reordered packets, clocks that disagree with each other, file systems and page faults.

## How do I simulate a workload?

[workload.vigil](models/workload.vigil) has 200 keep-alive clients. Each picks when to connect, how many requests to make, how long to think before each, and whether to send its head in two writes. The listener has 32 places, 8 workers, an idle timeout and a head timeout. That is far too many schedules to enumerate, so each scenario says `sample 20` and `check` runs 20 seeds of it. `simulate --seeds N` runs more.

```
$ bin/vigil simulate models/workload.vigil --seeds 20
ok   200 clients, 32 places, 8 workers
     20 seeds from 0: 20 with every property holding; expected to hold
     up to 400 processes and 2246ms of simulated time per seed; 109885 steps and 31704 marks in all
     admitted: 4000 waits; median 0ms, p90 0ms, p99 0ms, longest 0ms; 50ms allowed
     answered: 11852 waits; median 5ms, p90 8ms, p99 27ms, longest 28ms; 100ms allowed
     pool place: at most 19 of 32 held
     pool worker: at most 6 of 8 held
ok   the same clients on 4 places
     admitted: 4000 waits; median 499ms, p90 861ms, p99 1114ms, longest 1230ms; 50ms allowed
   ✗ admitted (as expected) in 20 of 20 seeds; first in seed 0: connect(112) at 127ms → accepted(112) must take at most 50ms; it took 58ms
       replay: vigil run models/workload.vigil --scenario 2 --seed 0
```

A seed fixes every arrival, choice, delivery delay, scheduler lag and order of execution. The same seed gives the same run on any machine, and `run --seed` prints it as a timeline. Twenty seeds of the three scenarios take about four seconds.

The third scenario lets clients think for up to 250 ms against a 200 ms idle timeout. In every seed some request crosses the server's close on the wire and is never answered. That is the keep-alive race in [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5).

## How do modules work?

```
use "http.vigil"
```

brings in everything that file declares: policies, pools, chans, procs, properties, mutants and its `wire`. Two things stay behind: the module's scenarios, and anything it marks `local`. Those are the module's own checks, and they run when you `check` the module itself.

A file may restate a module's `policy` or `chan` to change the default. Nothing else can be declared twice.

[http.vigil](models/http.vigil) is the listener: places, workers, an idle timeout, a head timeout, and one `Conn` process per connection. [workload.vigil](models/workload.vigil) uses it and adds 200 clients. [ninth.vigil](models/ninth.vigil) uses it with three places and no handler time, and gets the same 111 ms and 1,221 ms it got when it carried its own copy of the listener.

```
tick 1ms
use "http.vigil"

policy places  = 3               -- restated: a small listener
policy service_max = 0ms

proc Newcomer(id)
  sleep 10ms
  mark attempt(id)
  spawn Conn(id)                 -- from the module
  send up[id] <- (1, "GET")
  ...
```

The path is relative to the file that says `use`, and both files must count time in the same `tick`.

## Can it drive a real server?

Yes, for the client side, and the tool still knows no protocol. It can open a TCP connection, write bytes and read bytes. What the bytes are comes from the model. The HTTP module says:

```
wire
  open    connect -> accepted
  request sent -> answered
  write   "GET / HTTP/1.1\r\nHost: vigil\r\n\r\n"
  reply   head "\r\n\r\n" length "content-length:"
  tally   9 3                    -- group replies by their status code
```

| Line | Meaning |
| --- | --- |
| `open A -> B` | A client records `A` when it opens a connection and `B` when it is open |
| `request C -> D` | It records `C` when it asks and `D` when the whole reply has arrived |
| `write` | The bytes of one request |
| `reply head H length F` | A reply's head ends with `H`; the field `F` in it gives the length of what follows |
| `reply ends D` | Or: a reply ends at the delimiter `D`, for a protocol of lines |
| `tally AT LEN` | Count replies by the `LEN` bytes at offset `AT` |

`drive` takes one seeded run of the model as the workload: which client connects when, how many requests it makes and how long it pauses before each. It does exactly that on real sockets against `127.0.0.1`, records the same marks with real timestamps, and checks them with the model's `deadline`, `fair` and `leads` properties.

```
$ bin/vigil drive models/workload.vigil --seed 0 --port 18181 --out go.trace
200 clients, 32 places, 8 workers · seed 0 · against 127.0.0.1:18181
     workload from the model: 200 connections, 586 requests over 2098ms
     replies tallied "200": 586
ok   127.0.0.1:18181: every property holds
     admitted, at most 50ms
       model: 200 waits; median 0ms, p90 0ms, p99 0ms, longest 0ms
       trace: 200 waits; median 0.0ms, p90 0.1ms, p99 0.1ms, longest 0.1ms
     answered, at most 100ms
       model: 586 waits; median 5ms, p90 7ms, p99 26ms, longest 27ms
       trace: 586 waits; median 0.2ms, p90 0.3ms, p99 0.4ms, longest 0.5ms
```

[check-servers.sh](check-servers.sh) builds [a Go server](fixtures/gosrv) and checks each verdict. With `WIRELAB_C_SERVER` set it drives WireLab's C17 server too.

| Server | Scenario | Verdict on the real server |
| --- | --- | --- |
| Go `net/http` | 200 clients, seeds 0 to 2 | Every property holds. 586 replies in seed 0, all 200. |
| WireLab C17 `example` | the same | Every property holds. |
| Go with a 150 ms handler | the same, seed 0 | `answered` fails 586 times. |
| Go with a 100 ms idle timeout | clients that think up to 250 ms | Requests meet a closed connection. `every_request_answered` fails, as the model's own scenario does. |
| Go with its default idle timeout | the same | Every property holds. |

The last two rows are one workload and one server with one policy changed. This is the report's closing question in a form that runs.

`--out` saves the run as a trace, and `judge` gives the same verdict on it later. `plan` prints the workload as plain lines for a driver of your own.

Limits today:

- `drive` plays the clients only. The server's places, workers and timeouts are whatever the real server has; the model's values for them are not imposed.
- A wire has one request and one way to frame a reply. It cannot yet say "write half a request and pause" or "wait for an interim reply", so the ninth-client and `100 Continue` scenarios do not reach a real server. The two-write clients in the workload send one write here.
- A reply must carry its length or end at a delimiter. A chunked reply stops the run with a message.
- `connect -> accepted` measures the TCP handshake, which the kernel completes before the server accepts. A full listener shows up in `answered`, not `admitted`.
- `always`, `finally` and `assert` read the model's state and are not checked against a real server.
- The driver is one thread that polls its sockets, so its timestamps carry up to about 0.1 ms of delay.
- These are runs on one shared machine over loopback. They show the verdicts, not how fast the servers are.

## How do we know the simulator is right?

These are the outputs to look at, from strongest to weakest.

| Evidence | What it shows | Where |
| --- | --- | --- |
| A queue with a known answer | One worker, arrivals every 3 ms, 5 ms of service: client `k` must wait exactly `2k` ms. Each of 100 clients asserts its own number, under every seed. | [queue.vigil](models/classics/queue.vigil) |
| Sampling against exhaustive search | For every scenario small enough to explore (46), 40 sampled runs each: no sampled run reports a violation the exhaustive search rules out, and every clean sampled run ends in a state the search also reached. | `vigil_tests.blood` |
| Coverage | 200 seeds of the two-client race reach all 8 final states the exhaustive search finds. | `vigil_tests.blood` |
| Measured servers | The ninth-client model gives 1,221 ms at eight places. The two traced Blood runs measured 1,240 ms and 1,039 ms to accept. With a ninth place the model gives 0 ms and the runs 0.2 and 0.4 ms. | [ninth.vigil](models/ninth.vigil), [measurement](../tests/server/admission/handover/window/first_accept/README.md) |
| Recorded trials | The clock deadlines give the recorded verdict on 27 of 27 .NET trials. | `judge` |
| Real servers | The verdicts in the table above, including two that must fail. | `check-servers.sh` |
| Broken simulators | Five deliberate breaks of the tool, each caught by the tests: an explorer that tries one order, a deadline check that ignores unfinished waits, a sampler that always runs the first process, a clock one tick fast after a sleep, and a `fifo` pool that ignores order. | by hand; not automated |
| Broken models | Two mutants of the workload model are caught in every scenario by sampling. | `mutants` |
| A second implementation | Byte-identical output from the Blood build and the removed Python prototype on the seven report models, before and after the property checker was rewritten for speed. | by hand |

The ninth-client agreement is not a prediction. The model's 41 rounds and 30 ms pause were read from the experiment's description, so the match shows the model computes that arithmetic correctly and that nothing else contributed much.

What none of this shows: that a model matches a server's code. A model is only as faithful as its author made it, and a driven run is the only check on that today.

## What can a property say?

| Property | Asks | Report dimension |
| --- | --- | --- |
| `assert` in a process | Did this reply answer this request? | Protocol, framing |
| `always NAME: expr` | Does this hold in every reachable state? | Safety |
| `leads NAME: from a to b` | Is every `a` followed by its `b` before the run ends? | Liveness, up to the horizon |
| `deadline NAME: from a to b within D` | And within `D`? Reports the worst case found. | Timeliness |
| `fair NAME: from a to b overtaken at most N` | How many later arrivals were served first? | Fairness |
| `finally NAME: expr` | Once everything is quiet, is this true? | Recovery |
| `stuck`, `unfinished`, `leak`, `holds` | Built in. | Lifecycle, ownership |

`a` and `b` are marks. A deadline pairs each `a` with the first later `b` that has the same arguments. Because a mark belongs to the process that ran it, a deadline between two marks of one process is on one clock, and one between a server mark and a client mark visibly crosses two.

There is no unbounded "eventually". A fair scheduler can run a worker after ten seconds, so a liveness result without a number does not protect a one-second budget. Every run ends in quiet or at the `horizon`.

## How do broken builds fit in?

`mutant NAME "description"` declares a deliberate mistake and `broken NAME` tests for it in a process. A scenario can switch mutants on with `scenario "..." with NAME`. `mutants` runs every clean scenario against every mutant.

```
$ bin/vigil mutants models/reuse.vigil
  stale_target: the route resolved for the first request is reused for later ones
    PASSES      three identical GETs
    caught by   change the target: /a /b /a: assert
    PASSES      change Host: x y x
    PASSES      two requests in one write
```

A scenario also states what it expects: `expect holds` or `expect violates a, b`. The check fails if the set of violations differs in either direction, so a negative control that stops failing is itself a failure.

## Can it judge a run recorded elsewhere?

Yes. `judge` applies the `deadline`, `fair` and `leads` properties of a model to marks from any source. A trace file is plain text.

```
trace "trial 2, held: observer"
  expect violates observed_on_time, seen_soon
  armed(1) 296939381262371
  cancelled(1) 296941789207549
  seen(1) 296942243592655
```

```
$ bin/vigil judge models/clocks.vigil traces/reader_clock.trace --unit ns
ok   trial 2, held: observer: violates observed_on_time, seen_soon (as recorded)
       seen_soon: cancelled(1) at 2407.9ms → seen(1) must take at most 300.0ms; it took 454.4ms
ok   trial 3, held: server: violates observed_on_time, server_on_time (as recorded)
       server_on_time: armed(1) at 0.0ms → cancelled(1) must take at most 2450.0ms; it took 2822.6ms
```

[traces/reader_clock.trace](traces/reader_clock.trace) holds three timestamps from each of 27 recorded .NET trials in WireLab. The three deadlines in [clocks.vigil](models/clocks.vigil) give the expected verdict on all of them: nine clean, nine with the observer held, nine with the server timer held. The model's two lag scenarios violate the same pairs.

## How does it compare with other verification languages?

Four standard examples from other tools are in [models/classics](models/classics). Each gives the verdict its original gives.

| Origin | Example | In Vigil | Result |
| --- | --- | --- | --- |
| TLA+ and TLC | Die Hard water jugs | [diehard.vigil](models/classics/diehard.vigil): `choose` as the next-state relation, `always` as the invariant | The invariant "never 4 gallons" fails. The shortest counterexample is the six-move solution. |
| Promela and SPIN | Peterson's mutual exclusion | [peterson.vigil](models/classics/peterson.vigil): shared variables, `yield` between statements, `on when` as a guard | Holds over all interleavings. Without the turn both wait forever. With test-then-set both get in. |
| Timed automata, UPPAAL | Fischer's protocol | [fischer.vigil](models/classics/fischer.vigil): `sleep`, a write that takes 0 to 2 ms | Safe when the pause exceeds the slowest write. Unsafe when they are equal. |
| P | Failure detector with timers | [detector.vigil](models/classics/detector.vigil): machines, queues with delay, `within ... since` | A live node is never suspected at a 5 ms timeout. It is at 3 ms. |

| Capability | TLA+ / TLC | SPIN | UPPAAL | P | Lean 4 | Vigil |
| --- | --- | --- | --- | --- | --- | --- |
| Every interleaving at a bound | yes | yes | yes | sampled or bounded | no | yes |
| Shortest counterexample trace | yes | optional | yes | no | no | yes |
| Deadlock found without being asked | yes | yes | yes | yes | no | yes, with who waits for whom |
| Deadlines as part of the model | by hand | by hand | yes | timers, untimed | by hand | yes |
| Worst-case time reported | no | no | yes | no | no | yes |
| Scheduler lag and delivery delay as inputs | by hand | by hand | by hand | no | by hand | yes |
| Resources with one holder, checked | by hand | by hand | by hand | no | by proof | yes, on the states reached |
| Every blocking point must state a deadline or "forever" | no | no | no | no | no | yes |
| Deliberately broken variants with expected verdicts | no | no | no | no | no | yes |
| Same property over a recorded trace | no | no | no | no | no | yes |
| Proof for every input and every size | TLAPS | no | no | no | yes | **no** |
| Refinement between two specifications | yes | no | no | no | yes | **no** |
| Arbitrary temporal formulas, fairness assumptions | yes | yes | subset | yes | by hand | **no**: five fixed forms and a horizon |
| Dense time | no | no | yes | no | by hand | **no**: ticks |
| State-space reduction (partial order, symmetry) | symmetry | both | zones | no | not applicable | **no** |
| Sets, functions, quantifiers as data | yes | no | limited | yes | yes | **no**: integers, strings, tuples, tables |

So Vigil is not a superset of these tools, and this page does not claim it is. It covers the kind of question we used TLC for in this project, adds time, resources, blame and broken builds as language features, and cannot prove anything about every input or every size. The [Lean proofs](../lean) and [TLA+ models](../tla) keep their jobs.

## How does it compare with Rattle's proof language?

Rattle's proof language attaches a contract to a total function, and the compiler checks it for every input.

```
#[total]
pub fn remaining(limit: u64, elapsed: u64) -> u64
    ensures { limit ≤ elapsed → result ≡ 0 }
    ensures { elapsed < limit → result ≡ limit - elapsed }
```

That is [WireLab's deadline arithmetic](../src/rattle/clock/src/lib.rt). The contract holds for all 2^128 pairs of inputs, and it is checked on the function that ships. Vigil has nothing like either of those.

What the contract cannot say is in [WireLab's own account of it](../evidence/NATIVE.md): "A verdict alone cannot tell whether the caller supplies the right state, preserves every occurrence, or acts on the result. Socket I/O remains unconfined." Nothing in a contract mentions a second process, an order of events, or a moment in time. Those are all Vigil has.

| | Rattle contract | Vigil |
| --- | --- | --- |
| Subject | One total function | Processes, queues, pools and a clock |
| Statement | `requires` and `ensures` over arguments and result | Five answers on every wait; properties over marks and state |
| Inputs covered | All of them | The ones a scenario lists or a seed draws |
| Sizes covered | All | The ones a scenario states |
| Checked against | The source that is compiled and shipped | A model someone wrote; a real server only from outside, through `drive` |
| Time | A number passed in | Virtual clock, deadlines, scheduler lag, delivery delay |
| Concurrency | None | Every interleaving of a small scenario, or sampled ones of a large one |
| Who waits for whom | Not expressible | Found without being asked |
| When it fails | The build is refused, with the clause | A named violation with a timeline and where the time went |
| Deliberate mistakes | Kept outside, as changed sources that must be refused | `mutant` in the language, with the scenario expected to catch it |

The two meet at one decision. [grant.step](../src/rattle/grant/src/lib.rt) decides whether a server may send another interim reply, with ten `ensures` clauses. [contract.vigil](models/classics/contract.vigil) restates the function and the same ten clauses. Vigil tries 324 inputs where Rattle covers every `usize`. Remove the limit on earlier replies and Vigil reports the clause `16 ≤ seen → result ≡ 2`, as Rattle would, but only because 16 and 17 were on its list.

[continue.vigil](models/continue.vigil) is the other half. With that decision correct for every input, a server that asks it after reading the body instead of before leaves both sides waiting. No clause of the contract is false in that run.

So they do not compete. A Rattle contract is the stronger statement about a decision. Vigil is a statement about what happens around decisions. A natural join, not built: let a Vigil process call a Rattle total function for its decisions, so the model and the server share that code and its proof.

## What does this establish?

Using the terms in [CONTRIBUTING.md](../CONTRIBUTING.md#what-does-the-evidence-establish):

- **Model checked.** Each explored scenario's expectation holds over every schedule of that scenario: the listed lags, delays and choices, at the stated sizes, up to the horizon. The largest explores 2,907 states. The three workload scenarios are sampled, 20 seeds each, and that is a test, not a model check.
- **Tested.** [vigil_tests.blood](src/vigil_tests.blood) has 37 tests of the tool. [How do we know the simulator is right?](#how-do-we-know-the-simulator-is-right) lists what they and the other checks show.
- **Cross-checked once.** A Python prototype came first. Before it was removed, the Blood build and the prototype printed byte-identical output for `check --full`, `mutants` and `explain` on the seven report models (21 outputs). `yield`, delay ranges, sampling, modules, `drive` and the classics came after and have no second implementation.
- **Connected.** The clock deadlines to the recorded .NET trials through `judge`, and the workload's client side to Go and the C17 server through `drive`. The other models are not connected to any build. They restate results measured elsewhere in this repository and do not add evidence about C#, Blood, Rattle or C17.

Built and run here with Blood 0.0.19 and Clang 18.1.3 on Linux x64. The repository pins Clang 19.

Known limits:

- `owner` is a label. It appears in reports and in `waiting(label)`. Nothing checks it.
- Holdings are checked in the states a scenario reaches, not by a type system.
- Lag and delay take the listed values and ranges only.
- There is no state reduction. The eight-place listener's 2,857 states take under a second, and symmetric clients multiply the count quickly.
- `credit.vigil` treats the allocator as a fixed delay. `turns.vigil` treats a handoff as a fixed cost.
- No model here takes the measurements' place. A model can say that a spare place removes the wait. Only the run on Blood says what the wait was.

## Language reference

```
tick 1ms                                   -- time unit; durations are 5ms, 2s, 250us
policy NAME = expr                         -- a named decision; `let` in a scenario overrides it
pool NAME = expr [fifo [when expr]]        -- counted resource; fifo serves the longest waiter first
chan NAME[] [cap N] [delay D | D | LO..HI] -- ordered queues, one per key; cap bounds each
var NAME = expr                            -- shared variable
map NAME                                   -- shared table: NAME[k] = v, del NAME[k]
mutant NAME "what is broken"
use "other.vigil"                          -- a module; `local` in front of a declaration keeps it home
wire                                       -- the client's side on a real connection, for `drive`
  open MARK -> MARK      request MARK -> MARK      write "bytes"
  reply head ".." [length "field:"] | reply ends ".."      tally AT LEN

proc NAME(params) [daemon]                 -- a daemon may still be waiting when the run ends
  x = expr            if / else            loop / while expr / for i in a..b / break
  send CH[k] <- expr  give POOL [n]        mark NAME(args)
  assert expr "why"   choose x in {a, b}   choose x in a..b
  spawn NAME(args)    sleep D              yield              done
  work D                                   -- D of processor time on one of `pool core`
  wait NAME
    owner LABEL
    holds POOL [* n], ... | nothing
    on recv CH[k] as x | (x, y, _) [if expr]
    on take POOL [n]
    on send CH[k] <- expr                  -- room in a chan that has a cap
    on when expr
    within D [since expr]                  -- or: forever "reason"

deadline NAME: from MARK[(args)] to MARK within D
fair     NAME: from MARK to MARK overtaken at most N
leads    NAME: from MARK to MARK
always   NAME: expr
finally  NAME: expr

scenario "title" [with MUTANT, ...]
  let POLICY = expr     lag PROC D | D     delay CHAN D | D     horizon D     sample N
  spawn NAME(args)      for i in a..b
  expect holds | expect violates NAME, ...
```

Values are integers, booleans, strings, `none` and tuples. `now` is the current time. Functions: `free`, `held`, `cap` and `mine` for pools; `size`, `has`, `oldest` and `newest` for maps; `count(mark)`, `seen(mark, args)`, `waiting(owner)`, `pending(chan)`, `min`, `max`. Comments start with `--`. A string may escape `\r`, `\n`, `\t`, `\"` and `\\`.

Commands: `check`, `run`, `simulate`, `drive`, `plan`, `explain` (the five answers for every wait), `mutants` and `judge`. Options: `--scenario N`, `--seed S`, `--seeds N`, `--port P`, `--out TRACE`, `--broken NAME`, `-D POLICY=TICKS`, `--full`, `--max-states N`, `--unit ns|us|ms|s|tick`. Exit status is 0 when every expectation was met, 1 when one was not and 2 for a program that could not be run.

| Source | Contents |
| --- | --- |
| [lex.blood](src/lex.blood) | Lines, indentation, tokens |
| [ast.blood](src/ast.blood) | Program structure and the expression parser |
| [compile.blood](src/compile.blood) | Procs to instructions, and the static five-question check |
| [model.blood](src/model.blood) | State, one process step, the scheduler, the seeded sampler |
| [explore.blood](src/explore.blood) | Properties, exhaustive search, sampled runs, the report |
| [plan.blood](src/plan.blood) | The client side of a seeded run |
| [drive.blood](src/drive.blood) | That plan on real TCP connections, framed as the model's `wire` says |
| [main.blood](src/main.blood) | Commands, and loading a file with the modules it uses |

## What would make it useful beyond this experiment?

1. Give the wire more verbs: a partial write and a pause, a body, a wait for an interim reply. Then the ninth-client and `100 Continue` scenarios reach real servers.
2. Drive C#, Blood, Rattle, Kestrel and nginx as well as Go and C17.
3. Turn an exhaustive counterexample into a schedule that [the scripted transport](../spec/SIMULATION.md#how-does-the-test-control-the-server) can replay inside a real build, where the server's side of the order matters.
4. Write one policy block per production server from the [pinned sources](../comparison/README.md#production-server-sources), and run the same scenarios under each.
5. Store states compactly and skip orders that cannot differ, so the eight-place listener with real client counts is routine.
6. Move the remaining models onto the HTTP module. Seven still carry their own small server.
7. Let a process call a Rattle total function, so a model's decisions are the server's proved ones.
