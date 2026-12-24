---------------------- MODULE PipelineEffects ----------------------
EXTENDS Naturals, Sequences
CONSTANTS Fault, Existing
PutStatus == IF Existing THEN 204 ELSE 201
VARIABLES submitted, stored, lookup, wire, seen
vars == <<submitted, stored, lookup, wire, seen>>

\* One key, initially absent or holding distinct old bytes. The PUT handler has started. Once the client sends
\* the body and GET, storage and the GET lookup can be scheduled separately.
Init == /\ submitted = FALSE /\ stored = FALSE /\ lookup = "pending"
        /\ wire = <<>> /\ seen = 0
Submit == /\ ~submitted /\ submitted' = TRUE
          /\ UNCHANGED <<stored, lookup, wire, seen>>
Store == /\ submitted /\ ~stored
         /\ (Fault # "cycle" \/ lookup # "pending")
         /\ stored' = TRUE
         /\ UNCHANGED <<submitted, lookup, wire, seen>>
Lookup == /\ submitted /\ lookup = "pending"
          /\ (stored \/ Fault = "race")
          /\ lookup' = IF stored THEN "new" ELSE IF Existing THEN "old" ELSE "absent"
          /\ UNCHANGED <<submitted, stored, wire, seen>>
SendPut == /\ stored /\ wire = <<>>
           /\ wire' = <<PutStatus>>
           /\ UNCHANGED <<submitted, stored, lookup, seen>>
SendGet == /\ lookup # "pending"
           /\ (wire = <<PutStatus>> \/ (Fault = "reverse" /\ wire = <<>>))
           /\ wire' = Append(wire, IF lookup = "absent" THEN 404 ELSE 200)
           /\ UNCHANGED <<submitted, stored, lookup, seen>>
Receive == /\ seen < Len(wire) /\ seen' = seen + 1
           /\ UNCHANGED <<submitted, stored, lookup, wire>>
Done == seen = 2
Work == Submit \/ Store \/ Lookup \/ SendPut \/ SendGet \/ Receive
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
WireOrder == wire \in {<<>>, <<PutStatus>>, <<PutStatus, 200>>, <<PutStatus, 404>>}
ReadAfterWrite == Done => wire[2] = 200
ExactValue == (Done /\ wire[2] = 200) => lookup = "new"
Completion == <>Done
=====================================================================
