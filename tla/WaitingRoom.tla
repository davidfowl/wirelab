------------------------- MODULE WaitingRoom -------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS Count, Fault
Clients == 1..Count
VARIABLES opened, phase, fin
vars == <<opened, phase, fin>>

\* All slots but one remain unavailable. A finite batch is queued before
\* the owner of the last slot leaves. Nothing assumes an ordering in TCP.
Init == /\ opened = FALSE
        /\ phase = [i \in Clients |-> "queued"]
        /\ fin = {}
Owners == {i \in Clients : phase[i] \in {"serving", "draining"}}
Open == /\ ~opened /\ opened' = TRUE /\ UNCHANGED <<phase, fin>>
Move(i, from, to) ==
    /\ phase[i] = from
    /\ phase' = [phase EXCEPT ![i] = to]
    /\ UNCHANGED <<opened, fin>>
Admit == /\ opened
         /\ (Owners = {} \/ Fault = "overbook")
         /\ \E i \in Clients : Move(i, "queued", "serving")
Reply == \E i \in Clients : Move(i, "serving", "draining")
\* A peer can continue to hold its write side after reading our FIN.
PeerClose == \E i \in Clients :
    /\ phase[i] = "draining" /\ i \notin fin
    /\ fin' = fin \cup {i} /\ UNCHANGED <<opened, phase>>
Release == \E i \in Clients :
    /\ Fault # "waitForFin" \/ i \in fin
    /\ Move(i, "draining", "done")

AllDone == \A i \in Clients : phase[i] = "done"
Next == Open \/ Admit \/ Reply \/ PeerClose \/ Release \/ (AllDone /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Admit) /\ WF_vars(Reply) /\ WF_vars(Release)
Bound == Cardinality(Owners) <= (IF opened THEN 1 ELSE 0)
OneReply == opened ~> (\E i \in Clients : phase[i] \in {"draining", "done"})
Recovery == opened ~> AllDone
=====================================================================
