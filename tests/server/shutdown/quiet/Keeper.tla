--------------------------- MODULE Keeper ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLES seats, active, news, pc
vars == <<seats, active, news, pc>>

\* Stop has closed admission. All remaining quiet seats are due. There
\* may also be a handler entitled to wait until the end of grace.
Init == /\ seats \in 0..2 /\ active \in BOOLEAN
        /\ news \in BOOLEAN /\ pc = "check"
Quiet == seats = 0 /\ ~active
Check == /\ pc = "check" /\ pc' = IF Quiet THEN "done" ELSE "keep"
         /\ UNCHANGED <<seats, active, news>>

\* keep holds the room lock. News causes another check before tend.
Keep == /\ pc = "keep"
        /\ seats' = IF news THEN seats ELSE 0
        /\ news' = FALSE /\ UNCHANGED active
        /\ pc' = CASE news -> "check"
                    [] ~news /\ Fault = "early" -> "done"
                    [] OTHER -> IF Fault = "spin" \/ (seats > 0 /\ Fault # "old")
                                THEN "check" ELSE "waiting"

\* A peer may close first, or the handler may finish. A worker retiring
\* either notifies the keeper. No fairness assumption forces these events.
Leave == /\ (\/ /\ seats > 0 /\ seats' = seats - 1 /\ UNCHANGED active
                \/ /\ active /\ active' = FALSE /\ UNCHANGED seats)
         /\ pc' = IF pc = "waiting" THEN "check" ELSE pc
         /\ news' = (pc # "waiting")
Next == Check \/ Keep \/ Leave \/ (pc \in {"waiting", "done"} /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Check \/ Keep)
Drained == pc = "done" => Quiet
Prompt == Quiet ~> (pc = "done")
Rest == (seats = 0 /\ active) ~> (pc \in {"waiting", "done"})
=====================================================================
