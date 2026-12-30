[Release builds](../) / [Candidate checks #482](https://github.com/davidfowl/wirelab/issues/482)

# Server RC5

**Hold [e204023f](https://github.com/davidfowl/wirelab/tree/e204023f0d454caf4c837131e8221ba40da8bed7).**
All three jobs stopped at the same offline admission test on 30 December
2026. No paired builds, release suites or rollback rehearsal ran for RC5.

## Why did every machine stop?

[The listener check](https://github.com/davidfowl/wirelab/blob/e204023f0d454caf4c837131e8221ba40da8bed7/tests/server/admission/handover/check.py#L82-L109)
added a fourth trial for [#478](https://github.com/davidfowl/wirelab/issues/478).
The replay supplied results for crowded, full and paired connections.
After those passed, the driver asked for the first pause. The mock
raised `StopIteration` before it could return that row. All three
machines run [line 125](https://github.com/davidfowl/wirelab/blob/e204023f0d454caf4c837131e8221ba40da8bed7/verify.sh#L125)
before the later checks, including the revised [memory check](../../../bench/soak/#what-does-the-short-leak-check-catch).
This failure says nothing about a live listener.

[The repair](https://github.com/davidfowl/wirelab/commit/bf825a4e76e761054b6f07479677b84f8cc0fce6)
supplies the fourth row and checks which observations fail that phase.
For example, an EOF noticed before sending the next request can pass
the paired check. The same observation fails the first pause. The
[fast unit job](https://github.com/davidfowl/wirelab/actions/runs/52794727931/job/163416801454)
now runs the unit commands from the verification script on push.
It passed on the repair. The repair still needs a full strict run.

## What did we verify?

[Attempt 1](https://github.com/davidfowl/wirelab/actions/runs/52789693566)
used the same revision for the workflow and all three checkouts, with
`keep_going=false`. Each part recorded exit 1. The downloaded ZIPs
matched the GitHub digests below. Codex reviewer `rc5_pin_review`
independently regenerated all three matching script digests from the
pin. The [offline checker](../#did-the-three-machines-verify-the-same-revision)
rejected the set at the first failed part.

| Strict job | Archive | ZIP SHA-256 |
|---|---|---|
| [Part 1](https://github.com/davidfowl/wirelab/actions/runs/52789693566/job/163399416955) | `verify-1-1.zip` | `845a5e129f60376929924795546852bec3e0c7239906eedec01e038e08f5e39b` |
| [Part 2](https://github.com/davidfowl/wirelab/actions/runs/52789693566/job/163399417052) | `verify-2-1.zip` | `1722add03e612a128f1d9193751171183f3ca0d513ade8c21a9a32820e5b3114` |
| [Part 3](https://github.com/davidfowl/wirelab/actions/runs/52789693566/job/163399416414) | `verify-3-1.zip` | `9faaf6f48b45841d6b826ca736211c61a421009ee76630e3dae672aa9a9aeaa9` |

All three recorded Python 3.12.3, .NET SDK 11.0.101 and runtime 11.0.1,
Blood 0.0.19, Lean 4.19.0, rustc 1.100.1, Go 1.26.11, Node 24.24.0
and CBMC 5.95.1. Rattle compiler SHA-256
`f33002fbf311d44a0c1d4df229dbcbed5bdb06e401a992fb12f615fdc35747e0`.

The [preceding strict run](https://github.com/davidfowl/wirelab/issues/482#issuecomment-8227044568)
passed parts 1 and 3 on a different revision. Its part 2 stopped on
quiet memory growth. Keep those results separate. [Blood teardown](https://github.com/davidfowl/wirelab/issues/436),
the [C# waiter miss](../../../bench/soak/origin/slots/) and
[load qualification](../../../bench/soak/origin/) remain open.
