# Vigil

**A language for specifications that run.** You state how a system must behave: what it decides, what it does while it waits, what survives a failure. Vigil checks that against every case it can cover, simulates what it cannot, and holds real builds to the same file.

It is strictest about waiting. The only way to block is a `wait`, and the compiler refuses one that leaves out any of five answers.

```
wait rest_of_head
  owner  listener                  -- who owns it
  holds  place                     -- what it holds while it waits
  on recv up[id] as rest           -- which events can advance it
  within head_budget               -- when one of them must happen
    mark head_timeout(id)          -- what follows if none does
    break
```

You write the rule once, in Vigil. The implementation is written in any language and held to the same file.

## What it does

| Command | What it does | What the result is |
| --- | --- | --- |
| `check` | Runs each scenario under every schedule, and each `prove` over its whole domain | Model checked, or proved |
| `mutants` | Switches on each deliberate mistake and says what catches it | Which checks have teeth |
| `simulate` | Many seeded schedules of a scenario too large to explore | Tested, with distributions of waits |
| `observe` | One schedule, with every wait, queue and cause accounted for | A timeline, or OpenTelemetry spans |
| `judge` | Applies the same properties to events recorded from a real run, and asks whether the recording is a run of the model at all | Whether a build did what the file says |
| `vectors`, `scenarios` | Prints what a function of the spec returns, and what each scenario is made of | Inputs, answers and schedules for an implementation's tests |

## Try it

Needs [Blood](https://github.com/anomalyco/blood) 0.0.19 and nothing else.

```sh
blood build -o bin/vigil
bin/vigil check models/idle.vigil
bin/vigil mutants models/idle.vigil
./check.sh        # everything: tests, every scenario and proof, every recorded run
```

```
ok   three requests 30 ms apart: each is inside the budget
ok   three requests 60 ms apart: the connection has gone by the second

  counts_from_open: the idle time is counted from when the connection opened
    caught by   three requests 30 ms apart: each is inside the budget: answered_promptly, nobody_unanswered
```

[idle.vigil](models/idle.vigil) is 61 lines. [Write your first scenario](docs/tutorial.md) builds it in five steps.

## What is in the language, and what is not

| Layer | What it is |
| --- | --- |
| The language | Processes, `wait`, queues, counted pools, a clock, properties, functions, proofs. Written in Blood with no package beyond its standard library. |
| [std](std) | Facts written in Vigil and replaceable: a processor, a thread per connection, an event loop, a crash, a supervisor, an HTTP listener. |
| [models](models) | Scenarios with the outcome each expects. |

No socket, thread, processor or protocol is built in. Those are facts a model states. The tool is hermetic: it is given files and its arguments, and no clock, network or randomness, so the same file and seed give the same output every time.

## What a result means

| The tool says | It means | It does not mean |
| --- | --- | --- |
| `proved` | The fact holds for every value of the domains the file writes; by induction, for input of every length | Anything outside those domains, or about any build |
| `ok` on an explored scenario | The stated outcome holds under every schedule the scenario lists | Anything at a larger size |
| `ok` on a `sample` scenario | It held on those seeds | That it always does |
| `ok` from `judge` | A recorded run of a build met the properties | That every run would |

[What each check shows, and why to believe the tool](docs/trust.md).

## Read more

| | |
| --- | --- |
| [Write your first scenario](docs/tutorial.md) | A rule, its wait, its properties, its mistake; how a failure reads |
| [The language](docs/language.md) | The reference: every declaration, statement, property and built-in |
| [Logic, proofs and vectors](docs/proofs.md) | Functions, a fact for every input, and answers for an implementation's tests |
| [Facts about the machine](docs/facts.md) | Processors, threads, event loops and crashes as modules; comparing two designs |
| [Seeing a run](docs/observing.md) | Where the time went, spans in a trace viewer, simulating a workload |
| [Holding a real build to a scenario](docs/builds.md) | Recording marks and `judge` |
| [The examples](docs/examples.md) | What each file in `models` is for |
| [Compared with other tools](docs/comparisons.md) | TLA+, SPIN, UPPAAL, P, Lean and Rattle's contracts |

## In this folder

```
src/        the compiler, explorer, prover and tests, in Blood
std/        reusable facts, in Vigil
models/     scenarios and proofs
traces/     an example of events recorded from a real build, for judge
docs/       the pages above
check.sh    every check; needs nothing outside this folder
```

Vigil is a general tool. Its first use is [WireLab](https://github.com/davidfowl/wirelab), where four HTTP/1.1 servers in four languages are held to the same files, and HTTP is the first library in `std`. WireLab's own scenarios and recorded runs are [in its repository](https://github.com/davidfowl/wirelab/tree/main/spec/vigil), not here. It is kept here as a repository of its own would be.
