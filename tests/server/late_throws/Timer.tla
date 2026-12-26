------------------------------ MODULE Timer ------------------------------
EXTENDS Naturals
CONSTANTS Fault, Paths
VARIABLES path, phase, tick, delivered, host, first, saved, outcome, count, live
vars == <<path, phase, tick, delivered, host, first, saved, outcome, count, live>>

\* One committed exchange, an ordinary callback exception and one cleanup.
\* No transport or read failure or cancellation exception. A host stop
\* observed at catch takes priority even if the deadline has passed.
\* Collapse monotonic time to just before, exactly at and after expiry.
\* Treat the catch and its clock sample as a single observation. The token
\* may stay live indefinitely. Assume the callback and teardown make progress.
Init == /\ path \in Paths /\ phase = "running" /\ tick = 0 /\ delivered = FALSE /\ host = FALSE
        /\ first = "none" /\ saved = "none" /\ outcome = "none" /\ count = 0 /\ live = FALSE

Timeout == IF path = "producer" THEN "ResponseTimeout" ELSE "HandoffTimeout"
App == "ApplicationFailed"

\* Record the first event independently of timer delivery and of the
\* implementation's decision. Equal timestamps belong to the deadline.
Advance ==
    /\ phase # "done" /\ tick < 2 /\ tick' = tick + 1
    /\ first' = IF first = "none" THEN Timeout ELSE first
    /\ UNCHANGED <<path, phase, delivered, host, saved, outcome, count, live>>

Deliver ==
    /\ phase # "done" /\ tick >= 1 /\ ~delivered /\ delivered' = TRUE
    /\ UNCHANGED <<path, phase, tick, host, first, saved, outcome, count, live>>

HostStop ==
    /\ phase # "done" /\ ~host /\ host' = TRUE
    /\ first' = IF phase = "running" THEN "Cancelled" ELSE first
    /\ UNCHANGED <<path, phase, tick, delivered, saved, outcome, count, live>>

Decision == IF host THEN "Cancelled"
            ELSE IF delivered \/ (Fault # "token" /\ tick >= 1) THEN Timeout ELSE App
Catch ==
    /\ phase = "running" /\ phase' = "teardown"
    /\ first' = IF first = "none" THEN App ELSE first
    /\ saved' = Decision
    /\ live' = ~(delivered \/ host)
    /\ UNCHANGED <<path, tick, delivered, host, outcome, count>>

\* The drain or revocation may span expiry. Its own failure can reach
\* the outer settlement path, but cannot replace a previously saved cause.
Finish ==
    /\ phase = "teardown" /\ phase' = "settled"
    /\ outcome' = IF Fault = "late" THEN Decision ELSE saved
    /\ count' = count + 1
    /\ UNCHANGED <<path, tick, delivered, host, first, saved, live>>

\* Reaching the outer failure handler a second time must be idempotent.
Outer ==
    /\ phase = "settled" /\ phase' = "done"
    /\ count' = IF outcome = "none" THEN count + 1 ELSE count
    /\ outcome' = IF outcome = "none" THEN Decision ELSE outcome
    /\ UNCHANGED <<path, tick, delivered, host, first, saved, live>>

Worker == Catch \/ Finish \/ Outer
Next == Advance \/ Deliver \/ HostStop \/ Worker \/ (phase = "done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Worker)
Once == count = (IF phase \in {"settled", "done"} THEN 1 ELSE 0)
FirstCause == count = 1 => outcome = first
\* #53. Only a producer with a live token at catch takes the listener's
\* staged close on this path. A later cancellation cannot change the marker.
Drain == path = "producer" /\ (outcome = App \/ (Fault # "metric" /\ live))
CloseRoute == count = 1 => (Drain <=> (path = "producer" /\ live))
Progress == <>(phase = "done")
==========================================================================
