------------------------------- MODULE News -------------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES stage, ready, delivered, signaled, retry, data
vars == <<stage, ready, delivered, signaled, retry, data>>

\* One socket with a worker. At most two coalescing readiness edges.
\* Ready counts edges, data counts unread units. A report can be stale.
Init == /\ stage = "read" /\ ready = 0 /\ delivered = 0 /\ data = 0
        /\ signaled = FALSE /\ retry = FALSE

Arrive == /\ ready < 2
          /\ ready' = ready + 1 /\ data' = data + 1
          /\ UNCHANGED <<stage, delivered, signaled, retry>>

\* call under the table lock. A seated socket goes directly to a worker.
Report == /\ delivered < ready /\ delivered' = ready
          /\ IF stage = "seat"
             THEN /\ stage' = "read" /\ signaled' = FALSE /\ retry' = FALSE
             ELSE /\ signaled' = TRUE /\ UNCHANGED <<stage, retry>>
          /\ UNCHANGED <<ready, data>>

Read == /\ stage = "read"
        /\ stage' = IF data > 0 THEN "read" ELSE "empty"
        /\ data' = 0
        /\ UNCHANGED <<ready, delivered, signaled, retry>>

\* The short circuit after the first retry leaves the bit intact.
Take == /\ stage = "empty"
        /\ LET again == ~retry /\ signaled /\ Mode # "erase"
           IN /\ stage' = IF again THEN "read" ELSE "return"
              /\ retry' = (retry \/ again)
              /\ signaled' = (retry /\ signaled /\ Mode # "erase")
        /\ UNCHANGED <<ready, delivered, data>>

PutBack == /\ stage = "return"
           /\ stage' = IF signaled /\ Mode # "late" THEN "read" ELSE "seat"
           /\ signaled' = FALSE /\ retry' = FALSE
           /\ UNCHANGED <<ready, delivered, data>>

Next == Arrive \/ Report \/ Read \/ Take \/ PutBack \/ UNCHANGED vars
Goal == stage = "seat" /\ delivered = ready => data = 0
=============================================================================
