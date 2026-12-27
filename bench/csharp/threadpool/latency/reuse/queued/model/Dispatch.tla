----------------------------- MODULE Dispatch -----------------------------
EXTENDS Naturals
CONSTANTS Guard, EarlyReturn
VARIABLES phase, host, seen, returns
vars == <<phase, host, seen, returns>>
Cancelled == {"aborted", "expired"}

\* One admitted buffered request already owns one unit of body credit.
Init == /\ phase = "queued" /\ host = "open"
        /\ seen = "unchecked" /\ returns = 0

\* Only changes up to callback entry matter to this experiment.
Stop ==
    /\ phase \in {"queued", "ready", "checked"}
    /\ \/ host = "open" /\ host' \in {"draining", "aborted"}
       \/ host = "draining" /\ host' = "expired"
    /\ UNCHANGED <<phase, seen, returns>>

Worker ==
    /\ phase = "queued" /\ phase' = "ready"
    /\ returns' = IF EarlyReturn THEN returns + 1 ELSE returns
    /\ UNCHANGED <<host, seen>>

\* Sample the token once. Even the control records what it ignored.
Check ==
    /\ phase = "ready" /\ seen' = host
    /\ phase' = IF Guard /\ host \in Cancelled THEN "skipped" ELSE "checked"
    /\ UNCHANGED <<host, returns>>

Enter ==
    /\ phase = "checked" /\ phase' = "running"
    /\ UNCHANGED <<host, seen, returns>>

Cleanup ==
    /\ phase \in {"skipped", "running"} /\ phase' = "done"
    /\ returns' = returns + 1
    /\ UNCHANGED <<host, seen>>

Work == Worker \/ Check \/ Enter \/ Cleanup
Next == Stop \/ Work \/ (phase = "done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)
Finished == <>(phase = "done")
Credit == returns = IF phase = "done" THEN 1 ELSE 0
AtCheck == /\ phase = "running" => seen \notin Cancelled
           /\ phase = "skipped" => seen \in Cancelled

\* Deliberately too strong. Ask TLC for an entry after a late abort.
NoLateEntry == phase = "running" => host \notin Cancelled
=============================================================================
