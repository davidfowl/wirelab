------------------------ MODULE DelayedDelivery ------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES retired, fresh, version, tail, observed, atDispatch, replay
vars == <<retired,fresh,version,tail,observed,atDispatch,replay>>
\* The first HEAD has arrived. The next GET is incomplete. The rest of
\* that GET has been accepted by the local transport, not yet delivered.
Init == /\ retired = FALSE /\ fresh = FALSE /\ version = "old"
        /\ tail = "queued" /\ observed = "none" /\ atDispatch = "none"
        /\ replay = FALSE
Timeout == /\ ~retired /\ retired' = TRUE
           /\ UNCHANGED <<fresh,version,tail,observed,atDispatch,replay>>
Recover == /\ retired /\ ~fresh /\ fresh' = TRUE
           /\ replay' = (Fault = "retry")
           /\ UNCHANGED <<retired,version,tail,observed,atDispatch>>
Replace == /\ fresh /\ version = "old" /\ version' = "new"
           /\ UNCHANGED <<retired,fresh,tail,observed,atDispatch,replay>>
\* The peer starts draining the old stream after the independent GET.
Drain == /\ fresh /\ tail = "queued" /\ tail' \in {"delivered", "lost"}
         /\ UNCHANGED <<retired,fresh,version,observed,atDispatch,replay>>
Read == /\ fresh /\ observed = "none"
        /\ (tail = "delivered" \/ (Fault = "early" /\ tail = "queued"))
        /\ atDispatch' = version
        /\ observed' = IF Fault = "stale" THEN "old" ELSE version
        /\ UNCHANGED <<retired,fresh,version,tail,replay>>
Done == version = "new" /\ (tail = "lost" \/ observed # "none")
Work == Timeout \/ Recover \/ Replace \/ Drain \/ Read
Next == Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Boundary == observed # "none" => tail = "delivered"
Snapshot == observed = atDispatch
NoReplay == ~replay
\* Deliberately false conjectures about ordering across the two sockets.
Fence == Fault # "fence" \/ ~(retired /\ observed # "none")
OldOnly == Fault # "oldOnly" \/ observed # "new"
NewOnly == Fault # "newOnly" \/ observed # "old"
Progress == <>Done
========================================================================
