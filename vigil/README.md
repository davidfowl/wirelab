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
| `observe` | One schedule, accounted for exactly | Seeing where every millisecond went, and why |
| `judge` | Marks recorded from a real run | Holding a real server to the same properties |
| `vectors` | What a function of the spec returns for the inputs the file lists | Asking the spec from an implementation's own tests |

**The goal is verification.** A Vigil file is a specification that runs. It says what a system must do while things wait, and each scenario states the outcome it expects. Anyone can then write the real thing in the language of their choice and hold it to the same file.

There are three layers, and only the first is fixed.

| Layer | What it is | Can it be replaced? |
| --- | --- | --- |
| The language | Processes, `wait` with its five answers, queues, counted pools, a clock, properties | No. About 4,700 lines of [Blood](src), no packages beyond Blood's standard library. |
| [std](std) | Facts written in Vigil: what a processor is, what a thread per connection means, what an event loop means, an HTTP listener | Yes. Each is a module. Use another file, or supply a routine of the same name. |
| [models](models) | Clients, policies and scenarios with expected outcomes | They are yours. |

The language has no operating system under it and none in it: no socket, no thread, no processor. Those are facts a model states. Nothing in this folder reads a file outside it.

It is hermetic. The program is given files, its arguments and standard output, and nothing else: no clock, no network, no randomness, no other process. The Blood compiler enforces that, because `main` provides only those three services. The same files and the same seed give the same bytes of output on every run.

```sh
cd vigil
blood test src/vigil_tests.blood --release   # 74 tests
blood build -o bin/vigil
bin/vigil check std/*.vigil models/*.vigil models/classics/*.vigil
```

## How do we use it in WireLab?

