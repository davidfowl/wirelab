# Can stop strand the follower?

[Followers.tla](Followers.tla) extends [FirstAccept](../../model/) for
the [deferred broadcast](../variant.py). The launcher publishes success
to the first worker, posts its own continuation with `ForceYielding`
and publishes the same success to the follower. Setup failure posts
no continuation. Both refusals remain on the launch path.

`Post` requires the first signal to have returned. A synchronous first
accept can finish inline, but the worker still yields before socket
admission or invoking the host retry timer. `Publish` needs neither
a new peer nor the return of an application callback. If stop occurs
between those two actions, the follower must wake and exit without
attempting an accept.

TLC visited **200 distinct states** and generated 387. Two reachable
orders matter for the experiment.

* In the [stop probe](../Stop.cs.in) order, the first accept is pending,
  stop cancels it and the first worker exits before broadcast. The
  follower still receives success and exits.
* The publisher can resume while the first worker remains queued. The
  follower can reach dispatch first. A yield gives no priority guarantee.

## Reproduce

From the repository root with the pinned TLC jar, run

```sh
source env.sh
python -B -m tests.server.shutdown.slot_start.front.first_accept.followers.model.check
```

The [runner](check.py) requires both witnesses and rejects nine changes.
The five earlier controls bypass the first worker's yield on success
or retry, permit work before aggregate ownership, reverse the second
refusal or omit publication on stop. The omission now occurs during the new interval. Four more
controls post during rollback, reverse the second success on stop,
or wait for a pending accept or blocked application. Each dependency
strands the follower without any stop.

The bound is two slots, zero to two registrations, one decision and
at most one stop. Dispatch means reaching application or timer work.
Pending accepts can stay pending. `CancelFirst` covers the explicit
probe order. The model assumes ordinary thread-pool scheduling and
successful posts. Weak fairness of finite launch steps excludes
indefinite stuttering, including permanent starvation of the publisher.
It gives no time bound and covers neither full shutdown nor peer I/O
after dispatch.
