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

## Where is it used?

Its first use is [WireLab](https://github.com/davidfowl/wirelab/blob/main/spec/vigil/README.md), which holds four HTTP/1.1 servers in four languages to the same scenarios and keeps its recordings beside its own specifications.
