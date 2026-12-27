------------------------------- MODULE Lease -------------------------------
CONSTANT RevokeFirst
VARIABLES monitor, expired, guard, staged, enabled
vars == <<monitor, expired, guard, staged, enabled>>

\* The helper is ready and holds a descriptor for the sole staging inode.
Init == /\ monitor = "ready" /\ expired = FALSE /\ guard = "waiting"
        /\ staged = TRUE /\ enabled = FALSE

Approve == /\ monitor = "ready" /\ ~expired
           /\ monitor' = "approved"
           /\ UNCHANGED <<expired, guard, staged, enabled>>

\* No second clock check. The monitor may resume even after cleanup.
Link == /\ monitor = "approved"
        /\ monitor' = "returned" /\ enabled' = (enabled \/ staged)
        /\ UNCHANGED <<expired, guard, staged>>

Expire == /\ ~expired /\ expired' = TRUE
          /\ UNCHANGED <<monitor, guard, staged, enabled>>

Crash == /\ monitor # "gone" /\ monitor' = "gone"
         /\ UNCHANGED <<expired, guard, staged, enabled>>

Wake == expired \/ monitor = "gone"
Step == /\ Wake /\ guard # "done"
        /\ guard' = IF guard = "waiting" THEN "second" ELSE "done"
        /\ UNCHANGED <<monitor, expired>>

Revoke == /\ Step /\ (guard = "waiting") = RevokeFirst
          /\ staged' = FALSE /\ UNCHANGED enabled

Remove == /\ Step /\ (guard = "waiting") # RevokeFirst
          /\ enabled' = FALSE /\ UNCHANGED staged

Next == Approve \/ Link \/ Expire \/ Crash \/ Revoke \/ Remove
        \/ (guard = "done" /\ UNCHANGED vars)

Spec == Init /\ [][Next]_vars /\ WF_vars(Revoke \/ Remove)
Withdrawn == guard = "done" => (~staged /\ ~enabled)
Progress == Wake ~> (guard = "done" /\ ~enabled)
=============================================================================
