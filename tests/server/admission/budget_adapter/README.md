# Can two listeners spend the same four bytes?

[WireLab #213](https://github.com/davidfowl/wirelab/issues/213) gives three
server libraries the same [loopback test](../../../library/body_budget.py).
One client offers a two-byte body and waits after `100 Continue`. While
the body is still on the client, another listener has only two bytes
available. A second fixed two-byte upload fits. A chunked upload needs
a reservation for the three-byte request limit and must get `503` first.

This is WireLab's [buffered body policy](../../../../spec/CONNECTIONS.md#how-much-body-data-may-a-listener-admit).
[RFC 9110 §10.1.1](https://www.rfc-editor.org/rfc/rfc9110#section-10.1.1)
defines the expectation. The library chooses how to budget memory.

## Run one library or all three

Run each build and its check from the repository root with the project
toolchains. The driver chooses loopback ports and starts its own processes.

```sh
source env.sh

dotnet build tests/library/csharp -c Release
python -B -m tests.library.body_budget ".NET 11"

(cd tests/library/blood && blood build -o checks)
python -B -m tests.library.body_budget Blood

(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :handler_checks)
python -B -m tests.library.body_budget "Native Rattle"
```

With all three built, run `python -B -m tests.library.body_budget`.
A missing native build leaves that library untested. See the adapters for
[.NET 11](../../../library/csharp/BodyBudgetProbe.cs),
[Blood](../../../library/blood/body_budget.blood) and
[native Rattle](../../../../src/rattle/checks/body_budget.rs).

## Adapter contract

Accept `--body-budget CAPACITY PORT...` with decimal byte capacity and
six or seven distinct ports in this order. Run them in **one process**.
Set the per-request maximum to three bytes. A supplied budget replaces
the private four-byte limit.

| Port position | Owner | Buffered request budget |
| --- | --- | --- |
| 1 | Stoppable listener | Shared |
| 2 | Listener that stays up | Shared |
| 3, 4 | Two custom hosts that accept sockets and hand them to the library | Shared |
| 5, 6 | Two independent listeners | Four bytes each |
| 7 | Streaming listener for .NET 11 and native Rattle | Same shared budget, no debit for streaming |

Blood routes `/pull` on port 2. The other two adapters use port 7.
For example, the driver launches the .NET adapter as
`dotnet tests/library/csharp/bin/Release/net11.0/Checks.dll --body-budget CAPACITY P1 P2 P3 P4 P5 P6 P7`.
To test another server, set `command = ["path/to/probe", "--body-budget"]`.
Use `check(command, separate_stream=True)` for seven ports or `check(command)`
for six. The driver appends the capacity and ports.

Each exchange uses HTTP/1.1 with `Connection: close`. Return integer reports
as decimal text after a `200` head and close the connection.

| Request | Required observation |
| --- | --- |
| `GET /free` | Shared bytes available. Every port must answer this readiness probe. |
| `GET /most` | Peak decoded bytes held concurrently by buffered handlers. Track this independently of reservations. |
| `POST /` with `Expect: 100-continue` | Refuse with `503` or reserve, send `100`, consume the body and reply `200`. The client can disconnect after the grant. |
| `POST /pull` | Stream the three bytes `abc` and report the shared balance from the handler. |

On `stop\n` from stdin, stop only listener 1, including a stalled upload.
After it exits, flush `stopped\n` to stdout. Keep the others serving until
the driver ends the process. Send diagnostics to stderr.

## What a pass establishes

* **Four shared bytes.** The two-byte hold runs across two listeners, two
  hosts and a mixed pair. The driver checks recovery after completion and
  disconnect, then admits a three-byte request. It also checks simultaneous
  grants on the two private listeners and the shared group, streaming with
  four bytes free, and recovery after stopping listener 1.
* **Seven shared bytes in a fresh process.** Two three-byte grants on
  listener 2 leave one byte. A hosted two-byte request must fail while
  streaming still reports one free. After both clients disconnect, the
  handler peak must start at zero and reach three on one completed upload.
  Then 16 client threads issue 400 uploads across ports 1–4. Both grants
  and refusals must occur, the peak must stay between three and seven, and
  the full balance must return.

The driver polls for refunds because the reply can arrive before cleanup.
It samples status codes, balances and handler peaks. These schedules cannot
prove every release happens exactly once or bound process memory.
[Lean](../../../../lean/BodyBudget.lean) assumes atomic charges and matching
releases. The [shared refund checks](../shared_refund/) exercise what happens
when another owner still holds bytes during shutdown.

## Why test a listener against a host?

A pair of listeners can share one counter while the two hosts share
another. Each group sees the right balance in isolation. Together they
can grant five bytes against what was meant to be a four-byte budget.

The [changed-build checks](control.py) start with a passing .NET run
and then rebuild disposable copies. In each row the second request got
`100` where the shared policy required `503`.

| Change | First pair to catch it |
|---|---|
| Give each server a new counter of the configured size | Listener 1 and listener 2 |
| Omit the shared budget on hosted calls | Host 3 and host 4 |
| Share within each group and report each group's own free balance | Listener 2 and host 3 |

[CounterScope.lean](CounterScope.lean) models a stable counter identity
per buffered endpoint. Each pair starts with four bytes free per counter.
Only the first two-byte grant remains outstanding. The second endpoint
must refuse three and accept two. By the [balance theorem](../../../../lean/BodyBudget.lean)
this is equivalent to seeing exactly two bytes free. In that model the
three pairs connect all four endpoints and imply a common identity.
The third alteration shows why the two within-group checks alone cannot
establish this.

The theorem assumes correct debit decisions and no other outstanding
charges. It cannot identify counters in a running binary. The streaming
test samples the balance after draining. The peak test includes the
initial three-byte calibration, so a peak of three alone does not show
simultaneous handler execution.

From the repository root, run the controls and proof with the project
environment active.

```sh
python -B -m tests.server.admission.budget_adapter.control
(
  cd lean || exit 1
  export LEAN_PATH=.
  lean -o StreamLength.olean StreamLength.lean &&
  lean -o BodyBudget.olean BodyBudget.lean &&
  lean ../tests/server/admission/budget_adapter/CounterScope.lean
)
```

For a separate interleaving check, set `TLC_JAR` to the project TLC jar
and run the [admission model](../../../../tla/Admission.tla).

```sh
(cd tla && java -cp "$TLC_JAR" tlc2.TLC -workers 1 -config Admission.cfg Admission.tla)
```

TLC checked 469 distinct states with one counter, capacity four, three
peers costing two, three and two bytes, and weak fairness of the combined
work action. Accounting, capacity and eventual completion passed. The
model assumes the counter is shared.

At 89a2ac7 all three native adapters passed the nine schedules. The .NET
and Blood probes were rebuilt. The native Rattle binary matched its
compiler verdict and all 60 recorded source inputs. Reviewer
`observer_review` rebuilt .NET independently and repeated the nine checks.
The 18 dedicated .NET checks passed separately.
