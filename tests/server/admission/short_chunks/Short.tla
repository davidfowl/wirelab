------------------------------ MODULE Short ------------------------------
EXTENDS Naturals
CONSTANT Refund
VARIABLES framing, phase, free, held, probe, seen
vars == <<framing, phase, free, held, probe, seen>>

\* One buffered upload of three decoded bytes, capacity and limit four.
\* Init follows 100 Continue. The handler pauses after one response byte.
Sizes == {1, 2}
Charge == IF framing = "chunked" THEN 4 ELSE 3
Fresh == [n \in Sizes |-> 0]
Init == /\ framing \in {"fixed", "chunked"} /\ phase = "reading"
        /\ held = Charge /\ free = 4 - held /\ probe = 0 /\ seen = Fresh

\* Try both probes in either order, returning each grant before the next.
Try(n) ==
    /\ phase \in {"reading", "paused"} /\ probe = 0 /\ seen[n] = 0
    /\ probe' = IF free >= n THEN n ELSE 0
    /\ seen' = [seen EXCEPT ![n] = IF free >= n THEN 100 ELSE 503]
    /\ free' = free - probe'
    /\ UNCHANGED <<framing, phase, held>>
Return ==
    /\ probe > 0 /\ free' = free + probe /\ probe' = 0
    /\ UNCHANGED <<framing, phase, held, seen>>
Checked == probe = 0 /\ (\A n \in Sizes : seen[n] # 0)
Decode ==
    /\ phase = "reading" /\ Checked /\ phase' = "paused"
    /\ held' = IF Refund THEN 3 ELSE held
    /\ free' = free + (held - held') /\ seen' = Fresh
    /\ UNCHANGED <<framing, probe>>
\* Collapse normal completion and failed output into one teardown.
EOF ==
    /\ phase = "paused" /\ Checked /\ phase' = "done"
    /\ free' = free + held /\ held' = 0
    /\ UNCHANGED <<framing, probe, seen>>

Probes == (\E n \in Sizes : Try(n)) \/ Return
Writer == Decode \/ EOF
Next == Probes \/ Writer \/ (phase = "done" /\ UNCHANGED vars)
\* No new requests. Both actors eventually take continuously enabled steps.
Spec == Init /\ [][Next]_vars /\ WF_vars(Probes) /\ WF_vars(Writer)
Accounting == free + held + probe = 4
Final == phase = "done" => free = 4
Progress == <>(phase = "done" /\ held = 0 /\ free = 4)
\* Expected status follows the initial framing alone, independent of held.
Correct(n) == seen[n] = 0 \/ seen[n] = (IF Charge + n <= 4 THEN 100 ELSE 503)
Before == phase = "reading" => Correct(1) /\ Correct(2)
Two == phase = "paused" => Correct(2)
One == phase = "paused" => Correct(1)
=========================================================================
