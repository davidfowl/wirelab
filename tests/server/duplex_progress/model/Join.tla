---------------------------- MODULE Join ----------------------------
CONSTANT Mode
VARIABLES reader, writer, first, latch, verdict
vars == <<reader, writer, first, latch, verdict>>

\* One parallel call, after a committed head. Both callbacks can still
\* report a failure. Even after the other side stops, an in-flight
\* operation can return successfully. A failed read can mean early EOF.
Init == /\ reader = "running" /\ writer = "running"
        /\ first = "none" /\ latch = "none" /\ verdict = "pending"

Finish(side, result) ==
    /\ verdict = "pending"
    /\ IF side = "read"
       THEN /\ reader = "running" /\ reader' = result /\ UNCHANGED writer
       ELSE /\ writer = "running" /\ writer' = result /\ UNCHANGED reader
    /\ first' = IF result = "failed" /\ first = "none" THEN side ELSE first
    /\ latch' = IF result = "failed" /\ (latch = "none" \/ Mode = "overwrite")
                THEN side ELSE latch
    /\ UNCHANGED verdict

\* The producer can ignore the error and return Ok. Only the retained
\* failure and the join now stand between this exchange and the last chunk.
Joined == reader # "running" /\ writer # "running"
Publish ==
    /\ verdict = "pending"
    /\ Joined \/ (Mode = "early" /\ reader # "running")
    /\ verdict' = IF latch = "none" \/ Mode = "forget" THEN "end" ELSE latch
    /\ UNCHANGED <<reader, writer, first, latch>>

Done == verdict # "pending"
Work == Publish \/ \E side \in {"read", "write"}, result \in {"ok", "failed"} :
                        Finish(side, result)
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Ownership == Done => Joined
Completion == Done => (verdict = "end" <=> (reader = "ok" /\ writer = "ok"))
Cause == Done /\ first # "none" => verdict = first
Progress == <>Done
======================================================================
