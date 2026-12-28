----------------------------- MODULE IdleRetry -----------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, event, edge, ready, window, result
vars == <<phase, event, edge, ready, window, result>>

\* One stale report has just woken a previously parked, empty receive.
\* Allow a single new event before, during, or after the positive try.
Init == /\ phase = "consume" /\ event = "none" /\ edge = FALSE
        /\ ready = FALSE /\ window = 0 /\ result = "none"

Arrive == /\ event = "none" /\ phase # "done"
          /\ event' \in {"GET", "EOF", "stop"}
          /\ edge' = (event' # "stop")
          /\ UNCHANGED <<phase, ready, window, result>>

\* Report either schedules a waiting reader or leaves a ready bit.
Collect == /\ edge /\ phase # "done"
           /\ edge' = FALSE /\ ready' = (phase # "waiting")
           /\ phase' = IF phase = "waiting" THEN "consume" ELSE phase
           /\ UNCHANGED <<event, window, result>>

Finish(answer) == /\ phase' = "done" /\ result' = answer /\ window' = 0
                  /\ UNCHANGED <<event, edge, ready>>

Step ==
    \/ /\ event = "stop" /\ phase # "done"
       /\ ~(Fault = "missStop" /\ phase = "waiting")
       /\ Finish("stop")
    \/ /\ event # "stop"
       /\ \/ /\ phase = "consume" /\ ready' = FALSE /\ phase' = "receive"
             /\ window' = 8192 /\ UNCHANGED <<event, edge, result>>
          \/ /\ phase = "receive"
             /\ IF event # "none" THEN Finish(event)
                ELSE IF Fault = "falseEOF" THEN Finish("EOF")
                ELSE /\ phase' = "rearm" /\ UNCHANGED <<event, edge, ready, window, result>>
          \/ /\ phase = "rearm"
             /\ phase' = IF Fault = "spin" THEN "rearm"
                         ELSE IF ready /\ Fault # "clearLate" THEN "consume" ELSE "waiting"
             /\ ready' = IF Fault = "spin" THEN ready ELSE FALSE
             /\ window' = IF Fault = "parkFull" THEN 8192 ELSE 0
             /\ UNCHANGED <<event, edge, result>>

\* Only a finished reader may stop. A blocked nonterminal state
\* is a deadlock. Progress also excludes an infinite retry loop.
Next == Arrive \/ Collect \/ Step \/ (phase = "done" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Arrive) /\ WF_vars(Collect) /\ WF_vars(Step)
Empty == phase = "waiting" => window = 0
Answer == phase = "done" => result = event /\ event # "none"
Remembered == event \in {"GET", "EOF"} /\ phase = "waiting" => edge
Progress == <>(phase = "done")
=============================================================================
