---------------------------- MODULE Fanout -----------------------------
EXTENDS Naturals
CONSTANTS Limit, Fault
VARIABLES n, grant, posted, positive, ran, observed, stopped, attempted, late
vars == <<n, grant, posted, positive, ran, observed, stopped, attempted, late>>
Slots == 1..n

\* Begin after registration with one immutable outcome. Rejection also
\* covers a partial prefix or failure to construct the aggregate.
Init == /\ n \in 1..Limit /\ grant \in BOOLEAN
        /\ posted = 0 /\ positive = {} /\ ran = {} /\ observed = {}
        /\ stopped = FALSE /\ attempted = FALSE /\ late = FALSE

\* The publisher is the sole writer. A worker can resume before the
\* publisher reaches the next slot. Stop must not revise the outcome.
LastAfterStop == grant /\ stopped /\ posted + 1 = n
Post == /\ posted < n /\ ~(LastAfterStop /\ Fault = "skipLast")
        /\ posted' = posted + 1
        /\ positive' = IF grant /\ ~(LastAfterStop /\ Fault = "falseLast")
                       THEN positive \cup {posted + 1} ELSE positive
        /\ UNCHANGED <<n, grant, ran, observed, stopped, attempted, late>>

Stop == /\ posted > 0 /\ ~stopped /\ stopped' = TRUE
        /\ UNCHANGED <<n, grant, posted, positive, ran, observed, attempted, late>>

\* Model a worker through its first loop test only. An earlier
\* attempt can still be outstanding at stop.
Run == /\ \E i \in (1..posted) \ ran :
           /\ ran' = ran \cup {i}
           /\ observed' = IF i \in positive THEN observed \cup {i} ELSE observed
           \* Record this worker's event even if another already attempted.
           /\ attempted' = (i \in positive /\ (~stopped \/ Fault = "late"))
           /\ late' = (late \/ (stopped /\ attempted'))
       /\ UNCHANGED <<n, grant, posted, positive, stopped>>

Done == ran = Slots
Next == Post \/ Stop \/ Run \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)
NoRejectedAccept == attempted => grant
NoLateAttempt == ~late
SameDecision == observed = (IF grant THEN ran ELSE {})
Progress == <>Done
=======================================================================
