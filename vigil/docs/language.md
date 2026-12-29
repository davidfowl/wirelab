[Vigil](../README.md) / **The language**

# The language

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
  x = expr            if / else if / else  loop / while expr / for i in a..b / break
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
never    NAME: MARK after MARK             -- where a mark must not appear;
never    NAME: MARK before MARK            --   a scope mark covers the marks whose
never    NAME: MARK between MARK and MARK  --   arguments begin with its own
fair     NAME: from MARK to MARK overtaken at most N
leads    NAME: from MARK to MARK
always   NAME: expr
finally  NAME: expr
sometimes NAME: expr                       -- true in some state of some run, in some scenario of the file

scenario "title" [with MUTANT, ...]
  let POLICY = expr     lag PROC D | D     delay CHAN D | D     horizon D     sample N
  spawn NAME(args)      for i in a..b
  expect holds | expect violates NAME, ...
```

Values are integers, booleans, strings, `none` and tuples. `now` is the current time. Functions: `free`, `held`, `cap` and `mine` for pools; `size`, `has`, `oldest` and `newest` for maps; `count(mark)`, `seen(mark, args)`, `waiting(owner)`, `pending(chan)`, `alive(proc, args)`, `min`, `max`; `len`, `slice`, `find`, `num`, `str` and `item` for text and tuples. Expressions also have `if C then A else B`, `forall x in M: e` and `exists x in M: e`, and `+` joins text and tuples. Comments start with `--`. A string may escape `\r`, `\n`, `\t`, `\"` and `\\`.

Commands: `check`, `run`, `simulate`, `observe`, `explain` (the five answers for every wait), `mutants`, `judge`, `vectors` and `scenarios` (what each scenario is made of, as JSON, for a driver). Options: `--scenario N`, `--seed S`, `--shrink`, `--picks a,b,c` and `--only i,j` for `run`, `--seeds N`, `--trace OUT`, `--otlp OUT`, `--otlp-metrics OUT`, `--epoch SECONDS`, `--broken NAME`, `-D POLICY=TICKS`, `--full`, `--no-reduce`, `--max-states N`, `--unit ns|us|ms|s|tick`, `--fn NAME`. Exit status is 0 when every expectation was met, 1 when one was not and 2 for a program that could not be run.

| Source | Contents |
| --- | --- |
| [lex.blood](../src/lex.blood) | Lines, indentation, tokens |
| [ast.blood](../src/ast.blood) | Program structure and the expression parser |
| [compile.blood](../src/compile.blood) | Procs to instructions, and the static five-question check |
| [model.blood](../src/model.blood) | State, one process step, the scheduler, the seeded sampler |
| [explore.blood](../src/explore.blood) | Properties, exhaustive search, sampled runs, the report |
| [observe.blood](../src/observe.blood) | One run accounted for: waits, pools, queues, causes |
| [otlp.blood](../src/otlp.blood) | One run as OpenTelemetry spans and metrics |
| [main.blood](../src/main.blood) | Commands, and loading a file with the modules it uses |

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
| `sometimes NAME: expr` | Does any run of any scenario in the file ever get here? | Whether the others were tested at all |
| `order NAME: from a to b` | Do the `b`s come in the order of the `a`s? | Ordering |
| `never NAME: a after b` | Does an `a` appear once its `b` has? | Scope |
| `never NAME: a before b` | Does an `a` appear with no `b` before it? | Scope |
| `never NAME: a between b and c` | Does an `a` appear after a `b` with no `c` since? | Scope |
| `stuck`, `unfinished`, `leak`, `holds`, `error` | Built in. A `leak` is reported and the run goes on. | Lifecycle, ownership |

`a` and `b` are marks. A deadline pairs each `a` with the first later `b` that has the same arguments. Because a mark belongs to the process that ran it, a deadline between two marks of one process is on one clock, and one between a server mark and a client mark visibly crosses two.

