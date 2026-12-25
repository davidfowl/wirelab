------------------------- MODULE SlotFailure -------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, free, reports, observed, queued, served
vars == <<phase, free, reports, observed, queued, served>>

\* Three other connections hold three bytes each throughout. Project out
\* their nine bytes and model just the last slot of the four-slot listener.
Trials == 8
Init == /\ phase = "upload" /\ free = 0 /\ served = 0
        /\ reports = 0 /\ observed = 3 /\ queued = FALSE

\* A connection fails with its three-byte body still charged. A new peer
\* can queue before cleanup, during reporting, or after the slot is ready.
Fail == /\ phase = "upload" /\ phase' = "failed"
        /\ UNCHANGED <<free,reports,observed,queued,served>>
Queue == /\ phase \in {"failed","closed","reporting","ready","lost"}
         /\ ~queued /\ queued' = TRUE
         /\ UNCHANGED <<phase,free,reports,observed,served>>
Cleanup == /\ phase = "failed"
           /\ free' = IF Fault = "late" THEN free ELSE free + 3
           /\ phase' = IF Fault = "escape" THEN "lost" ELSE "closed"
           /\ UNCHANGED <<reports,observed,queued,served>>
Notify == /\ phase = "closed"
          /\ reports' = reports + (IF Fault = "twice" THEN 2 ELSE 1)
          /\ observed' = free
          /\ phase' = "reporting"
          /\ UNCHANGED <<free,queued,served>>
FinishReporter == /\ phase = "reporting"
                  /\ \E throws \in BOOLEAN :
                         phase' = IF throws /\ Fault = "propagate" THEN "lost" ELSE "ready"
                  /\ free' = IF Fault = "late" THEN free + 3 ELSE free
                  /\ UNCHANGED <<reports,observed,queued,served>>
Answer == /\ queued /\ phase = "ready"
          /\ queued' = FALSE /\ served' = served + 1 /\ phase' = "answered"
          /\ UNCHANGED <<free,reports,observed>>
Another == /\ phase = "answered" /\ served < Trials /\ free >= 3
           /\ phase' = "upload" /\ free' = free - 3
           /\ UNCHANGED <<queued,reports,observed,served>>

Done == phase = "answered" /\ served = Trials
Work == Fail \/ Cleanup \/ Notify \/ FinishReporter \/ Answer \/ Another
Next == Queue \/ Work \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Queue) /\ WF_vars(Work)
AtReport == observed = 3
OnReturn == phase = "answered" => free = 3 /\ reports = served
Progress == <>Done
=====================================================================
