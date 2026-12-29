[Vigil](../README.md) / **Holding a real build to a scenario**

# Holding a real build to a scenario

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

[traces/reader_clock.trace](../traces/reader_clock.trace) holds three timestamps from each of 27 recorded .NET trials in WireLab. The three deadlines in [clocks.vigil](../models/clocks.vigil) give the expected verdict on all of them: nine clean, nine with the observer held, nine with the server timer held. The model's two lag scenarios violate the same pairs.

`judge` says how much a trace can establish. A property that reads only marks is judged. One that reads the model's own state is listed as not judged, and the first line of each verdict counts both.

## Is a recording a run of the model at all?

Properties over marks leave two things unasked. A build can meet every one of them and still do something the scenario forbids. And a property that reads the model's own state cannot be asked of marks.

A trace with an `observes` line is replayed. The line names the marks its recorder could see.

```
trace "late answer"
  from scenario 1 seed 0
  observes asked, started, stop_began, told, answered, cut, stopped
  asked(1) 5
  ...
  stop_began 10
  asked(3) 15
  answered(3) 20
```

The tool searches the runs of that scenario for those whose observed marks are exactly the recording's, in the recording's order. Marks of the model that the recorder could not see are passed over. Times are not compared: the deadlines judge those, on the recording's own clock.

```
$ bin/vigil judge models/shutdown.vigil late.trace --unit ms
FAIL late answer: violates conformance (5 of 7 properties judged)
   ✗ conformance: 1 times; first: After 6 of 11 marks the recording has answered(3). The model can only give told(3)
```

Here a client that came after stop was answered, and the recorder saw no handler start. No property of [shutdown.vigil](../models/shutdown.vigil) is broken by these marks, so without `observes` the recording passes. With it, the answer says how far the model can follow and what it could have given next.

When a rule can be said as a property over marks, say it that way: a [`never`](language.md#what-can-a-property-say) is asked of every recording and needs no replay. The replay is for what nobody thought to state.

When runs do match, each property the marks could not answer is asked of every one of them.

```
ok   stop 1: every property holds
     a run of the scenario: 1 of its runs gives exactly these 11 marks
       holds on it: workers_return, joined
```

| The replay says | It means |
| --- | --- |
| `a run of the scenario` | Some whole run of the model gives exactly these marks in this order |
| `holds on it`, `holds on each` | No run of the model that fits the marks breaks the property |
| A property among the violations | Every run that fits breaks it |
| `not settled by these marks` | Some runs that fit break it and some do not. A mark that shows the difference would settle it. |
| `violates conformance` | No run fits. The build did something this scenario cannot, or a mark means something else in the build than in the model. |
| `not decided` | The search passed its limit. That is a failure, never a match. |

Two more lines sharpen a replay.

```
trace "stop 3"
  from scenario 3 seed 0
  observes asked, started, answered, told, cut, stop_began, stopped
  stamped within 1ms
  ...
  told(2) 1200300
  cut(2) 1200500
  saw free(worker) == 2 1201000
```

`stamped within D` says a stamp is written up to `D` after what it records. Two entries nearer than that do not say which came first, and the replay tries both orders. Entries `D` or more apart keep their order. Take the figure from what is known of the recorders, such as two processes each stamping after a system call. A figure chosen because it makes a trace pass shows nothing.

`saw EXPR TIME` is something the recorder observed of the state: an expression the model's state must satisfy at that point in the run. It rules runs in or out, so it can settle what marks left open. A server that logs how many requests it has in hand can be held to the model's count, and `not settled by these marks` then has a remedy that is not a new mark.

**What it does not show.** It compares what was observed. What the recorder could not see is taken to have gone as the model allows, so `holds on it` is a statement about the model's runs that fit, not an observation of the build's insides. Order and content are compared and time is not, beyond what `stamped within` says about order. One recording is one run. And the model may simply be wrong: the first real recordings replayed showed a model that reported it had stopped in the same step as ending the work, which no server does. The model was corrected.

## How does a driver know what the scenario does?

It asks. A driver that does to a real build what a scenario does to the model should not retype the scenario. `scenarios` writes each one out as a line of JSON: its policies as settled for that scenario, the processes it starts with their arguments, the mutants it runs with and what it expects.

```
$ bin/vigil scenarios models/reuse.vigil
{"scenario":2,"name":"change the target: /a /b /a","tick_us":1000,"policies":{"idle_budget":1000},"spawns":[{"proc":"Conn","args":[1]},{"proc":"Client","args":[1,"/a","x","/b","x","/a","x",false]}],"with":[],"expect":[]}
```

Durations are in ticks, and `tick_us` says how long a tick is.

## Can a driver be told what to do, step by step?

Yes, once the file says whose move each mark is. [reuse.vigil](../models/reuse.vigil) has

```
drives  wrote
answers reply, mismatched, unanswered
```

and `plans` writes out each run of each scenario:

```
$ bin/vigil plans models/reuse.vigil
{"scenario":4,"name":"two requests in one write","plan":1,"of":1,"tick_us":1000,
 "observes":["wrote","reply","mismatched","unanswered"],
 "steps":[{"do":"wrote","args":[1,"/a","x","/a","x"],"at":0},
          {"do":"wrote","args":[1,"/a","x",null,null],"at":0},
          {"expect":"reply","args":[1,1],"at":0}, ...],
 "answers_allowed":1}
```

It is one line in the output. A driver does the `do` steps, waits at the `expect` steps, and records both. `at` is in ticks. `observes` is the line its trace needs.

- **Two runs are one plan when they do the same at the same times and at the same place among the answers.** `answers_allowed` says how many answers the model has to it. The steps show one of them. `judge` knows them all, so let it decide and do not compare with the steps.
- **Every run is there** if the scenario is one to explore. For one that says `sample` or `forever`, the plans are the runs of some seeds. Marks at one instant are given in one order that the model allows.
- **A plan is for a build that is right.** Scenarios with a mutant have none, and a scenario that breaks a property is refused.

## Where is it used?

Its first use is [WireLab](https://github.com/davidfowl/wirelab/blob/main/spec/vigil/README.md), which holds four HTTP/1.1 servers in four languages to the same scenarios and keeps its recordings beside its own specifications.
