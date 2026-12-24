------------------------- MODULE Isolation -------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES capacity, held, phase
vars == <<capacity, held, phase>>

\* One independent, complete request is queued. The other clients have
\* finished one exchange and can remain idle for the entire observation.
Init == /\ capacity \in 1..3
        /\ held \in 0..capacity
        /\ phase = "queued"

Release == /\ held > 0 /\ held' = held - 1
           /\ UNCHANGED <<capacity, phase>>
Admit == /\ phase = "queued"
         /\ (held < capacity \/ Fault = "overbook")
         /\ (held = 0 \/ Fault # "serial")
         /\ phase' = "accepted"
         /\ UNCHANGED <<capacity, held>>
Dispatch == /\ phase = "accepted"
            /\ (held = 0 \/ Fault # "lock")
            /\ phase' = "handled"
            /\ UNCHANGED <<capacity, held>>
Write == /\ phase = "handled" /\ phase' = "done"
         /\ UNCHANGED <<capacity, held>>

\* The client reads and the handler terminates. No fairness assumption
\* on Release. A client is never required to free an idle connection.
Next == Release \/ Admit \/ Dispatch \/ Write \/ UNCHANGED vars
Spec == Init /\ [][Next]_vars /\ WF_vars(Admit) /\ WF_vars(Dispatch) /\ WF_vars(Write)

Bound == held + (IF phase \in {"accepted", "handled"} THEN 1 ELSE 0) <= capacity
Recovery == (held = 0) ~> (phase = "done")
Independent == (held < capacity) ~> (phase = "done")
=====================================================================
