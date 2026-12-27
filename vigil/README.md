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

The compiler, the explorer and their tests are about 2,500 lines of [Blood](src) with no packages beyond Blood's standard library.

```sh
cd vigil
blood test src/vigil_tests.blood   # 22 tests
blood build -o bin/vigil
bin/vigil check models/*.vigil models/classics/*.vigil    # 12 models, 35 scenarios, about 50 ms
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

[ninth.vigil](models/ninth.vigil) puts three clients on a three-place listener. Each has sent the first byte of its next GET and paused. A fourth client arrives with a complete GET.

```
ok   as many places as workers: the newcomer waits outside
     111 states, 1 final states; expected to violate admitted, first_reply
     admitted: worst case 111ms of 10ms allowed
     dispatched: worst case 0ms of 1ms allowed
     first_reply: worst case 111ms of 100ms allowed
ok   more workers do not help
     admitted: worst case 111ms of 10ms allowed
ok   one spare place, same workers
     admitted: worst case 0ms of 10ms allowed
```

`dispatched` never moves. The wait is outside the listener, and five more workers leave it where it was. With the measured sizes (`-D places=8 -D rounds=41`) the model's wait is 1,221 ms without a spare place and 0 ms with one. The [Blood measurement](../tests/server/admission/handover/window/first_accept/README.md) found over a second and under 7 ms.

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
- **`check` is exhaustive within the scenario.** It explores breadth first, so a counterexample is a shortest one. `run --seed N` follows one sampled schedule instead.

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

## Can it judge a real server?

Partly, today. `judge` applies the `deadline`, `fair` and `leads` properties of a model to marks recorded from a real run. A trace file is plain text.

```
trace "trial 2, held: observer"
  expect violates observed_on_time, seen_soon
  armed(1) 296939381262371
  cancelled(1) 296941789207549
  seen(1) 296942243592655
```

```sh
bin/vigil marks reader-clock ../tests/server/shutdown/reader_clock/trials.jsonl > traces.txt
bin/vigil judge models/clocks.vigil traces.txt --unit ns
```

```
ok   trial 2, held: observer: violates observed_on_time, seen_soon (as recorded)
       seen_soon: cancelled(1) at 2407.9ms → seen(1) must take at most 300.0ms; it took 454.4ms
ok   trial 3, held: server: violates observed_on_time, server_on_time (as recorded)
       server_on_time: armed(1) at 0.0ms → cancelled(1) must take at most 2450.0ms; it took 2822.6ms
```

The three deadlines in [clocks.vigil](models/clocks.vigil) give the expected verdict on all 27 [recorded .NET trials](../tests/server/shutdown/reader_clock/README.md): nine clean, nine with the observer held, nine with the server timer held. The model's two lag scenarios violate the same pairs.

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

## What does this establish?

Using the terms in [CONTRIBUTING.md](../CONTRIBUTING.md#what-does-the-evidence-establish):

- **Model checked.** Each scenario's expectation holds over every schedule of that scenario: the listed lags, delays and choices, at the stated sizes, up to the horizon. The largest scenario explores 2,907 states.
- **Tested.** [vigil_tests.blood](src/vigil_tests.blood) checks the tool: interleavings, delay ranges, arm order, `fifo`, holdings, leaks, the horizon, the lint rules, a wrong expectation and a late recorded trace. Two deliberate breaks of the tool were caught: an explorer that tried one order only failed three tests, and a deadline check that ignored unfinished waits failed two.
- **Cross-checked once.** A Python prototype came first. Before it was removed, the Blood build and the prototype printed byte-identical output for `check --full`, `mutants` and `explain` on the seven report models (21 outputs). `yield`, delay ranges and the classics came after and have no second implementation.
- **Connected.** Only the clock deadlines, and only to the recorded .NET trials through `judge`. The other models are not connected to any build. They restate results measured elsewhere in this repository and do not add evidence about C#, Blood, Rattle or C17.

Built and run here with Blood 0.0.19 and Clang 18.1.3 on Linux x64. The repository pins Clang 19.

Known limits:

- `owner` is a label. It appears in reports and in `waiting(label)`. Nothing checks it.
- Holdings are checked in the states a scenario reaches, not by a type system.
- Lag and delay take the listed values and ranges only.
- There is no state reduction. The explorer handles about a thousand states a second when a run records many marks (2,528 states in 2.3 s for the eight-place listener), so models stay small.
- `credit.vigil` treats the allocator as a fixed delay. `turns.vigil` treats a handoff as a fixed cost.
- No model here takes the measurements' place. A model can say that a spare place removes the wait. Only the run on Blood says what the wait was.

## Language reference

```
tick 1ms                                   -- time unit; durations are 5ms, 2s, 250us
policy NAME = expr                         -- a named decision; `let` in a scenario overrides it
pool NAME = expr [fifo [when expr]]        -- counted resource; fifo serves the longest waiter first
chan NAME[] [delay D | D | LO..HI]         -- ordered queues, one per key: NAME[key]
var NAME = expr                            -- shared variable
map NAME                                   -- shared table: NAME[k] = v, del NAME[k]
mutant NAME "what is broken"