Use `exactly` for a scheduled target and `within` for work that may finish early.
In [pacing](https://github.com/davidfowl/wirelab/blob/main/spec/vigil/pacing.vigil) the next target is exactly 50 ms from the
previous one. A reply checked after 25 ms is fine. Moving the target to
25 ms is a failure. A pending pair may still finish on its target tick.
An unfinished pair fails at the end of the run. Add a count property
if the start mark itself must occur.

`judge` scales the duration to the trace unit before comparing integers.
For an exact 50 ms period, 49,999,999 ns and 50,000,001 ns both fail,
even though both round to 50.0 ms in the summary. The diagnostic shows
the full nanoseconds. A command-line `-D` policy override in ticks
takes precedence over the recorded scenario's policy.

**A scope says where a rule applies.** `never started after stop_began` is the whole of "after stop, no handler starts". The scope mark covers the marks whose arguments begin with its own, so `closed(1)` covers `reply(1, 2)` and not `reply(2, 1)`, and a mark with no arguments covers them all. `before` reads as "only after": every `a` needs a covering `b` earlier. These are over marks alone, so `judge` asks them of a recording. The scopes are those of Dwyer, Avrunin and Corbett's specification patterns. A rule that needs more memory than one open scope still has to be an assertion in a process.

**A property can hold because nothing happened.** If no run reaches a wait's deadline, every property about that deadline holds. `sometimes` is the guard: it fails unless some state of some run, in some scenario of the file, makes it true.

Properties over marks need no guard for their own marks. `deadline p: from asked(9) to answered` never matches `asked(9, "b")`, and used to hold without a word. `check` now fails a `deadline`, `fair`, `leads`, `order` or `never` that had nothing to compare in any scenario of the file, and names the mark it waited for. A mark that only a broken build makes counts, because it shows what the property would catch. A scenario that runs with a mutant is not a witness, and neither is a run with `--broken`. `check` reports each one after the file's scenarios, and does not ask when one scenario is chosen. In a `sample` scenario the witnesses are the states its seeds visit. [idle.vigil](../models/idle.vigil) uses two.

There is no unbounded "eventually". A fair scheduler can run a worker after ten seconds, so a liveness result without a number does not protect a one-second budget. Every run ends in quiet or at the `horizon`.

## What can a model state?

| Fact | How | Where |
| --- | --- | --- |
| Time | A virtual clock in ticks; `sleep`, `within`, `now` | the language |
| An order of events | Every order of processes that can run at one instant; `lag PROC ...` for one that is ready and not yet run | the language |
| An event | `chan`, `on recv`, `on when` | the language |
| Backpressure | `chan NAME[] cap N` and `on send`: a producer waits when a consumer has fallen behind | the language |
| Delay | `chan ... delay LO..HI`, with order on one queue kept | the language |
| A counted resource | `pool`, `take`, `give`, `fifo` | the language |
| A processor | `do compute(d)` | [std/cpu.vigil](../std/cpu.vigil) |
| Threads, and who holds one when | `pool thread`, and the two world views | [std](../std) |
| Reclaimed memory | a process that returns units after a delay | [credit.vigil](../models/credit.vigil) |

[os.vigil](../models/os.vigil) has five threads and a 4 ms request.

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

A scenario declares `expect holds` or `expect violates a, b`. Both
`check` and `mutants` compare the exact set of violations. In
[the board example](../models/board_progress.vigil), dating server input
at the start of the client write hides a deadline miss. The report says
`missing input_seen`. The original scenario must match its expectation
before it can catch a mutant. Reaching the exploration limit stops the
comparison. A sampled scenario still compares only the seeds it ran.

## How do modules work?

```
use "../std/http.vigil"
```

brings in everything that file declares: policies, pools, chans, procs, routines, properties and mutants. Two things stay behind: the module's scenarios, and anything it marks `local`. Those are the module's own checks, and they run when you `check` the module itself.

A file may restate a module's `policy` or `chan` to change the default, and may define a routine that a module calls. Nothing else can be declared twice. A routine cannot assign a `var`, not even one of its own file. Its variables are its own, so it means the same after it moves to a module, and a caller sees every change to shared state in its own lines. The path is relative to the file that says `use`, a file used twice is read once, and both files must count time in the same `tick`.

[workload.vigil](../models/workload.vigil) uses the HTTP listener and adds 200 clients. [ninth.vigil](../models/ninth.vigil) uses it with three places and no handler time, and gets the same 111 ms and 1,221 ms it got when it carried its own copy of the listener.
