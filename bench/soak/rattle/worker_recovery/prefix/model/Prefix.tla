---------------------------- MODULE Prefix ----------------------------
EXTENDS Naturals, FiniteSets
CONSTANTS Slots, Fault
Clients == 1..3
VARIABLES pc, free, idle, taken, hits, given, saved
vars == <<pc, free, idle, taken, hits, given, saved>>
Init == /\ pc = [i \in Clients |-> "new"]
        /\ free = 2 /\ idle = 0 /\ taken = 0 /\ hits = 0
        /\ given = 0 /\ saved = 0
Move(i, to) == pc' = [pc EXCEPT ![i] = to]
Grant(i) == /\ pc[i] = "new" /\ free > 0 /\ free' = free - 1
            /\ Move(i, "ready")
            /\ UNCHANGED <<idle, taken, hits, given, saved>>
\* A busy or empty pop immediately falls back to an allocation.
Take(i, hit) ==
    /\ pc[i] = "ready" /\ hit \in 0..1 /\ hit <= idle
    /\ Fault # "wait" \/ hit = 1
    /\ Move(i, "leased")
    /\ taken' = taken + 1 /\ hits' = hits + hit /\ idle' = idle - hit
    /\ UNCHANGED <<free, given, saved>>
Park(i) == /\ pc[i] = "leased" /\ Move(i, "parked")
           /\ given' = given + (IF Fault = "early" THEN 1 ELSE 0)
           /\ UNCHANGED <<idle, taken, hits, free, saved>>
Resume(i) == /\ pc[i] = "parked" /\ Move(i, "resumed")
             /\ taken' = taken + (IF Fault = "retake" THEN 1 ELSE 0)
             /\ free' = free + (IF Fault = "refund" THEN 1 ELSE 0)
             /\ UNCHANGED <<idle, hits, given, saved>>
\* The owned vector is separate. A busy or full return discards the prefix.
Detach(i, store) ==
    /\ pc[i] \in {"leased", "resumed"} /\ store \in 0..1
    /\ Fault = "overflow" \/ idle + store <= Slots
    /\ Move(i, "owned")
    /\ given' = given + 1 /\ idle' = idle + store
    /\ saved' = saved + (IF Fault = "count" THEN 1 ELSE store)
    /\ UNCHANGED <<taken, hits, free>>
Dispatch(i) == /\ pc[i] = "owned" /\ Move(i, "reply")
               /\ UNCHANGED <<free, idle, taken, hits, given, saved>>
Finish(i) == /\ pc[i] = "reply" /\ Move(i, "done")
             /\ free' = free + 1
             /\ UNCHANGED <<idle, taken, hits, given, saved>>
Advance == \E i \in Clients : Grant(i) \/ Park(i) \/ Resume(i) \/ Dispatch(i) \/ Finish(i)
           \/ (\E b \in 0..1 : Take(i, b) \/ Detach(i, b))
Done == \A i \in Clients : pc[i] = "done"
Spec == Init /\ [][Advance]_vars /\ WF_vars(Advance)
Owners == taken = given + Cardinality({i \in Clients : pc[i] \in {"leased", "parked", "resumed"}})
Ledger == free + Cardinality({i \in Clients : pc[i] \notin {"new", "done"}}) = 2
Bound == idle \in 0..Slots
Counts == saved = hits + idle
Progress == <>Done
=======================================================================