proc NAME(params) [daemon]                 -- a daemon may still be waiting when the run ends
  x = expr            if / else            loop / while expr / for i in a..b / break
  send CH[k] <- expr  give POOL [n]        mark NAME(args)
  assert expr "why"   choose x in {a, b}   choose x in a..b
  spawn NAME(args)    sleep D              yield              done
  wait NAME
    owner LABEL
    holds POOL [* n], ... | nothing
    on recv CH[k] as x | (x, y, _) [if expr]
    on take POOL [n]
    on when expr
    within D [since expr]                  -- or: forever "reason"

deadline NAME: from MARK[(args)] to MARK within D
fair     NAME: from MARK to MARK overtaken at most N
leads    NAME: from MARK to MARK
always   NAME: expr
finally  NAME: expr

scenario "title" [with MUTANT, ...]
  let POLICY = expr     lag PROC D | D     delay CHAN D | D     horizon D
  spawn NAME(args)      for i in a..b
  expect holds | expect violates NAME, ...
```

Values are integers, booleans, strings, `none` and tuples. `now` is the current time. Functions: `free`, `held`, `cap` and `mine` for pools; `size`, `has`, `oldest` and `newest` for maps; `count(mark)`, `seen(mark, args)`, `waiting(owner)`, `pending(chan)`, `min`, `max`. Comments start with `--`.

Commands: `check`, `run`, `explain` (the five answers for every wait), `mutants`, `judge` and `marks`. Options: `--scenario N`, `--seed S`, `--broken NAME`, `-D POLICY=TICKS`, `--full`, `--max-states N`, `--unit ns|us|ms|s|tick`. Exit status is 0 when every expectation was met, 1 when one was not and 2 for a program that could not be run.

| Source | Contents |
| --- | --- |
| [lex.blood](src/lex.blood) | Lines, indentation, tokens |
| [ast.blood](src/ast.blood) | Program structure and the expression parser |
| [compile.blood](src/compile.blood) | Procs to instructions, and the static five-question check |
| [model.blood](src/model.blood) | State, one process step, the scheduler |
| [explore.blood](src/explore.blood) | Properties, exhaustive search, the report |
| [main.blood](src/main.blood) | Commands |

## What would make it useful beyond this experiment?

1. Have the [conformance adapters](../conformance) emit marks, so that `judge` reads the same run from C#, Blood, Rattle, C17, Kestrel, nginx and Go.
2. Turn a counterexample into a schedule that [the scripted transport](../spec/SIMULATION.md#how-does-the-test-control-the-server) or a socket test can replay against a real build.
3. Write one policy block per production server from the [pinned sources](../comparison/README.md#production-server-sources), and run the same scenarios under each.
4. Store states compactly and skip orders that cannot differ, so the eight-place listener with real client counts is routine.
