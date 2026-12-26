# Does a fresh GET tell us if a restart worked?

In all 64 Linux handovers a fresh client got a reply from the replacement.
In half the runs **both clients already waiting for it lost their connections**.

The [runner](run.py) gives A one slot. A grants a POST with 100 Continue.
One GET queues before A stops. A finishes the POST and exits. A second GET
queues while no worker is running. The primary supervisor verifies that
two connections are waiting, then exits without cleanup. No client retries.

| What the client saw | Standby kept the listener | Last copy closed, same address rebound |
| --- | ---: | ---: |
| A finished the POST | 32/32 | 32/32 |
| B answered the first GET on its original connection | 32/32 | 0/32 |
| B answered the second GET on its original connection | 32/32 | 0/32 |
| B answered a fresh GET | 32/32 | 32/32 |

The control waits for both resets before rebinding. The runner checks
listener identity by inode, reads queue depth with Linux TCP_INFO and checks
each response separately. A standby here is a test process that can pass
the listening socket to B. The [TLA+ model](../../../../tla/activation_loss)
also checks what happens if it never passes that socket on.

## Reproduce

Use Linux and the [project toolchains](../../../../docs/guide.md#toolchains).
Run from the repository root. Choose a new output file for each run.

```sh
source env.sh
(cd src/rattle && bazel --output_user_root="$XDG_CACHE_HOME/bazel" --batch build :activation)
python -B tests/library/activation/failover/run.py --rattle src/rattle/bazel-bin/activation --out ../scratch/handoffs.jsonl
python -B tla/activation_loss/check.py
```

For a C# smoke test use `--only csharp` in place of `--rattle PATH`.
The [capture](results.jsonl) starts with the kernel, architecture, round
count and binary hashes. Each of the 16 ordered pairs of C#, Blood and
buffered or streaming native Rattle ran both schedules twice, with the
order reversed on the second pass. The Rattle executable matched its
saved native verdict. This is a controlled restart on loopback. A crash
during an active request, overload and recovery time remain open.
