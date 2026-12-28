[Specification guide](README.md) / [Production comparison](../comparison/boundary) / **Pipelining**

For ordering across different sockets, see [independent connections](CONNECTIONS.md). For response ownership on one socket, see [client pipelines](CLIENT-PIPELINE.md).

# The replies came back in order. Why did GET return 404?

One fresh URL, one TCP connection, no competing writers. The client sends a PUT and a GET together. The PUT creates the resource. The GET asks for the same three bytes.

| What the client did | First final response | Second final response |
| --- | --- | --- |
| Waited for 201 before sending GET | 201 Created | 200 with `a\r\n` |
| Sent GET immediately after the PUT body | 201 Created | **404 Not Found** |
| Used the same pipeline after the handler fix | 201 Created | 200 with `a\r\n` |

We observed this in our [original Node application](https://github.com/davidfowl/wirelab/blob/9e289fc/comparison/boundary/origin.mjs). Both responses were framed correctly and arrived in request order. Logging the handlers showed a different order for the work inside them.

```mermaid
sequenceDiagram
    participant C as Client
    participant N as Node HTTP
    participant P as PUT handler
    participant G as GET handler
    C->>N: PUT /item with body, then GET /item
    N->>P: Begin reading the body
    N->>G: Dispatch GET
    G-->>N: Item missing, queue 404
    P-->>N: Store bytes, finish 201
    N-->>C: 201 Created
    N-->>C: 404 Not Found
```

The [Node server source](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L1585-L1653) queues responses behind an active response and emits request events. [Finishing a response](https://github.com/nodejs/node/blob/1083142e4894beb5806100513770aabcba93f52b/lib/internal/http/server.js#L1428-L1438) gives the next response access to the socket. Our asynchronous PUT handler yielded while reading the body. The GET handler checked the map before PUT populated it. The race was in our example application. This observation establishes no general defect in Node.

## Which rule was missing?

[RFC 9112 §9.3.2](https://www.rfc-editor.org/rfc/rfc9112#section-9.3.2) requires responses in request order and permits parallel processing when all the methods are safe. PUT is idempotent but changes state. [RFC 9110 §9.3.4](https://www.rfc-editor.org/rfc/rfc9110#section-9.3.4) describes what a subsequent GET should observe and explains how other actors or server processing can change the result.

For this particular application we can be more precise. The key is new, the store keeps the bytes unchanged, no writer competes and no cache intervenes. Under those assumptions the second response must return **200 with exactly the stored bytes**. A response queue alone cannot establish this.

The [fixed handler](../comparison/boundary/origin.mjs) immediately records a promise for the pending PUT. GET can enter early but must await that promise before using the value. The handler still reads the full body before deciding whether a trailer matched.

## Try removing one obligation

Run these commands with Node and the [project TLC setup](../tla) available.

```sh
source env.sh
python tla/check-effects.py --replay
```

The [model](../tla/PipelineEffects.tla) separates submitting the pipeline, storing the item, looking it up, writing replies and reading each reply. A model that chooses a successful GET at the instant it sends the response would rule out the observed race by construction.

| Change | TLC result | Meaning |
| --- | --- | --- |
| Wait for storage before deciding the GET result | 11 distinct states, completion holds | All explored orders deliver 201 then 200. |
| Allow an early lookup and check only response order and progress | 18 distinct states, checks pass | The state graph contains 201 then 404. |
| Keep that early lookup and restore `ReadAfterWrite` | Counterexample | GET observed the empty store before the PUT completed. |
| Send the GET response first | `WireOrder` fails | A different defect swaps the replies. |
| Also make PUT wait for the lookup | Deadlock | Each handler is waiting for the other. |

The [replay](../tla/check-effects.py) checks the TLC action sequence and extracts the two status codes. In temporary copies of the application it holds PUT completion until GET enters. One copy publishes the item too late and reproduces 201 then 404. The other publishes the pending promise and returns 201 then 200 with the original bytes. No sleep chooses the order.

## When both GETs return 200

The first fix gave us a useful test for creating a resource. It also exposed a hole in the test itself. Suppose the resource already holds `61 0d 0a`. Replace it with `ff 00 62` and immediately ask for it again. Which of these traces is wrong?

| Observed after replacement | Late publication | Pending promise |
| --- | --- | --- |
| PUT status | 204 | 204 |
| GET status | 200 | 200 |
| GET length | 3 | 3 |
| GET bytes | **61 0d 0a** | **ff 00 62** |

The left column came from a deliberately modified copy of our Node application. We forced GET to enter before PUT completed. The right column used the same schedule with the fix. Both executions satisfy `WireOrder` and the original `ReadAfterWrite`, which checks for 200. The original model only distinguished a resource that existed from one that was missing.

We added an initial value and made the lookup record which version it saw. The new rule `ExactValue` requires a completed successful GET to have read the new version. With `Existing = TRUE`, the fixed model passes in 11 states. Allowing an early lookup and omitting `ExactValue` passes in 18 states, including a completed read of the old version. Restoring that one rule rejects the same schedule. The [checker](../tla/check-effects.py) runs both initial conditions and verifies the bad state is reachable in each weakened model.

### What can Lean say about longer histories?

Imagine eight requests arriving together. We assign each write a distinct value and use two keys. The question at each GET is which earlier PUT supplied its bytes.

```mermaid
flowchart LR
    A["1 · PUT A = 0"] --> B["2 · PUT B = 1"] --> C["3 · PUT A = 2"] --> D["4 · GET B"] --> E["5 · PUT B = 3"] --> F["6 · GET A"] --> G["7 · GET A"] --> H["8 · GET B"]
    B -. "1" .-> D
    C -. "2" .-> F
    C -. "2" .-> G
    E -. "3" .-> H
```

[PipelineEffects.getAt](../lean/PipelineEffects.lean) compares a serial store that updates as requests arrive with an independent rule that searches backward from the GET. For any initial store, key and finite sequences before and after the GET, the reply at its position must return the most recent preceding PUT for that key. If there is none, use the initial value or return 404. Later requests cannot change this reply. The proof uses induction on the preceding history. It assumes serial execution, the very condition the TLA+ experiment challenges.

[The control](../comparison/boundary/histories.py) changes the forward update to keep an existing value. Lean rejects `getAt`. The companion theorem `sameShape` explains the escape in the old test for any two different values of equal length. The [live comparison](../comparison/boundary#does-the-second-get-see-the-replacement) exercises all 16 choices of key for positions 3 through 6, including the diagram above.

## What remains outside the check?

TLC checks one connection, one key, two successful request parses and two final replies. It tracks versions symbolically. Weak fairness of the combined work action excludes waiting forever when a step remains enabled. Timeouts, retries, multiple connections, storage failures and interim responses require separate checks. The [live comparison](../comparison/boundary#four-pipelined-cases) also exercises 100 Continue. The [Lean queue proof](../lean/Outstanding.lean) concerns response ownership given parsed events.

Our [C#](../src/csharp/Application.cs), [Blood](../src/blood/application.blood) and [native Rattle](../src/rattle/src/lib.rs) libraries finish one buffered handler before dispatching the next on that connection. Each now runs a stateful PUT/GET application in the comparison. No theorem connects their map operations, dispatch loops or socket writes to the serial Lean interpreter. A handler that starts a background write and returns before it commits would need its own application contract.

[framing.vigil](../vigil/models/framing.vigil) holds replies to the order of their requests at every cut of the byte stream, and [reuse.vigil](../vigil/models/reuse.vigil) has three keep-alive mistakes that identical requests cannot see. `vigil judge` accepts the marks of [four servers at every cut](../tests/framing/marks/README.md) and of [C#, Blood and C17 on the four reuse schedules](../tests/framing/reuse/README.md).
