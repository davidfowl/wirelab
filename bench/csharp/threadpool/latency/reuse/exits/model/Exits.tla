------------------------------ MODULE Exits ------------------------------
CONSTANTS GuardAll, Results
VARIABLES phase, result, site, wait, pending
vars == <<phase, result, site, wait, pending>>

Init == /\ phase = "suspended"
        /\ result = "pending"
        /\ site = "none"
        /\ wait = "none"
        /\ pending = {1, 2}

Complete ==
    /\ phase = "suspended"
    /\ result' \in Results
    /\ site' \in {"loop", "pool"}
    /\ phase' = IF site' = "loop" /\ (GuardAll \/ result' = "success")
                THEN "queued" ELSE "resumed"
    /\ UNCHANGED <<wait, pending>>

Handoff ==
    /\ phase = "queued"
    /\ site' = "pool"
    /\ phase' = "resumed"
    /\ UNCHANGED <<result, wait, pending>>

Pause ==
    /\ phase = "resumed"
    /\ wait' \in {"sync", "async"}
    /\ phase' = "waiting"
    /\ UNCHANGED <<result, site, pending>>

\* Independent GETs arrive once the producer signals its pause.
Serve ==
    /\ phase = "waiting"
    /\ ~(site = "loop" /\ wait = "sync")
    /\ \E id \in pending : pending' = pending \ {id}
    /\ UNCHANGED <<phase, result, site, wait>>

Release ==
    /\ phase = "waiting" /\ pending = {}
    /\ phase' = "released"
    /\ UNCHANGED <<result, site, wait, pending>>

Next == Complete \/ Handoff \/ Pause \/ Serve \/ Release
        \/ (phase = "released" /\ UNCHANGED vars)

Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
Progress == <>(pending = {}) /\ <>(phase = "released")
=============================================================================
