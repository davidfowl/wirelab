--------------------------- MODULE Shutdown ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES host, phase, idle, ticks, budget, late, zero, close
vars == <<host, phase, idle, ticks, budget, late, zero, close>>

\* The old generation owns one idle slot, one active slot and a buffered
\* successor on the active connection. The operator has requested stop.
Init == /\ host = "open" /\ phase \in {"body", "handler", "stream"}
        /\ idle = TRUE /\ ticks = 0 /\ budget = 2
        /\ late = FALSE /\ zero = FALSE /\ close = FALSE
Stop == /\ host = "open" /\ host' = "draining"
        /\ UNCHANGED <<phase, idle, ticks, budget, late, zero, close>>
Retire == /\ idle /\ idle' = FALSE
          /\ UNCHANGED <<host, phase, ticks, budget, late, zero, close>>
Live == phase \in {"body", "handler", "stream"}
Tick == /\ Live /\ ticks < budget /\ ticks' = ticks + 1
        /\ UNCHANGED <<host, phase, idle, budget, late, zero, close>>
\* Reading the promised body or serializing a new head cannot buy more time.
Advance == /\ ticks < budget /\ phase \in {"body", "handler"}
           /\ phase' = IF phase = "body" THEN "handler" ELSE "stream"
           /\ close' = (phase = "handler" /\ Fault # "persist")
           /\ budget' = IF Fault = "renew" THEN 2 + ticks ELSE budget
           /\ UNCHANGED <<host, idle, ticks, late, zero>>
Finish == /\ phase = "stream" /\ ticks < budget
          /\ phase' = "finished" /\ zero' = TRUE
          /\ late' = (Fault = "late")
          /\ UNCHANGED <<host, idle, ticks, budget, close>>
Cancel == /\ Live /\ (ticks = budget \/ Fault = "early")
          /\ phase' = "aborted" /\ zero' = (phase = "stream" /\ Fault = "zero")
          /\ UNCHANGED <<host, idle, ticks, budget, late, close>>
Restart == /\ ((~idle /\ ~Live) \/ Fault = "rebind")
           /\ host' = "new"
           /\ UNCHANGED <<phase, idle, ticks, budget, late, zero, close>>
Work == Stop \/ (host = "draining" /\
                 (Retire \/ Tick \/ Advance \/ Finish \/ Cancel \/ Restart))
Next == Work \/ (host = "new" /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

NoSuccessor == ~late
Completion == zero = (phase = "finished")
Grace == phase = "aborted" => ticks >= 2
OneDeadline == budget = 2
Quiescent == host = "new" => (~idle /\ ~Live)
Announce == [][(phase = "handler" /\ phase' = "stream") => close']_vars
Progress == <>(host = "new")
=======================================================================
