------------------------------- MODULE Pair -------------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES phase, notice, turn, finished, due, floor, filled, gate, readable, violation
clock == <<notice,turn,finished,due,floor>>
vars == <<phase,clock,filled,gate,readable,violation>>
Max(a,b) == IF a > b THEN a ELSE b
Valid == gate = "open"

\* Two waiting clients at eight occupied places. First positive N = 0 ms.
Init == /\ phase = "confirm" /\ notice = 0 /\ turn = 0 /\ finished = 0
        /\ due = 50 /\ floor = 0 /\ filled = 0
        /\ gate = "open" /\ readable = FALSE /\ violation = "none"

\* Demand disappears or another gate fails. A selected idle peer can also
\* become readable after notice but before give_up checks its socket.
Lose == /\ Valid /\ gate' \in {"empty","blocked"}
        /\ UNCHANGED <<phase,clock,filled,readable,violation>>
Return == /\ phase = "confirm" /\ ~readable /\ readable' = TRUE
          /\ UNCHANGED <<phase,clock,filled,gate,violation>>

\* One turn can free at most one place. The last readiness test is
\* separate from checks for full occupancy, demand and eligibility.
Confirm ==
    /\ phase = "confirm" /\ turn' \in {due,due+35}
    /\ LET allow == Valid \/ (Fault = "blind" /\ filled = 1 /\ gate = "empty")
           retire == allow /\ (~readable \/ Fault = "skip")
       IN /\ phase' = IF retire THEN "refill" ELSE "end"
          /\ violation' = CASE retire /\ ~Valid -> "turn"
                            [] retire /\ readable -> "readable"
                            [] OTHER -> "none"
    /\ UNCHANGED <<notice,finished,due,floor,filled,gate,readable>>

\* F follows the successful accept and final gate checks. Model only
\* the accelerated path. If a gate fails, end this pair at the fallback.
Refill ==
    /\ phase = "refill"
    /\ LET more == filled = 0 /\ (Valid \/ (Fault = "force" /\ gate = "empty"))
       IN /\ phase' = IF more THEN "look" ELSE "end"
          /\ violation' = IF more /\ ~Valid THEN "finish" ELSE "none"
    /\ finished' \in {turn,turn+35}
    /\ due' = CASE Fault = "old" -> finished' + 50
                [] Fault = "rush" -> finished'
                [] OTHER -> Max(finished', notice + 100)
    /\ floor' = finished' + 100
    /\ filled' = IF Valid THEN filled + 1 ELSE filled
    /\ UNCHANGED <<notice,turn,gate,readable>>

\* A fresh watch iteration, even when the scan is already due at F.
Look ==
    /\ phase = "look" /\ notice' \in {due,due+35}
    /\ LET positive == Valid \/ (Fault = "cached" /\ gate = "empty")
       IN /\ phase' = IF positive THEN "confirm" ELSE "end"
          /\ violation' = IF positive /\ ~Valid THEN "look" ELSE "none"
    /\ due' = CASE Fault = "grace" -> floor
                [] Fault = "floor" -> notice' + 50
                [] OTHER -> Max(notice' + 50, floor)
    /\ UNCHANGED <<turn,finished,floor,filled,gate,readable>>

End == phase = "end"
Step == ~End /\ (Lose \/ Return \/ Confirm \/ Refill \/ Look)
Next == Step \/ (End /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Step)
Progress == <>End
Live == End /\ Valid /\ ~readable => filled = 2
Guards == violation = "none"
Separated == phase = "look" => due >= finished /\ due >= notice + 100
Grace == phase = "refill" => turn >= notice + 50
Spacing == phase = "refill" /\ filled = 1 => turn >= finished + 100
Earliest == phase = "look" => (due = finished \/ due = notice + 100)
\* Both 35 ms delays. The second confirmation can still reach the floor.
NoRecovery == ~(phase = "refill" /\ finished = 85 /\ notice = 135 /\ turn = 185)
=============================================================================
