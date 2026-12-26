# Must A exit before B can accept?

A has sent `100 Continue`. The POST client needs a second client's GET
reply before sending its body. The supervisor keeps one listening socket.
A successful private check lets the supervisor stop new accepts in A.
**Waiting for A to exit before letting B accept can strand both clients.**

Run from the repository root with Java and the pinned TLC jar.

```sh
python -B bench/rollout/overlap/model/check.py
```

[Overlap.tla](Overlap.tla) explores two generations, one POST and one
public GET. Each run includes success and refusal of the private check.
On refusal A must still be serving and answer the GET. On success the
supervisor can let B accept once A stops accepting, or require exit first.
The GET can queue before or after permission.

| Wait for A to exit | POST waits for GET | TLC result |
| --- | --- | --- |
| No | No | 23 distinct states, progress |
| No | Yes | 15 distinct states, progress |
| Yes | No | 16 distinct states, progress |
| Yes | Yes | Deadlock after Check → Stop → Queue |

In the deadlock A is draining, B is ready, the POST body is held and the
GET is queued. To replay the dependency on a real listener, withhold the
body until B answers the queued GET on its original connection. A must
then finish its own POST. See the [socket ownership rule](../../../../spec/ACTIVATION.md).
A second control permits Stop before Check. TLC rejects that first step
because a private check can still fail after A has given up the listener.

Weak fairness of `Advance` rules out stuttering forever with an enabled
step. Every advancing step is one-way. Only a completed run can idle
without triggering deadlock detection. The supervisor keeps the queue
intact, stop atomically ends acceptance, and enabled local work eventually
completes. The model varies the permission rule independently of when a
process is spawned. It omits deadlines, network failure, repeated swaps
and the race with an outstanding accept. A real deadline may break the
wait by aborting an upload. TLC gives no time bound or executable proof.
