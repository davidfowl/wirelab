# Can the watcher and a worker both promise one place?

[One arrival displaced two owners](../eligibility/current/repeat.jsonl#L23)
in a disposable experiment. Its client log cannot reconstruct the
server order. Test a specific interleaving separately on the listener
from 9624ea8b. [RFC 9112 §9.5](https://www.rfc-editor.org/rfc/rfc9112#section-9.5)
permits idle closure. Under [#303](https://github.com/davidfowl/wirelab/issues/303)
one waiting GET should cost at most one existing connection in this
schedule. It must complete in under one second. Verify a new GET on
every survivor, including the original owner if it did not announce
close. The returning owner must get its complete response either way.

* Pause a returning worker after the queue and final read checks.
  If the watcher frees the longest eligible idle seat and fills it
  first, the worker should keep its connection.
* Also pause the watcher after its confirmation. If the worker
  publishes a claim first, let that reply release the seat. No
  unrelated idle connection should be retired.
* Keep an ordinary return and a no-return case. Do not extend the
  claim's 100 ms lifetime to mask a delayed claimant.

Try invalidating an observation when the table has freed any seat
since that observation began. Serialize final decisions under the table
mutex. Keep the queue probe and the worker's last receive outside it.
Do not change the watcher's idle age, two checks, final readiness
check, existing response limits or the strict one-second test.
