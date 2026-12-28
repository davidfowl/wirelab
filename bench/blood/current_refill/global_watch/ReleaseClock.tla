--------------------------- MODULE ReleaseClock ---------------------------
EXTENDS Naturals
CONSTANT Mode
VARIABLES now, returned, fin, cause, decision, freed, mark
vars == <<now, returned, fin, cause, decision, freed, mark>>

\* One closing guest. Ticks 1,2,3 stand for before, at and after expiry.
\* Close return and availability of a zero read need not coincide.
Init == /\ now = 1 /\ returned = 0 /\ fin = 0 /\ cause = ""
        /\ decision = 0 /\ freed = 0 /\ mark = 0
Tick == /\ now < 3 /\ now' = now+1
        /\ UNCHANGED <<returned, fin, cause, decision, freed, mark>>
CloseReturn == /\ returned = 0 /\ returned' = now
               /\ UNCHANGED <<now, fin, cause, decision, freed, mark>>
Ready == /\ fin = 0 /\ fin' = now
         /\ UNCHANGED <<now, returned, cause, decision, freed, mark>>

\* The table lock serializes the winning sweep or clock decision.
\* A non-WouldBlock read error can vacate with neither observed mark.
Decide(k) ==
    /\ cause = "" /\ (k = "timer" => now >= 2 \/ Mode = "early")
    /\ (k = "eof" => fin # 0)
    /\ cause' = k /\ decision' = now
    /\ UNCHANGED <<now, returned, fin, freed, mark>>
Observed == CASE cause = "eof" -> 1 [] cause = "timer" -> 2 [] OTHER -> 0
Vacate ==
    /\ cause # "" /\ freed = 0 /\ freed' = now
    /\ mark' = CASE Mode = "late" /\ cause = "eof" /\ now >= 2 -> 2
                  [] Mode = "client" /\ returned = 1 /\ cause = "timer" -> 1
                  [] Mode = "missing" /\ Observed = 0 /\ now >= 2 -> 2
                  [] Mode = "error" /\ cause = "error" -> 1
                  [] OTHER -> Observed
    /\ UNCHANGED <<now, returned, fin, cause, decision>>
Next == Tick \/ CloseReturn \/ Ready \/ Vacate
        \/ (\E k \in {"timer","eof","error"}: Decide(k)) \/ UNCHANGED vars
SameClocks == returned = 1 /\ fin = 1 /\ decision = 3 /\ freed = 3
Goal ==
    /\ (cause = "timer" => decision >= 2)
    /\ (freed # 0 => mark = Observed /\ decision <= freed)
    /\ (Mode = "sweep" => ~(SameClocks /\ mark = 1))
    /\ (Mode = "expiry" => ~(SameClocks /\ mark = 2))
    /\ (Mode = "unmarked" => ~(freed = 3 /\ mark = 0))
=============================================================================
