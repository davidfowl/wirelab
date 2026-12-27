----------------------------- MODULE Late -----------------------------
EXTENDS Receive
\* One warm wait with a live header deadline. The client can supply
\* one nonempty prefix. Report and idle retirement race for Waiting.
\* A successful receive holds its lease until the worker takes it.
Pending == pc \in {"probe", "receive", "return", "arm", "sleep"}
Finished == pc \in {"wire", "closed"}

Cancel == /\ pc = "sleep" /\ pc' = "sample"
          /\ UNCHANGED <<data, stale, ready, leased>>

\* The cancelled read consumed nothing. Only input present by the
\* final sample has a guarantee. The sample can precede the arrival.
Sample == /\ pc = "sample"
          /\ pc' = IF data = "absent" \/ Fault = "skip" THEN "closed" ELSE "retry"
          /\ UNCHANGED <<data, stale, ready, leased>>

\* The single worker retries with its own ReadWindow and live token.
Retry == /\ pc = "retry" /\ pc' = "wire" /\ leased' = TRUE
         /\ UNCHANGED <<data, stale, ready>>

Take == /\ pc = "done" /\ pc' = "wire" /\ leased' = (leased /\ Fault # "forget")
        /\ UNCHANGED <<data, stale, ready>>

Worker == Reader \/ Sample \/ Retry \/ Take
Signal == Pending /\ Notify
NextLate == Worker \/ Signal \/ (Pending /\ Stale) \/ Cancel
            \/ ((Pending \/ pc = "sample") /\ Arrive)
            \/ ((Finished \/ pc = "sleep") /\ UNCHANGED vars)

LateSpec == Init /\ [][NextLate]_vars /\ WF_vars(Worker) /\ WF_vars(Signal)
Handoff == pc = "wire" => leased /\ data # "absent"
NoLease == pc \in {"sample", "retry", "closed"} => ~leased
Queued == (data # "absent") ~> (pc = "wire")
Retires == (pc = "sample") ~> Finished
=======================================================================
