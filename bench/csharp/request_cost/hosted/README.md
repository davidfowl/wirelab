# What does a hosted upload cost?

[Issue #36](https://github.com/davidfowl/wirelab/issues/36) started with 20 extra managed bytes per request after adding a shareable body budget. The test sent two requests per connection. With one request the increase was 40 bytes. With sixteen it was 2.5 bytes per request.

**One connection accounted for all 40 bytes.** The buffered application created a private budget (32 bytes) and an unused options object grew by one reference (8 bytes). The [constructor change](https://github.com/davidfowl/wirelab/compare/187b9b2...8eb2304) removed that entire unused object, saving 152 bytes per connection in every case measured. A private budget still costs 32 bytes where requested.

## Separate connection and request costs

These are measured differences from each preceding build on Linux x64, .NET SDK 11.0.101, runtime 11.0.1. The [runner](measure.py) pins the full revisions.

| Build | Extra managed bytes per hosted connection | Extra per nonempty buffered request |
|---|---:|---:|
| [4f00d09](https://github.com/davidfowl/wirelab/commit/4f00d09) before shared budgets | baseline | baseline |
| [78928ca](https://github.com/davidfowl/wirelab/commit/78928ca) shared budget | 8 plus 32 for a private buffered budget | 0 |
| [187b9b2](https://github.com/davidfowl/wirelab/commit/187b9b2) handler lifetime | 8 | 152 |
| [8eb2304](https://github.com/davidfowl/wirelab/commit/8eb2304) use supplied options | −152 | 0 |

For example, one three-byte fixed POST per connection with default buffering cost 1,320, 1,360, 1,520 and 1,368 bytes per request respectively. At two per connection, the same sequence was 1,028, 1,048, 1,204 and 1,128. The [original lifetime test](../../../../tests/library/csharp/BodyLifetime.cs) has a different target, handler and response, so compare changes within each workload.

- **Options.** We measured the size of a new `ServerOptions` separately. It grew from 144 to 152 bytes. The old [wire initializer](https://github.com/davidfowl/wirelab/blob/187b9b2/src/csharp/Application.cs#L9-L20) allocated one on every connection and immediately replaced it with the supplied options. The change also saves that object on the streaming path.
- **Budget.** With identical inputs, supplying one shared budget before measurement saved 32 bytes per buffered connection and zero on the streaming path. [ServeConnectionAsync](../../../../src/csharp/HttpServer.cs) constructs a buffered application per call. A listening server constructs it once per listener. Sharing changes which calls compete for capacity. Use it when they belong under the same limit.
- **Lifetime.** The [two holders](../../../../spec/CONNECTIONS.md#what-if-the-handler-outlives-its-deadline) keep bytes reserved until the exchange and application code finish. The wire gained one reference. Empty buffered bodies and streaming controls added 8 bytes per connection. For nonempty buffered bodies, one, two and sixteen requests added 160, 312 and 2,440 bytes per connection. The extra 152 per request survives connection reuse. [Issue #40](https://github.com/davidfowl/wirelab/issues/40) led to a [second comparison](#what-does-the-handler-wrapper-cost) separating these costs.

## Reproduce

Run from a checkout with the four commits available. The first command below the environment setup checks the [recorded data](samples.csv) with Python alone.

```sh
source env.sh
probe=bench/csharp/request_cost/hosted
python "$probe/report.py"
work=$(mktemp -d)
python "$probe/measure.py" "$work"
python "$probe/report.py" "$work/samples.csv"
```

One executable runs with four distinct library DLLs. The build compares executable, dependency and runtime configuration hashes. The [probe](Hosted.cs.in) warms each case with 32 requests, then measures 256 requests using the calling thread's allocation counter. Every call must complete inline. The peer validates the body bytes, framing of each empty 200 and the connection close decision before offering a successor. Shared budgets must be fully available again.

Each build runs in three fresh processes with tiering off. Inputs are fixed zero, three bytes and 64 KiB, plus single-chunk versions of both nonempty inputs. Both handlers run at one, two and sixteen requests per connection. Only the first build lacks a shared budget. The [report](report.py) checks all 630 rows, estimates fixed and per-message costs from controls and tests the resulting predictions against every median. All three launches agreed in each case. Changing two samples to simulate a two-byte shortfall in the saving failed the check.

These numbers cover managed allocations on inline hosted exchanges. They do not measure retained memory, kernel buffers, CPU, delayed handlers, asynchronous producers or listener capacity. The [shared budget checks](../../../../evidence/check-body-budget.py) exercise lifetime and cancellation separately.

## Why keep the two-argument constructor?

The [first change](https://github.com/davidfowl/wirelab/commit/2200f02) used optional arguments. All server schedules passed, but the compiled [dispatch proof](../../../../lean/DispatchIL.lean) failed. Passing a default cancellation token added a local at the client call site. The method and awaiter moved from slots 6 and 8 to 7 and 9. The recognizer checks those operands literally. This exposed a dependency on compiler layout without establishing a change in protocol behavior.

The [overload](https://github.com/davidfowl/wirelab/commit/8eb2304) creates defaults inside the two-argument constructor. Hosted calls supply both values. The original dispatch proof then passed unchanged. To inspect the generated operands, run `bash verification/prove.sh` and compare `issue` and `advance` in its generated `DispatchBytes.lean` between the two revisions.

## What does the handler wrapper cost?

**The wrapper cost 120 managed bytes and the charge cost 32 per nonempty buffered request.** In [dfc69e1](https://github.com/davidfowl/wirelab/commit/dfc69e1) the exchange keeps a reservation by value. Empty requests and streaming reads showed zero change. This saving is separate from the 152 bytes **per connection** measured above.

The table shows managed bytes per request for a three-byte fixed POST, a private budget and an inline handler returning an empty 200.

| Requests per connection | [2200f02](https://github.com/davidfowl/wirelab/commit/2200f02) | [791fba7](https://github.com/davidfowl/wirelab/commit/791fba7) | 791fba7 without wrapper | [dfc69e1](https://github.com/davidfowl/wirelab/commit/dfc69e1) |
|---:|---:|---:|---:|---:|
| 1 | 1,368 | 1,368 | 1,248 | 1,216 |
| 2 | 1,128 | 1,128 | 1,008 | 976 |
| 16 | 918 | 918 | 798 | 766 |

Both baselines already used the options supplied by the host. The [diagnostic build](lifetime.py) bypasses the handler wrapper in a temporary copy of 791fba7 but keeps the heap charge. It is only valid for this inline measurement. It would release the charge too early if a cancelled handler kept running.

### Why can the wrapper go?

HTTP/1.1 dispatch here runs one application operation at a time. A response producer starts only after its handler finishes. That leaves at most one task to track when a deadline wins. The [handler](../../../../src/csharp/Application.cs) and [producer](../../../../src/csharp/HttpResponseBody.cs) record the original task before waiting. The wait can be cancelled while the task is still reading the body.

The [exchange](../../../../src/csharp/Server.cs) holds the reservation through the last write. At cleanup it [returns the bytes](../../../../src/csharp/ServerApplication.cs) immediately or waits for the outstanding task to finish in the background. A task that never finishes keeps its reservation. Applications that keep a body beyond their own completion are outside this accounting. Concurrent application dispatch on one connection would require revisiting this design.

### Reproduce the second comparison

```sh
source env.sh
probe=bench/csharp/request_cost/hosted
python "$probe/lifetime.py"
work=$(mktemp -d)
python "$probe/lifetime.py" --measure "$work"
cmp "$probe/lifetime.csv" "$work/lifetime.csv"
python evidence/check-body-budget.py
```

The [720 samples](lifetime.csv) use the same workload and runtime as above. All four builds support both budget configurations. The report infers each saving from one fixed POST, then checks its predictions for every median including chunked input, 64 KiB bodies and both controls. The [18 lifetime and budget checks](../../../../tests/library/README.md#one-request-body-budget-for-several-c-servers) exercise cancellation separately. They do not measure allocations on suspended paths or prove the lifetime rule for every interleaving.
