[Vigil](../README.md) / **What a result means, and why to believe it**

# What a result means, and why to believe it

## What does this establish?

Using the terms in [CONTRIBUTING.md](https://github.com/davidfowl/wirelab/blob/main/CONTRIBUTING.md#what-does-the-evidence-establish):

- **Proved.** Each `prove` holds for every value of the domains its file writes, and by induction for input of every length when the search closed. [What that means](proofs.md#can-it-prove-a-fact-for-every-input).
- **Model checked.** Each explored scenario's expectation holds over every schedule of that scenario: the listed lags, delays and choices, at the stated sizes, up to the horizon, or without one where it says [`forever`](language.md#can-a-scenario-run-for-ever). The largest explores 1,745 states. The six scenarios that say `sample` are run under 5 or 20 seeds, and that is a test, not a model check.
- **Tested.** [vigil_tests.blood](../src/vigil_tests.blood) has 102 tests of the tool. [How do we know the simulator is right?](#how-do-we-know-the-simulator-is-right) lists what they and the other checks show.
- **Cross-checked once.** A Python prototype came first. Before it was removed, the Blood build and the prototype printed byte-identical output for `check --full`, `mutants` and `explain` on the seven report models (21 outputs). `yield`, delay ranges, sampling, modules, routines, bounded chans and the classics came after and have no second implementation.
- **Replayed.** A trace with an `observes` line is a run of its scenario, or is refused with the mark the model could not give. [What that shows](builds.md#is-a-recording-a-run-of-the-model-at-all).
- **Connected.** See the [build comparison table](https://github.com/davidfowl/wirelab/blob/main/spec/vigil/README.md#how-do-we-use-it-in-wirelab) for each model’s scope. The recorded response-credit traces exercise the two C# loop shapes and a control through the hosted API. They cover the listed schedules only. A model without a build comparison describes the design.

Built and run here with Blood 0.0.19 and Clang 18.1.3 on Linux x64. The repository pins Clang 19.

Known limits:

- `owner` is a label. It appears in reports and in `waiting(label)`. Nothing checks it.
- Holdings are checked in the states a scenario reaches, not by a type system.
- Lag and delay take the listed values and ranges only.
- State reduction has limits. The search treats two worlds that differ only in which process was created first as one state. When a step touches nothing but its own process's variables it tries no other order from there. Interchangeable processes are tried in one order. Over the 91 explored scenarios outside `designs.vigil`, `--no-reduce` visits 22,580 states and the reduced search 14,694. Only 11 of the 98 have interchangeable processes: clients that arrive apart, or ask for different things, gain nothing. That needs partial-order reduction over what each step reads and writes, which is not built.
- `credit.vigil` treats the allocator as a fixed delay. `turns.vigil` treats a handoff as a fixed cost.
- No model here takes the measurements' place. A model can say that a spare place removes the wait. Only the run on Blood says what the wait was.

## How do we know the simulator is right?

These are the outputs to look at, from strongest to weakest.

| Evidence | What it shows | Where |
| --- | --- | --- |
| A queue with a known answer | One worker, arrivals every 3 ms, 5 ms of service: client `k` must wait exactly `2k` ms. Each of 100 clients asserts its own number, under every seed. | [queue.vigil](../models/classics/queue.vigil) |
| Sampling against exhaustive search | For every scenario small enough to explore (86), 40 sampled runs each: no sampled run reports a violation the exhaustive search rules out, and every clean sampled run ends in a state the search also reached. | `vigil_tests.blood` |
| Coverage | 200 seeds of the two-client race reach all 8 final states the exhaustive search finds. | `vigil_tests.blood` |
| Measured servers | The ninth-client model gives 1,221 ms at eight places. The two traced Blood runs measured 1,240 ms and 1,039 ms to accept. With a ninth place the model gives 0 ms and the runs 0.2 and 0.4 ms. | [ninth.vigil](../models/ninth.vigil), [measurement](https://github.com/davidfowl/wirelab/blob/main/tests/server/admission/handover/window/first_accept/README.md) |
| Recorded trials | The clock deadlines give the recorded verdict on 27 of 27 .NET trials. Five recorded stops each of the C17, Blood, C# and Rattle servers meet the shutdown scenario, and five controls of each miss its budget. C#, Blood, Rattle and C17 meet the framing scenario at all 112 cuts. | `judge` |
| Exact timing | Replacing equality with an upper bound failed four tests covering exploration, trace replay, the 25 ms pacing control and span status. Matching request 10 to request 1 also failed the span test. | [Tests](../src/vigil_tests.blood) and [pacing](https://github.com/davidfowl/wirelab/blob/main/spec/vigil/pacing.vigil) |
| Broken simulators | Twelve deliberate breaks of the tool, each caught by the tests. Five are of the simulator: an explorer that tries one order, a deadline check that ignores unfinished waits, a sampler that always runs the first process, a clock one tick fast after a sleep, and a `fifo` pool that ignores order. Seven are of the search for interchangeable processes: five that let a model tell two ids apart unnoticed, one that gives every id the same name, and one that forgets the order of marks within an instant. | by hand; not automated |
| Fixed forms against machines | Eight fixed forms written again as monitors give the same verdict on every run of five marks out of five kinds. This found two mistakes in the fixed forms: `order` passed an answer with no request before it, and `fair` counted an answer given before its request. | `vigil_tests.blood` |
| Broken monitors | Eleven deliberate breaks of monitors, of `order` and `fair`, and of what tells two orders of marks apart. Each is caught by the tests. | by hand; not automated |
| By age against by the clock | The scenarios of the small models that end on their own are searched both ways, with every order tried. Verdicts and worst cases agree. | `vigil_tests.blood` |
| Broken searches without an end | Seventeen deliberate breaks: an age, a memory or a count left out of the state, a clock that can be read, loops judged wrongly, known states not judged. Each is caught by the tests. | by hand; not automated |
| Plans | Every plan of the reuse and shutdown models, recorded as if a build had done just that, is a run of its scenario, and is none with its last mark left out. Seven deliberate breaks are caught. | `vigil_tests.blood`; the breaks by hand |
| Properties that judge nothing | Five breaks of the check that every property had marks to compare, each caught by the tests. None of the scenarios here had such a property. | by hand; not automated |
| Broken models | Two mutants of the workload model are caught in every scenario by sampling. | `mutants` |
| The reductions switched off | 97 of the 98 explored scenarios give the same verdicts and worst cases with `--no-reduce`, and the last does when run by hand. The two with five clients at one instant are compared with four, to save time. | `vigil_tests.blood` |
| A second implementation | Byte-identical output from the Blood build and the removed Python prototype on the seven report models, before and after the property checker was rewritten for speed. | by hand |

The ninth-client agreement is not a prediction. The model's 41 rounds and 30 ms pause were read from the experiment's description, so the match shows the model computes that arithmetic correctly and that nothing else contributed much.

What none of this shows: that a model matches a server's code. A model is only as faithful as its author made it. The check on that is `judge`, on marks recorded from the real thing, including the clock, shutdown, framing, reuse, refill and return window models.

## What would make it useful beyond this experiment?

1. Have servers and test harnesses write marks as they run, so `judge` holds C#, Blood, Rattle, C17, Kestrel, nginx and Go to the same properties.
2. Write the facts still missing as `std` modules: preemption, lost messages, clocks that disagree.
3. Turn an exhaustive counterexample into a schedule that [the scripted transport](https://github.com/davidfowl/wirelab/blob/main/spec/SIMULATION.md#how-does-the-test-control-the-server) can replay inside a real build, where the server's side of the order matters.
4. Write one policy block per production server from the [pinned sources](https://github.com/davidfowl/wirelab/blob/main/comparison/README.md#production-server-sources), and run the same scenarios under each.
5. Store states compactly and skip orders that cannot differ, so the eight-place listener with real client counts is routine.
6. Move the remaining models onto `std`. Seven still carry their own small server.
7. Let a process call a Rattle total function, so a model's decisions are the server's proved ones.
