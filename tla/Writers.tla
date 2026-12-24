------------------------------ MODULE Writers ------------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES reading, sent, cancelled, ticks, budget, stopped
vars == <<reading, sent, cancelled, ticks, budget, stopped>>

\* Three different TCP connections, each with a fixed-length response
\* in progress when stop closes admission. No client is reading yet.
Ids == 1..3
Pending == Ids \ (sent \cup cancelled)
Init == /\ reading = {} /\ sent = {} /\ cancelled = {}
        /\ ticks = 0 /\ budget = 2 /\ stopped = FALSE

Resume(i) == /\ ticks < budget /\ i \in Pending \ reading
             /\ reading' = reading \cup {i}
             /\ UNCHANGED <<sent, cancelled, ticks, budget, stopped>>
Finish(i) == /\ ticks < budget /\ i \in Pending
             /\ IF Fault = "swap" THEN reading # {} ELSE i \in reading
             /\ Fault # "serial" \/ (\A j \in Pending : j >= i)
             /\ sent' = sent \cup {i}
             /\ cancelled' = IF Fault = "cascade" THEN Pending \ {i} ELSE cancelled
             /\ budget' = IF Fault = "renew" THEN ticks + 2 ELSE budget
             /\ UNCHANGED <<reading, ticks, stopped>>
Tick == /\ Pending # {} /\ ticks < budget /\ ticks' = ticks + 1
        /\ UNCHANGED <<reading, sent, cancelled, budget, stopped>>
Interrupt(i) == /\ ticks = budget /\ i \in Pending
                /\ cancelled' = cancelled \cup {i}
                /\ UNCHANGED <<reading, sent, ticks, budget, stopped>>
Report == /\ Pending = {} \/ (Fault = "early" /\ cancelled # {})
          /\ stopped' = TRUE
          /\ UNCHANGED <<reading, sent, cancelled, ticks, budget>>
Work == /\ ~stopped
        /\ Tick \/ Report \/ (\E i \in Ids : Resume(i) \/ Finish(i) \/ Interrupt(i))
Next == Work \/ (stopped /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Work)

\* Clock expiry may still win. A reading peer must be serviceable without
\* waiting for an unrelated, non-reading peer to change state.
Independent == ticks < 2 => (\A i \in Pending \cap reading : ENABLED Finish(i))
OwnWindow == sent \subseteq reading
Grace == cancelled # {} => ticks >= 2
OneBudget == budget = 2
Accounted == stopped => Pending = {}
Progress == <>stopped
=============================================================================