Alongside the others. [Lean](../lean) and [Rattle's contracts](../evidence/NATIVE.md) prove a decision for every input. [TLC](../tla) explores orders of events. Vigil is for rules about what happens while something waits, where the server's choices need a name, a value and a consequence. [CONTRIBUTING.md](../CONTRIBUTING.md#how-do-i-check-a-rule-about-waiting) says how to add one and what it counts as, and it runs in [the fast checks](../docs/guide.md#fast-checks-on-main).

| WireLab asks | In | Vigil scenario | Checked against a build? |
| --- | --- | --- | --- |
| When must a reader stop, on whose clock? | [SHUTDOWN.md](../spec/SHUTDOWN.md), [reader_clock](../tests/server/shutdown/reader_clock/README.md) | [clocks.vigil](models/clocks.vigil) | Yes: 27 recorded .NET trials |
| What is each client owed when a server stops? | [SHUTDOWN.md](../spec/SHUTDOWN.md) | [shutdown.vigil](models/shutdown.vigil) | Yes: [five recorded stops each of C17, Blood, C# and Rattle](../tests/server/shutdown/vigil/README.md), and five controls each. |
| Which request survives when the listener fills up? | [CONNECTIONS.md](../spec/CONNECTIONS.md), [first_accept](../tests/server/admission/handover/window/first_accept/README.md) | [ninth.vigil](models/ninth.vigil), [slow.vigil](models/slow.vigil), [workload.vigil](models/workload.vigil) | Compared with two traced Blood runs |
| Can one arrival close two idle connections? Can an owner return after a handover? | [CONNECTIONS.md](../spec/CONNECTIONS.md) | [refill.vigil](models/refill.vigil), [return_window.vigil](models/return_window.vigil) | Yes, [12 counts and 16 client timelines from native Blood builds](../bench/blood/current_refill/). |
| How much body may a listener admit, and does the memory come back? | [CONNECTIONS.md](../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit) | [credit.vigil](models/credit.vigil) | No |
| May another upload use the credit while a final write is pending? | [C# shared budget](../tests/library/csharp/BodyBudgetChecks.cs) | [response_credit.vigil](models/response_credit.vigil) | [C# completion and cancellation](../bench/deployment/footprint/idle/session/after_fields/vigil/) on stock, a split loop and an early-release control. |
| Does rearming an accept release the previous socket reference? | [C# after drain](../bench/deployment/footprint/after_drain/) | [previous_peer.vigil](models/previous_peer.vigil) | [Sixteen traces](traces/previous_peer.trace) from three heap snapshots per process. Stock restores admission but misses the reference target. |
| Can a server skip the drain after sending FIN? | [C# close probes](../bench/deployment/footprint/after_drain/eof/) | [drain_eof.vigil](models/drain_eof.vigil) | [Six sequences](../bench/deployment/footprint/after_drain/eof/trials.jsonl) distinguish confirmed receive EOF from readiness. A mistaken skip fails the required drain. Ticks encode order. |
| Can a producer retry after a failed write? | [Rattle response writer](../tests/library/writer_retry/) | [writer_retry.vigil](models/writer_retry.vigil) | [Four native traces](traces/writer_retry.trace) check refusal, transport calls, completion, reuse and the first failure reported. |
| Which failures trigger an accept retry? | [C# slot handoff](../bench/deployment/footprint/after_drain/handoff/) | [accept_retry.vigil](models/accept_retry.vigil) | [Counters at drain](../bench/deployment/footprint/after_drain/handoff/retry.trace) for a session setup failure, stock, scoped local and missing filter. The pre-accept case is model-only. |
| Does a readiness report require an idle buffer? | [C# idle waits](../bench/deployment/footprint/idle/retry/) | [idle_retry.vigil](models/idle_retry.vigil) | [Linux watch traces](traces/idle_retry.trace), [reload](traces/idle_retry_reload.trace) and [shared wait](traces/idle_retry_common.trace) for reuse, EOF and graceful stop. Stock misses the empty destination target in all three. |
| Did the reader need help to answer the next GET? | [TLC schedule on loopback](../bench/deployment/footprint/idle/retry/race.py) | [idle_race.vigil](models/idle_race.vigil) | [Sixteen runs](traces/idle_race.trace) returned 200. Only the eight altered readers needed a second notification. [Two inductive checks](../bench/deployment/footprint/idle/retry/model.md#what-about-repeated-notifications) cover any number of notifications in the model. |
| Can a short wave miss its target because the previous one ran late? | [Driver clock and GC observations](../bench/deployment/footprint/residency/pauses/) | [pacing.vigil](models/pacing.vigil) | [Three driver traces](traces/pacing.trace) from the Native AOT trial. The [replay](../bench/deployment/footprint/residency/pauses/pacing.py) checks all 1,140 adjacent pairs. |
| Where did the last wave get by its deadline? | [Dispatch, handler entry and reply checks](../bench/deployment/footprint/residency/progress/) | [wave_progress.vigil](models/wave_progress.vigil) | [Four measured waves](traces/wave_progress.trace) at both clock bounds. [Replay](../bench/deployment/footprint/residency/progress/replay.py) checks all 1,152 waves at both bounds. |
| Does a client need to wait for the server to record its send return? | [Reply timing](../bench/deployment/footprint/residency/reply/) | [reply_progress.vigil](models/reply_progress.vigil) | [Paired GETs](traces/reply_progress.trace) include a client checking a reply first. [Replay](../bench/deployment/footprint/residency/reply/replay.py) checks 2,554 endpoint judgments. |
| Who sends the next byte? | [ContinuePipeline.md](../tla/ContinuePipeline.md) | [continue.vigil](models/continue.vigil) | No |
| Where does a request end, and whose reply is this? | [FRAMING.md](../spec/FRAMING.md), [PIPELINING.md](../spec/PIPELINING.md), [REQUEST-END.md](../spec/REQUEST-END.md) | [framing.vigil](models/framing.vigil), [reuse.vigil](models/reuse.vigil) | Framing: [every cut, in C#, Blood, Rattle and C17](../tests/framing/marks/README.md). Reuse: [four schedules in C#, Blood and C17](../tests/framing/reuse/README.md) and [native Rattle](../src/rattle/README.md#checking-connection-reuse). |
| Who holds a worker while a client is slow to take a large reply? | [CONNECTIONS.md](../spec/CONNECTIONS.md#what-if-a-handler-makes-its-reply-as-it-goes) | [pieces.vigil](models/pieces.vigil) | No |
| Who holds a worker while a handler takes a slow upload? | [CONNECTIONS.md](../spec/CONNECTIONS.md#what-if-a-handler-reads-its-upload-as-it-arrives) | [uploads.vigil](models/uploads.vigil) | No |
| Is a remembered socket timeout the real one? | [CONNECTIONS.md](../spec/CONNECTIONS.md#who-waits-for-a-quiet-connection) | [timeouts.vigil](models/timeouts.vigil) | No |
| When does the memory of large messages go back? | [CONNECTIONS.md](../spec/CONNECTIONS.md#does-returning-the-charge-return-the-memory) | [large_blocks.vigil](models/large_blocks.vigil) | No |
| Is the last worker available again? | [WORKER-RECOVERY.md](../spec/WORKER-RECOVERY.md) | [crash.vigil](models/crash.vigil), [restart.vigil](models/restart.vigil) | No |
| When can a client send again? | [CLIENT-EOF.md](../spec/CLIENT-EOF.md), [CLIENT-POOL.md](../spec/CLIENT-POOL.md) | [retry.vigil](models/retry.vigil) | No |

The scenarios were written from [the 27 December report](../docs/reports/2026-12-27/README.md), not derived from those pages line by line. The connection scenarios (`ninth`, `slow`, `credit`, `workload`) now carry the limits of [CONNECTIONS.md](../spec/CONNECTIONS.md), or say why a number differs. The others still have round numbers in places. Bringing those into line, and recording marks from a build so that the last column says yes, is the work that makes this evidence about WireLab's servers and not only about the design.

## How do I write my first scenario?

Take one rule and follow it through. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) lets a server close a connection that has been idle. It does not say how long, or idle since when. [idle.vigil](models/idle.vigil) is the finished file.

**1. Name the choice.** A number in the middle of a process is a decision nobody can find. A `policy` has a name, and a scenario can change it.

```
policy idle_budget = 50ms
```

**2. Write the wait, with all five answers.** The connection waits for a request. If none comes inside the budget, it closes.

```
proc Connection(id) daemon
  loop
    wait next_request
      owner listener
      holds nothing
      on recv up[id] as n
        send down[id] <- n
      within idle_budget
        mark closed(id)
        done
```

**3. Say what must be true.** A `mark` is an event with a time. Properties are written over marks.

```
deadline answered_promptly: from asked to answered within 5ms
finally  closed_once_idle:  count(closed) == 1
always   nobody_unanswered: count(unanswered) == 0
```

**4. Write a scenario that states its outcome**, and one for the edge. A client that thinks for 30 ms is inside the budget. One that thinks for 60 ms finds the connection gone, and the scenario says so.

```
scenario "three requests 30 ms apart: each is inside the budget"
  spawn Connection(1)
  spawn Client(1, 30ms)
  expect holds

scenario "three requests 60 ms apart: the connection has gone by the second"
  spawn Connection(1)
  spawn Client(1, 60ms)
  expect violates answered_promptly, nobody_unanswered
```

**5. Write the mistake beside it.** "Idle since when" has an easy wrong answer: since the connection opened. A `mutant` names it, and `broken` switches it on.

```
mutant counts_from_open "the idle time is counted from when the connection opened"
```

```
$ vigil check models/idle.vigil
ok   three requests 30 ms apart: each is inside the budget
ok   three requests 60 ms apart: the connection has gone by the second

$ vigil mutants models/idle.vigil
  counts_from_open: the idle time is counted from when the connection opened
    caught by   three requests 30 ms apart: each is inside the budget: answered_promptly, nobody_unanswered
    PASSES      three requests 60 ms apart: the connection has gone by the second
```

With the mistake, a client well inside the budget is closed on at 50 ms and its third request at 60 ms goes unanswered. `vigil check models/idle.vigil --broken counts_from_open` prints that timeline. The second scenario cannot tell the two servers apart, which is why a mistake needs a scenario chosen for it.

What this file is: a model, explored under every schedule, of one choice. To hold a server to it, record the same marks from a run and give them to `vigil judge`.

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
     113 states, 1 final states; expected to violate admitted, first_reply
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
| 5. Ownership | [credit.vigil](models/credit.vigil) | All upload credit is back while resident memory is over the ceiling. Gating on resident memory fixes that and refuses the next burst. |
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
- **Identical processes are interchangeable, when the model lets them be.** If a scenario starts processes that differ only in a whole number, `check` tries one of the orders that differ only in which is which, and prints how many ids it treated so. It makes those numbers opaque first. A model that calculates with one, orders them or compares one with a plain number is searched in every order instead. Five clients of the thread-per-connection design at one instant take 1,381 states, and 140,003 without this.
- **Exhaustive search is still for a handful.** Each further client multiplies the states by about four in the models we tried. `simulate` handles 600 processes.

## What does a correctness spec look like?

These four say what must be true, not how fast. Two are not about HTTP.

| Spec | The promise | What breaks it |
| --- | --- | --- |
| [shutdown.vigil](models/shutdown.vigil) | When a server is told to stop, work in hand finishes if it can within the grace period, every other client is told, nothing new starts, and the server is gone on time | Ending work at once; starting a request that arrived after stop; ending work at the deadline without telling its client. Each breaks a different promise. |
| [retry.vigil](models/retry.vigil) | A request that changes something is done at most once, though its server may die at any moment | A client that hears nothing and sends it again. The shortest way: the work, the death, the timeout, the work again. It is safe once the server remembers what it has done. |
| [lease.vigil](models/lease.vigil) | Only the holder of a lease writes | A 40 ms pause between checking the lease and writing, on a 20 ms lease. A store that checks a growing token refuses the late write. |
| [jobs.vigil](models/jobs.vigil) | A job's effect is applied once | A worker slower than the visibility timeout: the queue hands its job to another worker and both finish it. A sink that remembers job ids applies it once. |

The shutdown spec, with stop at 10 ms and a 30 ms grace period:

```
  5ms  Conn(1)            mark started(1)                 a 20 ms request
  8ms  Conn(2)            mark started(2)                 a 100 ms request
 10ms  Shutdown(10)       mark stop_began
 15ms  Conn(3)            send down[3] <- "closing"       arrived after stop: told at once
 25ms  Client(1, 5, 20)   mark answered(1)                work in hand finished
 40ms  Shutdown(10)       stop Conn(2) in wait sleep, which held worker
 40ms  Shutdown(10)       send down[2] <- "closing"       could not finish: told, not dropped
 40ms  Shutdown(10)       mark stopped
```

Every one of these states its fix as a scenario that must hold and its mistake as one that must fail, so the spec cannot quietly stop checking either.

## Can a spec hold real logic?

Yes. An implementation is somebody else's to write, in whatever language they choose. The spec is where the hard decisions are written down once and held to more invariants than a test suite would think to check.

[framing.vigil](models/framing.vigil) writes two requests with bodies on one connection and delivers the bytes in two pieces, cut at every one of the 112 places: inside a header name, inside the blank line, inside a body, exactly between the requests. Where a message ends ([RFC 9112 §6](https://www.rfc-editor.org/rfc/rfc9112#section-6)) is written as functions:

```
fn after(text, marker) = slice(text, find(text, marker) + len(marker), len(text))
fn line(text) = slice(text, 0, find(text, "\r\n"))
fn head_len(buf) = if find(buf, "\r\n\r\n") < 0 then -1 else find(buf, "\r\n\r\n") + 4
fn body_len(head) = if find(head, "\r\ncontent-length: ") < 0 then 0 else if find(after(head, "\r\ncontent-length: "), "\r\ncontent-length: ") >= 0 then -1 else num(line(after(head, "\r\ncontent-length: ")))
fn whole(buf, head) = if not well_formed(head) then len(head) else if len(buf) < len(head) + body_len(head) then -1 else len(head) + body_len(head)
```

and the same run is held to five invariants at once:

```
order    replies_in_request_order: from sent to answered
finally  both_answered:            count(answered) == 2
finally  every_byte_accounted_for: consumed == len(request("/a", "hello")) + len(request("/b", "second body"))
finally  nothing_left_in_the_buffer: seen(left_over, 1, 0)
always   each_request_seen_whole:  forall n in answered_with: len(item(answered_with[n], 1)) == (if n == 1 then 5 else 11)
```

plus an assertion in the client that each reply carries its own request's target and body.

| Broken parser | Invariants it breaks |
| --- | --- |
| Throws away bytes read past the end of a request | Five: the second reply, both answered, every byte accounted for, nothing left over, replies in order |
| Uses the first request's body length for the next | Two: the reply's content, each request seen whole |
| Takes a body to be one byte short | Two: the reply's content, each request seen whole |

The first of those passes whenever the cut falls inside the first request, since nothing has been read ahead. Only the cuts beyond it show the mistake, which is why the spec tries them all.

What the language has for this:

| | |
| --- | --- |
| `fn NAME(params) = expr` | A function. It sees its parameters and shared state, changes nothing, and may call itself. |
| `if C then A else B` | A choice between two values |
| `forall x in M: expr`, `exists x in M: expr` | Every or some key of a map, item of a tuple, or number in `lo..hi` |
| `len`, `slice`, `find`, `num`, `str`, `item`, `+` | Text and tuples |
| `order NAME: from a to b` | For each first argument, the `b` marks come in the order of the `a` marks |

If a run reaches something that cannot be computed, such as a slice past the end of its text, that is a violation named `error` with its timeline, and the other runs go on.

## Can it prove a fact for every input?

For two kinds of fact, yes, and it says `proved` only for those.

A scenario covers the schedules it lists. A `prove` covers a whole domain. [lines.vigil](models/lines.vigil) is about where a line ends: one byte at a time, deciding from the byte and whether a CR came before it. Nothing waits, so the file has no scenario.

**Every case.** A fact under `forall`s over finite domains is evaluated for each combination. Here the rule is written twice, once as the reader's decision and once as what any action must satisfy, and the two are shown to agree for each of 256 bytes, in both states, for each of four actions.

```
prove one_action_for_every_byte: forall b in 0..255: forall after in (false, true): forall action in 0..3: permitted(b, after, action) == (action == decide(b, after))
```

**By induction.** A machine has a start state and a step. The tool runs it from the start under every input until no new state appears. Every state that input of any length can reach has then been seen, so what they all keep holds for input of every length. Here the reader and a recogniser written from the grammar are fed the same bytes:

```
prove reader_matches_the_grammar by induction
  start  (("scan", 0), ("content", 0))
  input  b in 0..255
  step   (read(item(state, 0), b, line_limit), parse(item(state, 1), b, line_limit))
  keeps  same_place(item(state, 0), item(state, 1)) and held(item(state, 0)) == held(item(state, 1)) and held(item(state, 0)) <= line_limit
```

```
$ vigil check models/lines.vigil
ok   one_action_for_every_byte
     proved: every one of 2048 cases
ok   reader_matches_the_grammar
     proved by induction, for input of every length: 196 states, each under 256 inputs
ok   an_empty_line_is_cr_lf
     proved by induction, for input of every length: 4 states, each under 256 inputs
```

A mistake is a `mutant`, as in a scenario, and a proof that fails gives the input. For induction it is the shortest one:

```
$ vigil mutants models/lines.vigil
  one_too_many: a line may hold one byte more than its limit
    PASSES      proof one_action_for_every_byte
    caught by   proof reader_matches_the_grammar: after input 9 ×65 the state is (("scan", 65), ("no", 0)), and `keeps` is false
```

No test of a few short lines finds that one. It takes 65 bytes of content against a limit of 64, and the search reaches it because it does not stop until the states run out.

**What `proved` means, and what it does not.**

| It says | It does not say |
| --- | --- |
| The fact holds for every value of the domains written in the file | Anything for a value outside them. `line_limit` is 64 here. Another limit is another proof. |
| By induction: for input of every length, because the search closed | Anything when the states do not run out. Past its limit the result is `FAIL … not proved`, with how far it checked. |
| The functions in this file behave so | That a server's code does. A build is tied to a function by [its vectors](#can-an-implementations-tests-ask-the-spec), which for a finite domain can list every case. |

This covers a decision over a finite domain and a finite machine over unbounded input. It does not cover a fact about unbounded data, such as a sum over any history or a length of any size. A proof assistant does that with symbols where this tool counts. It also has a kernel that checks each step of a proof, and this tool's only check on itself is its tests.

## How do I state a fact once and reuse it?

Two constructs. `use "file.vigil"` brings in a module. A `routine` is behaviour with a name: it is written once and expanded into every process that says `do NAME(args)`, and its waits keep their five answers.

This is all of what a processor is, from [std/cpu.vigil](std/cpu.vigil):

```
policy cores = 2
pool core = cores

routine compute(d)
  wait run_queue
    owner scheduler
    holds outer                          -- whatever the caller already holds
    on take core
    forever "a thread waits its turn for a processor"
  sleep d "was computing on a core"
  give core
```

A model that wants time slices or priorities supplies its own `routine compute(d)` instead of using this file. Nothing else changes.

A module can also leave a hole for its user. [std/thread_per_connection.vigil](std/thread_per_connection.vigil) states one fact, that the wait for the next request `holds thread`, and calls `do handle(id, what)` for the rest:

```
proc Owned(id) daemon
  wait a_thread
    owner listener
    holds nothing
    on take thread
    forever "a connection is not served until a thread is free for it"
  loop
    wait request
      owner thread
      holds thread                       -- the fact
      on recv up[id] as what
      forever "the thread stays with its connection while the client thinks"
    if what == "eof"
      break
    do handle(id, what)                  -- supplied by whoever uses this module
  give thread
```

[std/event_loop.vigil](std/event_loop.vigil) states the other view: something watches every connection while holding nothing and queues an event, and a few loop threads take events one at a time. It is the idea behind epoll, kqueue and completion ports, and names none of them.

| Module | The fact |
| --- | --- |
| [connection.vigil](std/connection.vigil) | A connection is two ordered queues |
| [cpu.vigil](std/cpu.vigil) | There are fewer processors than things that want one |
| [threads.vigil](std/threads.vigil) | A fixed number of threads, handed out in order |
| [thread_per_connection.vigil](std/thread_per_connection.vigil) | A connection owns a thread from accept to close |
| [event_loop.vigil](std/event_loop.vigil) | Nobody owns a thread; events queue for a few loops |
| [crash.vigil](std/crash.vigil) | A process stops where it is; what it held is taken back, or is gone |
| [supervisor.vigil](std/supervisor.vigil) | Something looks every so often and starts again what is not running |
| [http.vigil](std/http.vigil) | A listener with places, workers, idle, head and write timeouts, and a memory limit on replies that wait for a slow client. The numbers are the defaults of WireLab's servers. |

Each module carries its own scenarios, marked `local` along with the procs they need, so `check std/*.vigil` verifies the library itself.

## How do I test a design without building it?

[designs.vigil](models/designs.vigil) uses both world views and the processor, says what a request costs, and runs the same clients against each. It is 100 lines and contains neither design.

```
use "../std/cpu.vigil"
use "../std/thread_per_connection.vigil"
use "../std/event_loop.vigil"

routine handle(id, what)
  if what == "HEAVY"
    do compute(heavy)
  else
    do compute(cpu)
  send down[id] <- what
```

| Scenario | A thread per connection | Event loop |
| --- | --- | --- |
| Four connections that mostly think, three threads against one | The fourth waits 41 ms for a thread nobody is using | Nobody waits |
| One request that needs 40 ms of processor, then two ordinary ones | The ordinary ones take 2 ms | They take 42 ms, behind it on the loop thread |
| 300 connections thinking 100 ms between requests | On 32 threads: median 796 ms to be accepted | On 8 threads: 2 ms a request |
| The same, with too few threads for the processor time needed | | On 2 threads: 118 ms median. An idle connection is free; processor time is not. |

Each design has a scenario it handles and one that breaks it, and each of those is an `expect` in the file.

## What can a model state?

| Fact | How | Where |
| --- | --- | --- |
| Time | A virtual clock in ticks; `sleep`, `within`, `now` | the language |
| An order of events | Every order of processes that can run at one instant; `lag PROC ...` for one that is ready and not yet run | the language |
| An event | `chan`, `on recv`, `on when` | the language |
| Backpressure | `chan NAME[] cap N` and `on send`: a producer waits when a consumer has fallen behind | the language |
| Delay | `chan ... delay LO..HI`, with order on one queue kept | the language |
| A counted resource | `pool`, `take`, `give`, `fifo` | the language |
| A processor | `do compute(d)` | [std/cpu.vigil](std/cpu.vigil) |
| Threads, and who holds one when | `pool thread`, and the two world views | [std](std) |
| Reclaimed memory | a process that returns units after a delay | [credit.vigil](models/credit.vigil) |

[os.vigil](models/os.vigil) has five threads and a 4 ms request.

```
ok   five requests a millisecond apart, five threads, five cores
     received_soon: worst case 4ms of 7ms allowed
ok   the same on two cores: threads queue for a processor
     received_soon: worst case 8ms of 7ms allowed
ok   one thread, and a reader that takes 30 ms a part
     started_soon: worst case 119ms of 5ms allowed
ok   room for the whole reply frees the thread
     started_soon: worst case 3ms of 5ms allowed
```

In the third scenario a client takes one part every 30 ms from a queue that holds two. The thread producing them waits for room, and a second client waits 119 ms for that thread. With room for all six parts the thread is free after 4 ms.

Facts nobody has written yet: preemption and time slices, priorities, lost messages, clocks that disagree, and any particular operating system's options. Each would be a module in `std`.

## What must still be true after a crash?

The language has one statement for this, `stop NAME(args)`, and one rule: nothing held vanishes. What the stopped process held passes to whoever stopped it. What a crash means is a fact, and [std/crash.vigil](std/crash.vigil) states two.

```
proc Crash(victim, id, at)               -- the system takes back what it held
  sleep at
  stop victim(id)
  give all

proc CrashStranded(victim, id, at)       -- what it held is gone for good
  sleep at
  stop victim(id)
```

The first is a process that dies under an operating system. The second is a thread that dies holding a lock, and the checker reports it as a `leak` and carries on to show what follows.

[crash.vigil](models/crash.vigil) has a server with a thread per connection, one thread and one core. The handler dies before it computes, while it computes, or after it has replied, and all three are tried.

```
ok   a crash, reclaimed, and a client that asks once: it is told nothing, and gives up in time
     settled_soon: worst case 20ms of 50ms allowed
   ✗ every_request_answered (as expected): asked(1) at 0ms was never followed by answered(1)
ok   a crash, reclaimed, and a client that asks again
     settled_soon: worst case 24ms of 50ms allowed
ok   a crash that strands the thread: asking again finds nobody to serve it
   ✗ leak (as expected): CrashStranded("Owned", 1, 0) ended still holding thread
   ✗ threads_return (as expected): finally threads_return is false at 40ms
   ✗ every_request_answered (as expected): asked(1) at 0ms was never followed by answered(1)
```

A model restarts what crashed by spawning it again, and `alive(NAME, args)` says whether it is running. [std/supervisor.vigil](std/supervisor.vigil) is that fact: it looks every so often, so a crash goes unnoticed for up to that long.

[restart.vigil](models/restart.vigil) kills the one loop thread of an event loop before a request, while handling it, or afterwards.

| Scenario | Outcome |
| --- | --- |
| Nobody restarts it | The request is never answered, whatever the client does |
| Restarted within 10 ms, the client asks once | Answered if the request was still in the queue. Lost if the loop died while handling it. |
| Restarted within 10 ms, the client asks again after 30 ms | Always answered, within 34 ms |

That is a statement any implementation of this design can be held to: a queued request survives a restart, and the one in hand does not.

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

The last is not an attribution by guesswork. A process that slept or ran out a deadline accounts for that time itself. One that was woken by another process hands the question to that process, through the event that woke it. Above, the last request spent 4 ms behind a request that held the core and 4 ms computing. After a crash and a restart, the same report on [restart.vigil](models/restart.vigil) reads:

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

Yes. `observe` can write the run as OpenTelemetry data in the OTLP JSON format: `--otlp FILE` for spans and `--otlp-metrics FILE` for metrics. Vigil only writes the files, so it stays hermetic; you send them to whatever takes OTLP over HTTP. [aspire.sh](aspire.sh) does that for the [Aspire dashboard](https://aspire.dev/dashboard/overview/):

```sh
docker run -d -p 18888:18888 -p 4318:18890 -e ASPIRE_DASHBOARD_UNSECURED_ALLOW_ANONYMOUS=true \
    mcr.microsoft.com/aspire/dashboard:latest
./aspire.sh models/os.vigil 2              # FILE [SCENARIO [SEED]]
# then open http://localhost:18888/traces
```

![The slow request in the Aspire dashboard: a failed 8 ms span, with a 4 ms wait for a core and 4 ms of computing beneath it](docs/aspire-trace.png)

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

![Pool occupancy in the Aspire dashboard for the 200-client workload on four places](docs/aspire-metrics.png)

Time needs one decision. By default a run is placed at 1 January 2026, so the same run always writes the same bytes. A dashboard charts metrics over the last few minutes of real time and would show nothing, so `--epoch SECONDS` says when the run began, and `aspire.sh` passes a minute ago. Ids begin with a number made from the file, the scenario and the seed, so several runs can sit in one viewer.

Tried end to end against Aspire dashboard 17.0.1 with six scenarios loaded together:

| Scenario | Spans | Traces | Failed spans |
| --- | --- | --- | --- |
| [os](models/os.vigil): two cores | 18 | 9 | 1 |
| [designs](models/designs.vigil): a heavy request on an event loop | 14 | 8 | 5 |
| [restart](models/restart.vigil): crash, restart, ask again | 15 | 4 | 1 |
| [crash](models/crash.vigil): a stranded thread | 3 | 2 | 0 |
| [continue](models/continue.vigil): neither side sends the next byte | 1 | 1 | 1 |
| [workload](models/workload.vigil): 200 clients on four places | 3,913 | 821 | 352 |

The dashboard answered `200` to all twelve files, and its own API then reported 3,964 spans in 845 traces, which is the sum, from 20 sources, with metrics for all six runs. The trace and metric pages above are screenshots from it. An earlier form of the export, with a source for every process, was accepted with the same counts by 13.6.5, which is what the image's old name, `mcr.microsoft.com/dotnet/aspire-dashboard`, still gives. The files were also read with the official OTLP protobuf definitions.

What to expect:

- A run of a few simulated seconds is a narrow spike on a metrics chart whose shortest window is a minute. The table view and `observe`'s own report give the exact numbers.
- The metrics chart adds the pools together unless you filter by `pool`.
- The dashboard lists a proc once per run, as `Client-os#2`, and not each process. With every process as its own source, the 200-client workload filled the list with 400 of them.
- A wait that took no time is not a span. Most waits in a simulated run take none.
- It is one schedule: the run a seed picks.

## How do I simulate a workload?

[workload.vigil](models/workload.vigil) has 200 keep-alive clients. Each picks when to connect, how many requests to make, how long to think before each, and whether to send its head in two writes. The listener has 32 places, 8 workers, an idle timeout and a head timeout. That is far too many schedules to enumerate, so each scenario says `sample 20` and `check` runs 20 seeds of it. `simulate --seeds N` runs more.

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

## How do modules work?

```
use "../std/http.vigil"
```

brings in everything that file declares: policies, pools, chans, procs, routines, properties and mutants. Two things stay behind: the module's scenarios, and anything it marks `local`. Those are the module's own checks, and they run when you `check` the module itself.

A file may restate a module's `policy` or `chan` to change the default, and may define a routine that a module calls. Nothing else can be declared twice. The path is relative to the file that says `use`, a file used twice is read once, and both files must count time in the same `tick`.

[workload.vigil](models/workload.vigil) uses the HTTP listener and adds 200 clients. [ninth.vigil](models/ninth.vigil) uses it with three places and no handler time, and gets the same 111 ms and 1,221 ms it got when it carried its own copy of the listener.

## How do we know the simulator is right?

These are the outputs to look at, from strongest to weakest.

| Evidence | What it shows | Where |
| --- | --- | --- |
| A queue with a known answer | One worker, arrivals every 3 ms, 5 ms of service: client `k` must wait exactly `2k` ms. Each of 100 clients asserts its own number, under every seed. | [queue.vigil](models/classics/queue.vigil) |
| Sampling against exhaustive search | For every scenario small enough to explore (86), 40 sampled runs each: no sampled run reports a violation the exhaustive search rules out, and every clean sampled run ends in a state the search also reached. | `vigil_tests.blood` |
| Coverage | 200 seeds of the two-client race reach all 8 final states the exhaustive search finds. | `vigil_tests.blood` |
| Measured servers | The ninth-client model gives 1,221 ms at eight places. The two traced Blood runs measured 1,240 ms and 1,039 ms to accept. With a ninth place the model gives 0 ms and the runs 0.2 and 0.4 ms. | [ninth.vigil](models/ninth.vigil), [measurement](../tests/server/admission/handover/window/first_accept/README.md) |
| Recorded trials | The clock deadlines give the recorded verdict on 27 of 27 .NET trials. Five recorded stops each of the C17, Blood, C# and Rattle servers meet the shutdown scenario, and five controls of each miss its budget. C#, Blood, Rattle and C17 meet the framing scenario at all 112 cuts. | `judge` |
| Exact timing | Replacing equality with an upper bound failed four tests covering exploration, trace replay, the 25 ms pacing control and span status. Matching request 10 to request 1 also failed the span test. | [Tests](src/vigil_tests.blood) and [pacing](models/pacing.vigil) |
| Broken simulators | Twelve deliberate breaks of the tool, each caught by the tests. Five are of the simulator: an explorer that tries one order, a deadline check that ignores unfinished waits, a sampler that always runs the first process, a clock one tick fast after a sleep, and a `fifo` pool that ignores order. Seven are of the search for interchangeable processes: five that let a model tell two ids apart unnoticed, one that gives every id the same name, and one that forgets the order of marks within an instant. | by hand; not automated |
| Broken models | Two mutants of the workload model are caught in every scenario by sampling. | `mutants` |
| The reductions switched off | 97 of the 98 explored scenarios give the same verdicts and worst cases with `--no-reduce`, and the last does when run by hand. The two with five clients at one instant are compared with four, to save time. | `vigil_tests.blood` |
| A second implementation | Byte-identical output from the Blood build and the removed Python prototype on the seven report models, before and after the property checker was rewritten for speed. | by hand |

The ninth-client agreement is not a prediction. The model's 41 rounds and 30 ms pause were read from the experiment's description, so the match shows the model computes that arithmetic correctly and that nothing else contributed much.

What none of this shows: that a model matches a server's code. A model is only as faithful as its author made it. The check on that is `judge`, on marks recorded from the real thing, including the clock, shutdown, framing, reuse, refill and return window models.

## What can a property say?

| Property | Asks | Report dimension |
| --- | --- | --- |
| `assert` in a process | Did this reply answer this request? | Protocol, framing |
| `always NAME: expr` | Does this hold in every reachable state? | Safety |
| `leads NAME: from a to b` | Is every `a` followed by its `b` before the run ends? | Liveness, up to the horizon |
| `deadline NAME: from a to b within D` | And within `D`? Reports the worst case found. | Timeliness |
| `deadline NAME: from a to b exactly D` | Does the first matching mark arrive exactly `D` later? | Timeliness |
| `fair NAME: from a to b overtaken at most N` | How many later arrivals were served first? | Fairness |
| `finally NAME: expr` | Once everything is quiet, is this true? | Recovery |
| `order NAME: from a to b` | Do the `b`s come in the order of the `a`s? | Ordering |
| `stuck`, `unfinished`, `leak`, `holds`, `error` | Built in. A `leak` is reported and the run goes on. | Lifecycle, ownership |

`a` and `b` are marks. A deadline pairs each `a` with the first later `b` that has the same arguments. Because a mark belongs to the process that ran it, a deadline between two marks of one process is on one clock, and one between a server mark and a client mark visibly crosses two.

Use `exactly` for a scheduled target and `within` for work that may finish early.
In [pacing](models/pacing.vigil) the next target is exactly 50 ms from the
previous one. A reply checked after 25 ms is fine. Moving the target to
25 ms is a failure. A pending pair may still finish on its target tick.
An unfinished pair fails at the end of the run. Add a count property
if the start mark itself must occur.

`judge` scales the duration to the trace unit before comparing integers.
For an exact 50 ms period, 49,999,999 ns and 50,000,001 ns both fail,
even though both round to 50.0 ms in the summary. The diagnostic shows
the full nanoseconds. A command-line `-D` policy override in ticks
takes precedence over the recorded scenario's policy.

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

Yes. `judge` applies a model's `deadline`, `fair`, `leads` and `order` properties to marks from any source, and any `always` or `finally` that reads only marks. A property that reads the model's own state, such as a pool, cannot be asked of a recorded run. `judge` lists it as not judged. A trace file is plain text.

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

A second trace holds a server we wrote to a whole scenario. [A host for the C17 listener](../tests/server/shutdown/vigil/README.md) records the marks of [shutdown.vigil](models/shutdown.vigil) through the listener's public API, and a trace names the scenario whose policies it ran with.

```
trace "stop 1, wl_serve returned 1"
  from scenario 2 seed 0
  asked(1) 2620786932441
  started(1) 2620787399040
  ...
```

```
$ bin/vigil judge models/shutdown.vigil traces/shutdown_c17.trace --unit ns
ok   stop 1, wl_serve returned 1: no violations observed (3 of 4 properties judged)
     gone_in_time, at most 2s
       model: 1 waits; median 1s, p90 1s, p99 1s, longest 1s
       trace: 1 waits; median 1050.6ms, p90 1050.6ms, p99 1050.6ms, longest 1050.6ms
     not judged, reads the model's own state: workers_return
ok   control, handler ignores cancellation 1, wl_serve returned 1: violates gone_in_time (as recorded) (3 of 4 properties judged)
```

The first line shows how much the trace can establish. Here three properties use recorded marks. Only the model can inspect the worker pool. A trace with no observable property reports `no properties judged`. The `ok` prefix says the observed violations matched the expectation.

In all five stops the request in hand got its 200, the one that could not finish was cut at the end of the grace period and its client told, the late client was refused, and nobody was left waiting. The listener reported 1,050 ms after stop with a 1,000 ms grace, each time. That is inside the 1,000 ms allowance of [SHUTDOWN.md](../spec/SHUTDOWN.md) and outside the model's own figure of exactly the grace period, which is why the allowance is now a named policy. [The same host exists for Blood and C#](../tests/server/shutdown/vigil/README.md), and their stops meet the scenario too, returning 1 to 8 ms after the grace period. Two things are not shown: that no worker was left behind, which is the pool property `judge` cannot ask, and that nothing started after stop under schedules other than this one.

A third holds servers to a scenario that is about bytes. [This driver](../tests/framing/marks/README.md) sends the two requests of [framing.vigil](models/framing.vigil) to our C#, Blood, Rattle and C17 servers, cut at each of the 112 places. `judge` asks for the order of the replies, both of them, and an empty buffer. The two properties that read the model's variables are not judged. The driver covers what they and the client's `assert` say by comparing the method, target and body that each handler saw.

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
| Checked against | The source that is compiled and shipped | A model someone wrote; a real server only through marks it recorded |
| Time | A number passed in | Virtual clock, deadlines, scheduler lag, delivery delay |
| Concurrency | None | Every interleaving of a small scenario, or sampled ones of a large one |
| Who waits for whom | Not expressible | Found without being asked |
| When it fails | The build is refused, with the clause | A named violation with a timeline and where the time went |
| Deliberate mistakes | Kept outside, as changed sources that must be refused | `mutant` in the language, with the scenario expected to catch it |

The two meet at one decision. [grant.step](../src/rattle/grant/src/lib.rt) decides whether a server may send another interim reply, with ten `ensures` clauses. [contract.vigil](models/classics/contract.vigil) restates the function and the same ten clauses. Vigil tries 324 inputs where Rattle covers every `usize`. Remove the limit on earlier replies and Vigil reports the clause `16 ≤ seen → result ≡ 2`, as Rattle would, but only because 16 and 17 were on its list.

[continue.vigil](models/continue.vigil) is the other half. With that decision correct for every input, a server that asks it after reading the body instead of before leaves both sides waiting. No clause of the contract is false in that run.

So they do not compete. A Rattle contract is the stronger statement about a decision. Vigil is a statement about what happens around decisions. A natural join, not built: let a Vigil process call a Rattle total function for its decisions, so the model and the server share that code and its proof.

## Can an implementation's tests ask the spec?

Yes, for a function that depends only on its arguments and policies. The file lists inputs, and `vectors` prints what the function returns for each.

```
vector body_len("POST /a HTTP/1.1\r\nhost: a\r\ncontent-length: 5x\r\n\r\n")
```

```
$ bin/vigil vectors models/framing.vigil --fn body_len
{"fn":"body_len","in":["POST /a HTTP/1.1\u000d\u000ahost: a\u000d\u000acontent-length: 5x\u000d\u000a\u000d\u000a"],"out":-1}
```

Each line is one JSON object, and the same file always gives the same bytes. A function that reads marks, pools, maps, variables or the clock is refused, because it has no one answer. Policies have the values of the first scenario, or of `--scenario N`.

[A test](../tests/framing/vectors/run.py) sends the 12 heads for `body_len` to our C#, Blood and Rattle servers, and each reads the body the spec says or answers 400. It then alters every expected value, and each altered one fails. This checks 12 inputs. It proves nothing about others.

## What does this establish?

Using the terms in [CONTRIBUTING.md](../CONTRIBUTING.md#what-does-the-evidence-establish):

- **Proved.** Each `prove` holds for every value of the domains its file writes, and by induction for input of every length when the search closed. [What that means](#can-it-prove-a-fact-for-every-input).
- **Model checked.** Each explored scenario's expectation holds over every schedule of that scenario: the listed lags, delays and choices, at the stated sizes, up to the horizon. The largest explores 1,745 states. The six scenarios that say `sample` are run under 5 or 20 seeds, and that is a test, not a model check.
- **Tested.** [vigil_tests.blood](src/vigil_tests.blood) has 74 tests of the tool. [How do we know the simulator is right?](#how-do-we-know-the-simulator-is-right) lists what they and the other checks show.
- **Cross-checked once.** A Python prototype came first. Before it was removed, the Blood build and the prototype printed byte-identical output for `check --full`, `mutants` and `explain` on the seven report models (21 outputs). `yield`, delay ranges, sampling, modules, routines, bounded chans and the classics came after and have no second implementation.
- **Connected.** See the [build comparison table](#how-do-we-use-it-in-wirelab) for each model’s scope. The recorded response-credit traces exercise the two C# loop shapes and a control through the hosted API. They cover the listed schedules only. A model without a build comparison describes the design.

Built and run here with Blood 0.0.19 and Clang 18.1.3 on Linux x64. The repository pins Clang 19.

Known limits:

- `owner` is a label. It appears in reports and in `waiting(label)`. Nothing checks it.
- Holdings are checked in the states a scenario reaches, not by a type system.
- Lag and delay take the listed values and ranges only.
- State reduction has limits. The search treats two worlds that differ only in which process was created first as one state. When a step touches nothing but its own process's variables it tries no other order from there. Interchangeable processes are tried in one order. Over the 91 explored scenarios outside `designs.vigil`, `--no-reduce` visits 22,580 states and the reduced search 14,694. Only 11 of the 98 have interchangeable processes: clients that arrive apart, or ask for different things, gain nothing. That needs partial-order reduction over what each step reads and writes, which is not built.
- `credit.vigil` treats the allocator as a fixed delay. `turns.vigil` treats a handoff as a fixed cost.
- No model here takes the measurements' place. A model can say that a spare place removes the wait. Only the run on Blood says what the wait was.

## Language reference

```
tick 1ms                                   -- time unit; durations are 5ms, 2s, 250us
policy NAME = expr                         -- a named decision; `let` in a scenario overrides it
pool NAME = expr [fifo [when expr]]        -- counted resource; fifo serves waiters in the order they arrived
chan NAME[] [cap N] [delay D | D | LO..HI] -- ordered queues, one per key; cap bounds each
var NAME = expr                            -- shared variable
map NAME                                   -- shared table: NAME[k] = v, del NAME[k]
mutant NAME "what is broken"
routine NAME(params)                       -- behaviour to reuse; a body like a proc's
use "other.vigil"                          -- a module; `local` in front of a declaration keeps it home

proc NAME(params) [daemon]                 -- a daemon may still be waiting when the run ends
  x = expr            if / else            loop / while expr / for i in a..b / break
  send CH[k] <- expr  give POOL [n]        mark NAME(args)
  assert expr "why"   choose x in {a, b}   choose x in a..b
  spawn NAME(args)    sleep D ["reason"]   yield              done
  stop NAME(args)     give all             -- end a process from outside; return everything held
                                           -- in spawn, stop and alive, NAME may be a variable holding a proc's name
  do ROUTINE(args)                         -- a routine, expanded here
  wait NAME
    owner LABEL
    holds POOL [* n], ... | nothing        -- in a routine, `outer` is what its caller held
    on recv CH[k] as x | (x, y, _) [if expr]
    on take POOL [n]
    on send CH[k] <- expr                  -- room in a chan that has a cap
    on when expr
    within D [since expr]                  -- or: forever "reason"

fn NAME(params) = expr                     -- a function: reads, computes, changes nothing

prove NAME: forall x in D: expr            -- a fact, tried for every value of every leading forall
prove NAME by induction                    -- a fact for input of every length
  start  EXPR                              --   the first state
  input  x in D                            --   what can arrive
  step   EXPR                              --   the next state, from `state` and x
  keeps  EXPR                              --   what every reachable `state` satisfies
vector NAME(args)                          -- an input for `vigil vectors --fn NAME`

deadline NAME: from MARK[(args)] to MARK within D
deadline NAME: from MARK[(args)] to MARK exactly D
order    NAME: from MARK to MARK           -- per first argument, in the same order
fair     NAME: from MARK to MARK overtaken at most N
leads    NAME: from MARK to MARK
always   NAME: expr
finally  NAME: expr

scenario "title" [with MUTANT, ...]
  let POLICY = expr     lag PROC D | D     delay CHAN D | D     horizon D     sample N
  spawn NAME(args)      for i in a..b
  expect holds | expect violates NAME, ...
```

Values are integers, booleans, strings, `none` and tuples. `now` is the current time. Functions: `free`, `held`, `cap` and `mine` for pools; `size`, `has`, `oldest` and `newest` for maps; `count(mark)`, `seen(mark, args)`, `waiting(owner)`, `pending(chan)`, `alive(proc, args)`, `min`, `max`; `len`, `slice`, `find`, `num`, `str` and `item` for text and tuples. Expressions also have `if C then A else B`, `forall x in M: e` and `exists x in M: e`, and `+` joins text and tuples. Comments start with `--`. A string may escape `\r`, `\n`, `\t`, `\"` and `\\`.

Commands: `check`, `run`, `simulate`, `observe`, `explain` (the five answers for every wait), `mutants`, `judge` and `vectors`. Options: `--scenario N`, `--seed S`, `--seeds N`, `--trace OUT`, `--otlp OUT`, `--otlp-metrics OUT`, `--epoch SECONDS`, `--broken NAME`, `-D POLICY=TICKS`, `--full`, `--no-reduce`, `--max-states N`, `--unit ns|us|ms|s|tick`, `--fn NAME`. Exit status is 0 when every expectation was met, 1 when one was not and 2 for a program that could not be run.

| Source | Contents |
| --- | --- |
| [lex.blood](src/lex.blood) | Lines, indentation, tokens |
| [ast.blood](src/ast.blood) | Program structure and the expression parser |
| [compile.blood](src/compile.blood) | Procs to instructions, and the static five-question check |
| [model.blood](src/model.blood) | State, one process step, the scheduler, the seeded sampler |
| [explore.blood](src/explore.blood) | Properties, exhaustive search, sampled runs, the report |
| [observe.blood](src/observe.blood) | One run accounted for: waits, pools, queues, causes |
| [otlp.blood](src/otlp.blood) | One run as OpenTelemetry spans and metrics |
| [main.blood](src/main.blood) | Commands, and loading a file with the modules it uses |

## What would make it useful beyond this experiment?

1. Have servers and test harnesses write marks as they run, so `judge` holds C#, Blood, Rattle, C17, Kestrel, nginx and Go to the same properties.
2. Write the facts still missing as `std` modules: preemption, lost messages, clocks that disagree.
3. Turn an exhaustive counterexample into a schedule that [the scripted transport](../spec/SIMULATION.md#how-does-the-test-control-the-server) can replay inside a real build, where the server's side of the order matters.
4. Write one policy block per production server from the [pinned sources](../comparison/README.md#production-server-sources), and run the same scenarios under each.
5. Store states compactly and skip orders that cannot differ, so the eight-place listener with real client counts is routine.
6. Move the remaining models onto `std`. Seven still carry their own small server.
7. Let a process call a Rattle total function, so a model's decisions are the server's proved ones.
