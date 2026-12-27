# Can the ordinary Rattle listener recover between bursts?

[Issue #257](https://github.com/davidfowl/wirelab/issues/257)
after [the parked reply change](https://github.com/davidfowl/wirelab/issues/291)

## Expectations before measurement

Build the shipping adapter at 4aec035c. Preserve RFC 9112 §§6.3,
7.1 and 9.3 framing, full successor replies, the existing body
charge before Continue and its return after completion. Keep the
64 workers, original body limits, one-byte, partial and mixed
traffic, cold 10% growth allowance and startup plus 64 MiB peak
threshold. Report checked replies, client progress, server CPU
and latency separately. No warmup, barrier, extra settlement or
changes to the release tests. A miss leaves a candidate experimental.
