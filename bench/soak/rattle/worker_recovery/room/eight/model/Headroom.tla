---------------------------- MODULE Headroom ----------------------------
EXTENDS Naturals
CONSTANTS Workers, ProbeAfter
Slots == 8
Budget == 32
Charge == 4
Pending == Budget + 1

VARIABLES granted, seen, answer, busy, received, sent, returned
vars == <<granted, seen, answer, busy, received, sent, returned>>
Held == granted - returned
Free == Budget - Charge * Held
Occupied == Held + (IF busy THEN 1 ELSE 0)

Init == /\ granted = 0 /\ seen = 0 /\ sent = 0 /\ returned = 0
        /\ answer = Pending /\ busy = FALSE /\ received = FALSE

\* One grant includes reserving the credit and writing 100 Continue.
Grant == /\ granted < Slots /\ (granted < ProbeAfter \/ received)
         /\ Occupied < Workers /\ Free >= Charge
         /\ granted' = granted + 1
         /\ UNCHANGED <<seen, answer, busy, received, sent, returned>>
Observe == /\ seen < granted /\ seen' = seen + 1
           /\ UNCHANGED <<granted, answer, busy, received, sent, returned>>

\* A separate GET needs a worker. Receipt and worker release can race.
Probe == /\ seen = ProbeAfter /\ answer = Pending /\ Occupied < Workers
         /\ answer' = Free /\ busy' = TRUE
         /\ UNCHANGED <<granted, seen, received, sent, returned>>
Receive == /\ answer # Pending /\ ~received /\ received' = TRUE
           /\ UNCHANGED <<granted, seen, answer, busy, sent, returned>>
Leave == /\ busy /\ busy' = FALSE
         /\ UNCHANGED <<granted, seen, answer, received, sent, returned>>

Send == /\ received /\ seen = Slots /\ sent < Slots /\ sent' = sent + 1
        /\ UNCHANGED <<granted, seen, answer, busy, received, returned>>
Finish == /\ returned < sent /\ returned' = returned + 1
          /\ UNCHANGED <<granted, seen, answer, busy, received, sent>>

Step == Grant \/ Observe \/ Probe \/ Receive \/ Leave \/ Send \/ Finish
Done == returned = Slots /\ ~busy
Next == Step \/ (Done /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>Done

Capacity == Occupied <= Workers /\ Free \in 0..Budget
Order == /\ (~received => granted <= ProbeAfter)
         /\ (answer # Pending => answer = Budget - Charge * ProbeAfter)
         /\ (sent > 0 => seen = Slots /\ received)
         /\ (Done => Free = Budget)
=========================================================================
