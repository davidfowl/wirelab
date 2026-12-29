[Vigil](../README.md) / **Write your first scenario**

# Write your first scenario

## How do I write my first scenario?

Take one rule and follow it through. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5) lets a server close a connection that has been idle. It does not say how long, or idle since when. [idle.vigil](../models/idle.vigil) is the finished file.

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

Add what must happen at least once, or the properties above could hold because the budget never ran out.

```
sometimes the_budget_runs_out:       count(closed) > 0
sometimes a_request_finds_it_closed: count(unanswered) > 0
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

This is [models/classics/detector.vigil](../models/classics/detector.vigil) in full, apart from its header comment.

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

[ninth.vigil](../models/ninth.vigil) puts three clients on a three-place listener from the HTTP module. Each has sent the first byte of its next GET and paused. A fourth client arrives with a complete GET.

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

`dispatched` never moves. The wait is outside the listener, and five more workers leave it where it was. With the measured sizes (`-D places=8 -D workers=8 -D owners=8 -D rounds=41`) the model's wait is 1,221 ms without a spare place and 0 ms with one. The [Blood measurement](https://github.com/davidfowl/wirelab/blob/main/tests/server/admission/handover/window/first_accept/README.md) found over a second and under 7 ms.

[continue.vigil](../models/continue.vigil) has a server that reads the body before granting `100 Continue`.

```
✗ stuck: Client(1, false) still waiting and nothing can ever happen again
   Server(1) in wait body_unbounded: owner worker; holds worker; advanced by recv up[1]; deadline never
   Client(1, false) in wait permission_unbounded: owner client; holds nothing; advanced by recv down[1]; deadline never
   each waits for the next: Server(1) → Client(1, false) → Server(1)
```

The same broken server passes the scenario where the client sends everything in one write.

## How does it run?

[tour.vigil](../models/tour.vigil) has one worker and two clients, and each of its four scenarios switches on one more source of nondeterminism: time alone, a race, network delay, scheduler lag. `bin/vigil run models/tour.vigil --scenario 2 --seed 4` prints one schedule as a timeline, and another seed picks another.

- **Time is virtual and discrete.** `tick 1ms` sets the unit. Nothing takes time unless the program says so with `sleep`, a deadline, a delivery delay or scheduler lag.
- **A step is atomic.** A process runs from one wait to the next. Processes that can run at the same instant run in every order. `yield` adds an interleaving point.
- **Scheduler lag.** `lag Reader 0ms | 400ms` lets the scheduler run a `Reader` at once or 400 ms after its event arrived, each time it wakes. This is the "waiting for a thread to run" segment of the report's first diagram. A process that reaches a wait whose event is already there continues without lag.
- **Delivery delay.** `chan down[] delay 0ms | 2ms` tries both for every message, and `0ms..2ms` tries every tick between. A channel keeps its order.
- **Arms are tried top to bottom.** When a process wakes late and both its data and its deadline are ready, the first one listed wins. That ordering is a policy, and here it is written down.
- **Resources are counted.** A process takes from a `pool` only in a wait and must `give` back what it took. At every wait the tool compares what the process holds with what the wait declares. Ending with something in hand is a `leak`.
- **`check` is exhaustive within the scenario.** It explores breadth first, so a counterexample is a shortest one. `run --seed N` follows one sampled schedule instead. A scenario that says `sample N` is too large to explore, and `check` runs `N` seeds of it.
- **Identical processes are interchangeable, when the model lets them be.** If a scenario starts processes that differ only in a whole number, `check` tries one of the orders that differ only in which is which, and prints how many ids it treated so. It makes those numbers opaque first. A model that calculates with one, orders them or compares one with a plain number is searched in every order instead. Five clients of the thread-per-connection design at one instant take 1,381 states, and 140,003 without this.
- **Exhaustive search is still for a handful.** Each further client multiplies the states by about four in the models we tried. `simulate` handles 600 processes.
