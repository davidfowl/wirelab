---------------------- MODULE PipelineEffects ----------------------
EXTENDS Naturals, Sequences
CONSTANT Fault
VARIABLES submitted, stored, lookup, wire, seen
vars == <<submitted, stored, lookup, wire, seen>>

\* One fresh key. The PUT handler has started. Once the client sends
\* the body and GET, storage and the GET lookup can be scheduled separately.
Init == /\ submitted = FALSE /\ stored = FALSE /\ lookup = 0
        /\ wire = <<>> /\ seen = 0
Submit == /\ ~submitted /\ submitted' = TRUE
          /\ UNCHANGED <<stored, lookup, wire, seen>>
Store == /\ submitted /\ ~stored
         /\ (Fault # "cycle" \/ lookup # 0)
         /\ stored' = TRUE
         /\ UNCHANGED <<submitted, lookup, wire, seen>>
Lookup == /\ submitted /\ lookup = 0
          /\ (stored \/ Fault = "race")
          /\ lookup' = IF stored THEN 200 ELSE 404
          /\ UNCHANGED <<submitted, stored, wire, seen>>
SendPut == /\ stored /\ wire = <<>>
           /\ wire' = <<201>>
           /\ UNCHANGED <<submitted, stored, lookup, seen>>
SendGet == /\ lookup # 0
           /\ (wire = <<201>> \/ (Fault = "reverse" /\ wire = <<>>))
           /\ wire' = Append(wire, lookup)
           /\ UNCHANGED <<submitted, stored, lookup, seen>>
Receive == /\ seen < Len(wire) /\ seen' = seen + 1
           /\ UNCHANGED <<submitted, stored, lookup, wire>>
Done == seen = 2
Work == Submit \/ Store \/ Lookup \/ SendPut \/ SendGet \/ Receive
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
WireOrder == wire \in {<<>>, <<201>>, <<201, 200>>, <<201, 404>>}
ReadAfterWrite == Done => wire[2] = 200
Completion == <>Done
=====================================================================
