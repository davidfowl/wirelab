--------------------------- MODULE QueueLoss ---------------------------
EXTENDS ActivationLoss
CONSTANT Overfill
VARIABLE extra
state == <<vars, extra>>
Full == \A c \in Original : peer[c] = "queued"

\* Both original GETs arrive while A's sole slot holds the granted POST.
Join(c) == /\ peer[c] = "absent" /\ ~stopped
           /\ peer' = [peer EXCEPT ![c] = "queued"]
           /\ UNCHANGED <<refs, post, stopped, exited, route>>
TryExtra == /\ Full /\ extra = "absent"
            /\ extra' = IF Overfill THEN "queued" ELSE "waiting"
            /\ UNCHANGED vars
Abandon == /\ extra = "waiting" /\ extra' = "gone" /\ UNCHANGED vars

\* A can release its listener before or after primary exits. Neither
\* close affects the accepted socket. The last copy owns the queue.
Drop(owner) ==
    /\ stopped /\ owner \in refs /\ refs' = refs \ {owner}
    /\ peer' = IF refs' = {} THEN [c \in Clients |-> IF peer[c] = "queued" THEN "lost" ELSE peer[c]]
                              ELSE peer
    /\ UNCHANGED <<post, stopped, exited, route>>

Step == \/ (\E c \in Original : Join(c))
        \/ (extra # "absent" /\ Stop)
        \/ Drop("A") \/ Drop("primary")
        \/ ("primary" \notin refs /\ Drain)
        \/ ExitA
        \/ (exited /\ extra = "gone" /\ StartB)
        \/ Connect("fresh")
        \/ (\E c \in Clients : Serve(c) \/ Observe(c))

Workload == TryExtra \/ Abandon \/ (Step /\ UNCHANGED extra)
NextStep == Workload \/ (Healthy /\ UNCHANGED state)
Pressure == Init /\ extra = "absent" /\ [][NextStep]_state /\ WF_state(Workload)

Capacity == Cardinality({c \in Clients : peer[c] = "queued"}) +
            (IF extra = "queued" THEN 1 ELSE 0) <= 2
Ordering == /\ ("primary" \in refs => post = "granted")
            /\ (route # "pending" => exited /\ extra = "gone")
            /\ (stopped /\ route = "pending" /\ refs # {} => Full)
========================================================================
