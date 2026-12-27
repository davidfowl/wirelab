# Can the listener avoid the late huge-page jump?

[Worker recovery #257](https://github.com/davidfowl/wirelab/issues/257) · [Previous paired starts](../shared_idle/)

## Expected behavior before measurement

Leave the driver and the machine's huge-page policy alone. Start a
new Linux process for each listener. Require an eligible parent,
compare inheriting that eligibility to disabling transparent huge
pages in the child only, and check the setting on the actual listener
after exec. In the latter case expect zero anonymous huge pages at
every quiet sample. Do not use that as a substitute for memory limits.

Use the same native ordinary and guarded shared-stage executables,
all 64 workers, 32 MiB credit and the original fixed, tiny, partial
and mixed inputs. Require exact replies, ordered reuse, no lost grants,
per-client progress, a two-second small GET bound and a clean stop.
Leave the cold 10% growth and startup plus 64 MiB peak limits in force.
No warmup, extra settlement or sustained run.

In [the previous comparison](../shared_idle/#how-much-could-huge-pages-explain),
eliminating the excess anonymous huge pages from later readings alone
could have covered three of four misses. It would have missed another
12 KiB at the **middle** fixed sample. Recheck every later reading
against the actual first one. Keep that counterexample, previous peaks
and failed outcomes. Reject the combined policy on any miss.
