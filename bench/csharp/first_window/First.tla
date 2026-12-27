------------------------------- MODULE First -------------------------------
\* One newly accepted peer, one input fragment, no timeout or competing
\* reader. A report not yet processed is different from a remembered hint.
CONSTANT Fault
VARIABLES pc, unread, pending, hint, lease
vars == <<pc, unread, pending, hint, lease>>
Init == /\ pc = "probe" /\ unread = FALSE /\ pending = FALSE /\ hint = FALSE /\ lease = TRUE
\* Start after Consume cleared the synthetic hint. A fragment queued
\* earlier still satisfies the receive. It need not wait for a report.
Arrive == /\ ~unread /\ pc # "done"
          /\ unread' = TRUE /\ pending' = TRUE /\ UNCHANGED <<pc, hint, lease>>
Report == /\ pending /\ pending' = FALSE /\ hint' = TRUE
          /\ pc' = IF pc = "asleep" THEN "retry" ELSE pc
          /\ UNCHANGED <<lease, unread>>
Probe == /\ pc = "probe"
         /\ pc' = IF unread THEN "done" ELSE "return"
         /\ UNCHANGED <<unread, pending, hint, lease>>
Return == /\ pc = "return" /\ pc' = "wait"
          /\ lease' = (Fault = "keep") /\ UNCHANGED <<hint, pending, unread>>
\* Ordinary Fill first installs its idle token, then the empty read
\* consumes an available hint or attempts to arm the wait.
Wait == /\ pc = "wait" /\ pc' = IF hint THEN "retry" ELSE "arm"
        /\ UNCHANGED <<hint, pending, unread, lease>>
Arm == /\ pc = "arm"
       /\ pc' = IF hint /\ Fault # "blind" THEN "retry" ELSE "asleep"
       /\ UNCHANGED <<hint, pending, unread, lease>>
Retry == /\ pc = "retry" /\ unread /\ pc' = "done" /\ lease' = TRUE
         /\ UNCHANGED <<hint, pending, unread>>
Next == Arrive \/ Report \/ Probe \/ Return \/ Wait \/ Arm \/ Retry \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars
Released == pc \in {"wait", "arm", "asleep"} => ~lease
Remembered == (pc = "asleep" /\ unread) => pending
Committed == pc = "done" => unread /\ lease
=============================================================================
