# Can Rattle keep its ordinary body path and still return worker memory?

## Expected behavior

Local #257 policy. Test whether the narrower worker gate and guarded
500 ms idle cleanup suffice without the upload allocation and handoff
changes in [§635](../worker_accept/). Compare the unchanged shipping
binary, that earlier narrow build and a new ordinary-body build.
Keep all 64 workers available to blocking handlers. No barrier or
forced cleanup in the measured server.

Apply RFC 9112 §§6.3, 7.1 and 9.3 to [equal work](../equal_mix/).
Require all 2,048 replies per period, the eight refusals on exhausted
credit, checked payloads, ordered reuse and the announced close and
EOF on reply 100 before reconnecting. Also run the earlier fixed,
tiny, partial and mixed workloads on the new build. Keep cold starts,
10% quiet growth including the middle sample, peak at most startup
plus 64 MiB, the two-second small GET limit, per-client progress,
settlement and stop. Compare both orders and measure driver scheduling
separately from server CPU and delivery. No promotion on a memory
win alone. No shipping changes.
